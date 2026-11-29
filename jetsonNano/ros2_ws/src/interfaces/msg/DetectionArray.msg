# All objects detected on one camera frame
std_msgs/Header header  # Same stamp / frame_id as the source image
uint16 image_width      # Size of the source image, in pixels
uint16 image_height
float32 inference_ms    # Time spent in the neural network, for monitoring
Detection[] detections
