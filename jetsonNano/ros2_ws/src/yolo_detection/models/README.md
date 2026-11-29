# Models

Put your trained model here, exported to ONNX and named **`best.onnx`**
(see [../README.md](../README.md)).

Every `*.onnx` file of this folder is installed by `colcon build` into
`install/yolo_detection/share/yolo_detection/models/`.

Only `best.onnx` (imgsz 320, the default model) is versioned, to keep the
repository light (see AGENTS.md). Other exports (e.g. imgsz 640) stay on the
computer used for training; copy them here (or pass `model_path`) to test them.
