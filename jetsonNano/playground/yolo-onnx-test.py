"""
Test the YOLOv8 ONNX model WITHOUT ROS (on your PC or on the Jetson).

It uses exactly the same inference code as the ROS node
(ros2_ws/src/yolo_detection/yolo_detection/yolo_detector.py), so if it works
here, it will give the same results on the car.

Requirements: pip install onnxruntime opencv-python numpy

Examples:
    python yolo-onnx-test.py --model best.onnx                  # webcam 0
    python yolo-onnx-test.py --model best.onnx --source 1       # other webcam
    python yolo-onnx-test.py --model best.onnx --source test.mp4
    python yolo-onnx-test.py --model best.onnx --source img.jpg
    python yolo-onnx-test.py --model best.onnx --benchmark 100  # speed test, no display
    python yolo-onnx-test.py --model best.onnx --no-show --web-port 8080
        # no screen (Jetson over SSH): watch http://<ip>:8080 in a browser
"""

import argparse
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'ros2_ws', 'src', 'yolo_detection'))
from yolo_detection.web_stream import MjpegServer  # noqa: E402
from yolo_detection.yolo_detector import YoloV8Onnx, draw_detections  # noqa: E402

IMAGE_EXT = ('.jpg', '.jpeg', '.png', '.bmp')


def parse_args():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--model', required=True, help='Path to the .onnx model')
    p.add_argument('--source', default='0', help='Webcam index, video or image file')
    p.add_argument('--conf', type=float, default=0.55, help='Confidence threshold')
    p.add_argument('--iou', type=float, default=0.5, help='NMS IoU threshold')
    p.add_argument('--backend', default='onnxruntime', choices=['onnxruntime', 'opencv'])
    p.add_argument('--threads', type=int, default=4)
    p.add_argument('--save', help='Save the annotated output (image or .mp4)')
    p.add_argument('--no-show', action='store_true', help='No window (e.g. over SSH)')
    p.add_argument('--web-port', type=int, default=0,
                   help='Serve the annotated video on http://<ip>:PORT (0 = off)')
    p.add_argument('--benchmark', type=int, metavar='N',
                   help='Only measure inference time over N runs')
    return p.parse_args()


def print_detections(dets):
    for d in dets:
        print(f'  {d.class_name:<15} {d.score:.2f}  x={d.x} y={d.y} w={d.width} h={d.height}')


def main():
    args = parse_args()
    det = YoloV8Onnx(args.model, args.conf, args.iou, args.threads, args.backend)
    print(f'Model : {args.model}')
    print(f'Input : {det.input_w}x{det.input_h}')
    print(f'Classes ({len(det.names)}): {list(det.names.values())}')
    print(f'Providers : {det.providers}')

    if args.benchmark:
        dummy = np.random.randint(0, 255, (480, 640, 3), dtype=np.uint8)
        det.detect(dummy)  # warm-up
        times = []
        for _ in range(args.benchmark):
            det.detect(dummy)
            times.append(det.last_inference_ms)
        print(f'Inference: mean {np.mean(times):.1f} ms | min {np.min(times):.1f} ms'
              f' | ~{1000 / np.mean(times):.1f} FPS')
        return

    # ---- single image
    if args.source.lower().endswith(IMAGE_EXT):
        img = cv2.imread(args.source)
        if img is None:
            sys.exit(f'Cannot read {args.source}')
        dets = det.detect(img)
        print(f'{len(dets)} detection(s) in {det.last_inference_ms:.0f} ms')
        print_detections(dets)
        out = draw_detections(img, dets)
        if args.save:
            cv2.imwrite(args.save, out)
        if not args.no_show:
            cv2.imshow('YOLO', out)
            cv2.waitKey(0)
        return

    # ---- webcam / video
    src = int(args.source) if args.source.isdigit() else args.source
    cap = cv2.VideoCapture(src)
    if not cap.isOpened():
        sys.exit(f'Cannot open source {args.source}')

    web = MjpegServer(args.web_port) if args.web_port else None
    if web:
        print(f'Live view on http://<this_machine_ip>:{args.web_port}/  (Ctrl+C to stop)')
    try:
        loop(cap, det, args, web)
    except KeyboardInterrupt:
        pass
    cap.release()
    if web:
        web.close()
    cv2.destroyAllWindows()


def loop(cap, det, args, web):
    writer = None
    fps = 0.0
    last = time.perf_counter()
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        dets = det.detect(frame)

        now = time.perf_counter()
        fps = 0.9 * fps + 0.1 / (now - last) if fps else 1.0 / (now - last)
        last = now

        out = draw_detections(frame, dets, fps=fps)
        if web:
            web.publish(out)
        if args.save:
            if writer is None:
                h, w = out.shape[:2]
                writer = cv2.VideoWriter(args.save, cv2.VideoWriter_fourcc(*'mp4v'), 20, (w, h))
            writer.write(out)
        if args.no_show:
            print(f'{fps:4.1f} FPS | ' + (', '.join(f'{d.class_name}({d.score:.2f})'
                                                   for d in dets) or '-'))
        else:
            cv2.imshow('YOLO (q to quit)', out)
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
    if writer is not None:
        writer.release()


if __name__ == '__main__':
    main()
