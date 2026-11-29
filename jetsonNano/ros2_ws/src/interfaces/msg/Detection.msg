# One object detected by the YOLO node (jetsonNano/ros2_ws/src/yolo_detection)
string class_name       # Class label (read from the ONNX model metadata)
int16 class_id          # Class index in the dataset
float32 score           # Confidence [0 ; 1]

# Bounding box in pixels of the camera image (top-left corner + size)
int16 x
int16 y
int16 width
int16 height
