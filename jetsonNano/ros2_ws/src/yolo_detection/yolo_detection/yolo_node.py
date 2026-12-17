"""
ROS2 node running the YOLOv8 model on the camera images.

Subscribes : image_raw           (sensor_msgs/Image, published by usb_cam)
Publishes  : detections          (interfaces/DetectionArray)
             detections/image    (sensor_msgs/Image, annotated, optional - for debug)
Web page   : http://<jetson>:8080    (camera + boxes in a browser, see web_stream.py)

Only the most recent frame is processed: if inference is slower than the
camera, old frames are dropped instead of accumulating latency.
"""

import os
import time

import numpy as np
import rclpy
from ament_index_python.packages import get_package_share_directory
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Image

from interfaces.msg import Detection as DetectionMsg
from interfaces.msg import DetectionArray

from yolo_detection.web_stream import MjpegServer
from yolo_detection.yolo_detector import YoloV8Onnx, draw_detections


def image_msg_to_numpy(msg: Image):
    """Convert sensor_msgs/Image to (HxWx3 uint8 array, is_rgb) without cv_bridge."""
    if msg.encoding in ('rgb8', 'bgr8'):
        img = np.frombuffer(msg.data, dtype=np.uint8)
        img = img.reshape(msg.height, msg.step)[:, :msg.width * 3]
        return img.reshape(msg.height, msg.width, 3), msg.encoding == 'rgb8'
    if msg.encoding == 'mono8':
        img = np.frombuffer(msg.data, dtype=np.uint8)
        img = img.reshape(msg.height, msg.step)[:, :msg.width]
        return np.repeat(img[:, :, None], 3, axis=2), True
    raise ValueError(f"Unsupported image encoding '{msg.encoding}'")


class YoloNode(Node):

    def __init__(self):
        super().__init__('yolo_detection_node')

        default_model = os.path.join(
            get_package_share_directory('yolo_detection'), 'models', 'best.onnx')

        self.declare_parameter('model_path', default_model)
        self.declare_parameter('backend', 'onnxruntime')   # onnxruntime | opencv
        self.declare_parameter('conf_threshold', 0.55)
        self.declare_parameter('iou_threshold', 0.5)
        self.declare_parameter('num_threads', 4)            # Jetson Nano = 4 cores
        self.declare_parameter('max_fps', 0.0)              # 0 = as fast as possible
        self.declare_parameter('image_topic', 'image_raw')
        self.declare_parameter('publish_annotated_image', True)
        self.declare_parameter('web_port', 8080)            # 0 = no web page

        model_path = self.get_parameter('model_path').value
        if not os.path.isfile(model_path):
            self.get_logger().fatal(
                f"Model not found: '{model_path}'. Copy your best.onnx into "
                "yolo_detection/models/ and rebuild, or set the 'model_path' parameter.")
            raise FileNotFoundError(model_path)

        self.detector = YoloV8Onnx(
            model_path,
            conf_threshold=self.get_parameter('conf_threshold').value,
            iou_threshold=self.get_parameter('iou_threshold').value,
            num_threads=self.get_parameter('num_threads').value,
            backend=self.get_parameter('backend').value)

        max_fps = self.get_parameter('max_fps').value
        self.min_period = 1.0 / max_fps if max_fps > 0 else 0.0
        self.publish_annotated = self.get_parameter('publish_annotated_image').value
        self.last_time = 0.0
        self.fps = 0.0

        # Depth 1 + best effort: always work on the latest frame
        qos = QoSProfile(reliability=ReliabilityPolicy.BEST_EFFORT,
                         history=HistoryPolicy.KEEP_LAST, depth=1)
        self.subscription = self.create_subscription(
            Image, self.get_parameter('image_topic').value, self.image_callback, qos)

        self.detections_pub = self.create_publisher(DetectionArray, 'detections', 10)
        if self.publish_annotated:
            self.image_pub = self.create_publisher(Image, 'detections/image', qos)

        self.web = None
        web_port = self.get_parameter('web_port').value
        if web_port > 0:
            try:
                self.web = MjpegServer(web_port)
                self.get_logger().info(f"Live view: http://<jetson_ip>:{web_port}/")
            except OSError as e:
                self.get_logger().error(f"Cannot start web view on port {web_port}: {e}")

        # Warn if the camera does not publish anything
        self.image_count = 0
        self.last_image_time = None
        self.start_time = time.monotonic()
        self.create_timer(5.0, self.check_camera)

        self.get_logger().info(
            f"YOLO ready: {os.path.basename(model_path)} | input "
            f"{self.detector.input_w}x{self.detector.input_h} | "
            f"{len(self.detector.names)} classes {list(self.detector.names.values())} | "
            f"providers {self.detector.providers}")

    def check_camera(self):
        now = time.monotonic()
        topic = self.subscription.topic_name
        if self.last_image_time is None:
            self.get_logger().warn(
                f"No image received on '{topic}' since {now - self.start_time:.0f} s. "
                "Is usb_cam running and the camera plugged in? "
                "(ros2 topic hz /image_raw, ls /dev/video*)")
        elif now - self.last_image_time > 5.0:
            self.get_logger().warn(
                f"Camera stopped: last image on '{topic}' {now - self.last_image_time:.0f} s ago")

    def image_callback(self, msg: Image):
        now = time.monotonic()
        self.last_image_time = now
        self.image_count += 1
        if self.image_count == 1:
            self.get_logger().info(
                f"First image received: {msg.width}x{msg.height} {msg.encoding}")
        if now - self.last_time < self.min_period:
            return
        if self.last_time > 0:
            dt = now - self.last_time
            self.fps = 0.9 * self.fps + 0.1 * (1.0 / dt) if self.fps else 1.0 / dt
        self.last_time = now

        try:
            image, is_rgb = image_msg_to_numpy(msg)
        except ValueError as e:
            self.get_logger().error(str(e), throttle_duration_sec=5.0)
            return

        detections = self.detector.detect(image, is_rgb=is_rgb)

        out = DetectionArray()
        out.header = msg.header
        out.image_width = msg.width
        out.image_height = msg.height
        out.inference_ms = float(self.detector.last_inference_ms)
        for det in detections:
            d = DetectionMsg()
            d.class_name = det.class_name
            d.class_id = det.class_id
            d.score = det.score
            d.x, d.y, d.width, d.height = det.x, det.y, det.width, det.height
            out.detections.append(d)
        self.detections_pub.publish(out)

        topic_wanted = self.publish_annotated and self.image_pub.get_subscription_count() > 0
        if topic_wanted or self.web is not None:
            annotated = draw_detections(image, detections, is_rgb=is_rgb, fps=self.fps)
            if self.web is not None:
                self.web.publish(annotated, is_rgb=is_rgb)
        if topic_wanted:
            img_msg = Image()
            img_msg.header = msg.header
            img_msg.height, img_msg.width = annotated.shape[:2]
            img_msg.encoding = 'rgb8' if is_rgb else 'bgr8'
            img_msg.step = img_msg.width * 3
            img_msg.data = annotated.tobytes()
            self.image_pub.publish(img_msg)

        self.get_logger().info(
            f"{self.fps:4.1f} FPS | inference {self.detector.last_inference_ms:5.0f} ms | "
            + (', '.join(f'{d.class_name}({d.score:.2f})' for d in detections) or '-'),
            throttle_duration_sec=2.0)


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = YoloNode()
        rclpy.spin(node)
    except (KeyboardInterrupt, FileNotFoundError):
        pass
    finally:
        if node is not None:
            if node.web is not None:
                node.web.close()
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
