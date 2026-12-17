"""
YOLOv8 inference on an ONNX model, without PyTorch / ultralytics.

Only numpy + OpenCV + onnxruntime are needed, which makes it usable inside the
ROS2 Humble docker container of the Jetson Nano (and on any PC for testing).

The ONNX file must be exported from ultralytics WITHOUT embedded NMS, e.g.:
    yolo export model=best.pt format=onnx imgsz=320 opset=12 simplify=True

Class names and input size are read from the metadata ultralytics writes
inside the ONNX file, so nothing has to be configured by hand.
"""

import ast
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np


@dataclass
class Detection:
    class_id: int
    class_name: str
    score: float
    # Box in pixels of the ORIGINAL image: top-left corner + size
    x: int
    y: int
    width: int
    height: int


class YoloV8Onnx:
    """Wraps an ultralytics YOLOv8 detection model exported to ONNX."""

    def __init__(self, model_path: str, conf_threshold: float = 0.55,
                 iou_threshold: float = 0.5, num_threads: int = 4,
                 backend: str = 'onnxruntime'):
        self.conf_threshold = conf_threshold
        self.iou_threshold = iou_threshold
        self.backend = backend
        self.last_inference_ms = 0.0

        metadata: Dict[str, str] = {}
        if backend == 'onnxruntime':
            import onnxruntime as ort
            options = ort.SessionOptions()
            options.intra_op_num_threads = num_threads
            options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            # Uses the GPU providers if this onnxruntime build has them,
            # otherwise falls back to CPU.
            available = ort.get_available_providers()
            providers = [p for p in ('TensorrtExecutionProvider',
                                     'CUDAExecutionProvider',
                                     'CPUExecutionProvider') if p in available]
            self.session = ort.InferenceSession(model_path, options, providers=providers)
            self.providers = self.session.get_providers()
            inp = self.session.get_inputs()[0]
            self.input_name = inp.name
            input_shape = inp.shape  # [1, 3, H, W], H/W may be strings if dynamic
            metadata = self.session.get_modelmeta().custom_metadata_map
        elif backend == 'opencv':
            # OpenCV DNN: no extra dependency, but needs OpenCV >= 4.7 for YOLOv8
            self.net = cv2.dnn.readNetFromONNX(model_path)
            self.providers = ['opencv-dnn-cpu']
            input_shape = [1, 3, None, None]
        else:
            raise ValueError(f"Unknown backend '{backend}' (onnxruntime | opencv)")

        self.input_h, self.input_w = self._input_size(input_shape, metadata)
        self.names = self._class_names(metadata)

    # ------------------------------------------------------------------ setup
    @staticmethod
    def _input_size(shape, metadata) -> Tuple[int, int]:
        if 'imgsz' in metadata:  # written by ultralytics, e.g. "[320, 320]"
            h, w = ast.literal_eval(metadata['imgsz'])
            return int(h), int(w)
        h, w = shape[2], shape[3]
        if isinstance(h, int) and isinstance(w, int):
            return h, w
        return 640, 640  # dynamic model without metadata: ultralytics default

    @staticmethod
    def _class_names(metadata) -> Dict[int, str]:
        if 'names' in metadata:  # e.g. "{0: 'stop', 1: 'pedestrian'}"
            try:
                return {int(k): str(v) for k, v in ast.literal_eval(metadata['names']).items()}
            except (ValueError, SyntaxError):
                pass
        return {}

    def class_name(self, class_id: int) -> str:
        return self.names.get(class_id, str(class_id))

    # -------------------------------------------------------------- inference
    def _letterbox(self, image: np.ndarray) -> Tuple[np.ndarray, float, int, int]:
        """Resize keeping aspect ratio and pad to the network size (gray 114)."""
        h, w = image.shape[:2]
        ratio = min(self.input_w / w, self.input_h / h)
        new_w, new_h = int(round(w * ratio)), int(round(h * ratio))
        if (new_w, new_h) != (w, h):
            image = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        pad_x = (self.input_w - new_w) // 2
        pad_y = (self.input_h - new_h) // 2
        canvas = np.full((self.input_h, self.input_w, 3), 114, dtype=np.uint8)
        canvas[pad_y:pad_y + new_h, pad_x:pad_x + new_w] = image
        return canvas, ratio, pad_x, pad_y

    def detect(self, image: np.ndarray, is_rgb: bool = False) -> List[Detection]:
        """
        Run the network on one image (HxWx3, uint8).
        is_rgb: True for ROS 'rgb8' images, False for OpenCV (BGR) images.
        """
        img_h, img_w = image.shape[:2]
        canvas, ratio, pad_x, pad_y = self._letterbox(image)

        # The network expects RGB, float [0, 1], NCHW
        blob = cv2.dnn.blobFromImage(canvas, scalefactor=1.0 / 255.0,
                                     swapRB=not is_rgb)

        t0 = time.perf_counter()
        if self.backend == 'onnxruntime':
            output = self.session.run(None, {self.input_name: blob})[0]
        else:
            self.net.setInput(blob)
            output = self.net.forward()
        self.last_inference_ms = (time.perf_counter() - t0) * 1000.0

        return self._postprocess(output, ratio, pad_x, pad_y, img_w, img_h)

    def _postprocess(self, output: np.ndarray, ratio: float, pad_x: int,
                     pad_y: int, img_w: int, img_h: int) -> List[Detection]:
        # YOLOv8 output: (1, 4 + num_classes, num_anchors) -> (num_anchors, 4 + nc)
        preds = np.squeeze(output, axis=0).T
        class_scores = preds[:, 4:]
        class_ids = np.argmax(class_scores, axis=1)
        scores = class_scores[np.arange(len(class_ids)), class_ids]

        keep = scores >= self.conf_threshold
        if not np.any(keep):
            return []
        boxes = preds[keep, :4]
        scores = scores[keep]
        class_ids = class_ids[keep]

        # (cx, cy, w, h) in network pixels -> (x, y, w, h) in original pixels
        x = (boxes[:, 0] - boxes[:, 2] / 2 - pad_x) / ratio
        y = (boxes[:, 1] - boxes[:, 3] / 2 - pad_y) / ratio
        w = boxes[:, 2] / ratio
        h = boxes[:, 3] / ratio
        x = np.clip(x, 0, img_w - 1)
        y = np.clip(y, 0, img_h - 1)
        w = np.minimum(w, img_w - x)
        h = np.minimum(h, img_h - y)
        xywh = np.stack([x, y, w, h], axis=1)

        # Per-class NMS: offset boxes by class so different classes never overlap
        offset = class_ids[:, None].astype(np.float32) * (max(img_w, img_h) + 1)
        nms_boxes = xywh.copy()
        nms_boxes[:, :2] += offset
        indices = cv2.dnn.NMSBoxes(nms_boxes.tolist(), scores.tolist(),
                                   self.conf_threshold, self.iou_threshold)
        indices = np.array(indices).flatten()

        detections = []
        for i in indices:
            bx, by, bw, bh = xywh[i]
            cid = int(class_ids[i])
            detections.append(Detection(
                class_id=cid, class_name=self.class_name(cid),
                score=float(scores[i]),
                x=int(bx), y=int(by), width=int(bw), height=int(bh)))
        detections.sort(key=lambda d: d.score, reverse=True)
        return detections


# ---------------------------------------------------------------- drawing
_PALETTE = [(56, 56, 255), (151, 157, 255), (31, 112, 255), (29, 178, 255),
            (49, 210, 207), (10, 249, 72), (23, 204, 146), (134, 219, 61),
            (52, 147, 26), (187, 212, 0), (168, 153, 44), (255, 194, 0)]


def draw_detections(image: np.ndarray, detections: List[Detection],
                    is_rgb: bool = False, fps: Optional[float] = None) -> np.ndarray:
    """Draw boxes + labels on a copy of the image (same color order as input)."""
    out = image.copy()
    for det in detections:
        color = _PALETTE[det.class_id % len(_PALETTE)]  # BGR
        if is_rgb:
            color = color[::-1]
        p1 = (det.x, det.y)
        p2 = (det.x + det.width, det.y + det.height)
        cv2.rectangle(out, p1, p2, color, 2)
        label = f'{det.class_name} {det.score:.2f}'
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        ty = max(det.y, th + 4)
        cv2.rectangle(out, (det.x, ty - th - 4), (det.x + tw + 2, ty), color, -1)
        cv2.putText(out, label, (det.x + 1, ty - 3), cv2.FONT_HERSHEY_SIMPLEX,
                    0.5, (255, 255, 255), 1, cv2.LINE_AA)
    if fps is not None:
        cv2.putText(out, f'{fps:.1f} FPS', (8, 20), cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, (0, 255, 0), 2, cv2.LINE_AA)
    return out
