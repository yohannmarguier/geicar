#!/bin/bash
# =============================================================================
# Test yolo_detection on the car WITHOUT modifying the car's ~/ros2_ws.
#
# Run on the Jetson HOST (prompt jetson@geicar), from a git clone of the repo:
#     bash <repo>/jetsonNano/ros2_ws/src/yolo_detection/tools/install_isolated.sh [WHEELS_DIR]
#
# Everything goes into ONE folder of the ros-humble container: /root/vision_ws
#   - yolo_detection + interfaces from THIS git checkout, built as an overlay
#   - onnxruntime / numpy<2 in /root/vision_ws/pylibs (not system-wide)
# Nothing else is modified (not ~/ros2_ws, not .bashrc, not docker, not apt).
#
# Internet is needed in the container, unless WHEELS_DIR is given: a folder of
# aarch64 / cp310 wheels (onnxruntime, numpy<2, their deps and pip).
#
# Use:     sudo docker exec -it ros-humble bash
#          source /root/vision_ws/setup_vision.sh
#          ros2 launch yolo_detection yolo.launch.py
# Remove:  sudo docker exec ros-humble rm -rf /root/vision_ws
# =============================================================================
set -e
PKG_DIR="$(cd "$(dirname "$0")/.." && pwd)"     # .../src/yolo_detection
SRC_DIR="$(dirname "$PKG_DIR")"                 # .../jetsonNano/ros2_ws/src
WHEELS_DIR="$1"
C=ros-humble
V=/root/vision_ws

[ -f "$PKG_DIR/models/best.onnx" ] || { echo "ERROR: $PKG_DIR/models/best.onnx not found"; exit 1; }

echo "== 1/3 Starting the container '$C'"
echo "   (if it fails on /dev/ttyUSB0 or /dev/video0: plug the lidar and the camera)"
sudo docker start $C > /dev/null

echo "== 2/3 Copying yolo_detection + interfaces from $SRC_DIR into $C:$V"
sudo docker exec $C rm -rf $V
sudo docker exec $C mkdir -p $V/src
sudo docker cp "$SRC_DIR/yolo_detection" $C:$V/src/
sudo docker cp "$SRC_DIR/interfaces"     $C:$V/src/
if [ -n "$WHEELS_DIR" ]; then
    sudo docker cp "$WHEELS_DIR" $C:$V/wheels
fi

echo "== 3/3 Installing + building inside the container (a few minutes)"
sudo docker exec -i $C bash -s <<'IN_CONTAINER'
set -e
V=/root/vision_ws
cd $V

cat > setup_vision.sh <<'EOF'
# source /root/vision_ws/setup_vision.sh  -> only affects the current terminal
source /opt/ros/humble/setup.bash
[ -f /root/ros2_ws/install/local_setup.bash ] && source /root/ros2_ws/install/local_setup.bash
source /root/vision_ws/install/local_setup.bash
export PYTHONPATH=/root/vision_ws/pylibs:$PYTHONPATH
EOF

echo "-- Python libraries -> $V/pylibs"
if [ -d wheels ]; then
    PIP_WHEEL=$(ls wheels/pip-*.whl)
    python3 "$PIP_WHEEL/pip" install --no-index --find-links wheels --target pylibs \
        --disable-pip-version-check -q onnxruntime "numpy<2"
else
    # pip is not installed in the container: bootstrap it inside $V only
    python3 -c "import urllib.request; urllib.request.urlretrieve('https://bootstrap.pypa.io/get-pip.py', 'get-pip.py')" \
        || { echo "ERROR: download failed (no internet in the container?). Run again with a WHEELS_DIR."; exit 1; }
    python3 get-pip.py -q --target pip_bootstrap --no-setuptools --no-wheel
    PYTHONPATH=$V/pip_bootstrap python3 -m pip install --target pylibs \
        --disable-pip-version-check -q onnxruntime "numpy<2"
fi

echo "-- Building interfaces + yolo_detection (overlay of ~/ros2_ws)"
set +e  # ROS setup scripts are not 'set -e' friendly
source /opt/ros/humble/setup.bash
[ -f /root/ros2_ws/install/local_setup.bash ] && source /root/ros2_ws/install/local_setup.bash
set -e
colcon build --base-paths src --packages-select interfaces yolo_detection

echo
echo "================ CHECKS ================"
set +e
source $V/setup_vision.sh
python3 -c "import numpy, cv2, onnxruntime; print('OK  numpy', numpy.__version__, '| opencv', cv2.__version__, '| onnxruntime', onnxruntime.__version__)"
python3 -c "from interfaces.msg import DetectionArray; print('OK  messages interfaces/DetectionArray')"
python3 - <<'EOF'
import os, numpy as np
from ament_index_python.packages import get_package_share_directory
from yolo_detection.yolo_detector import YoloV8Onnx
d = YoloV8Onnx(os.path.join(get_package_share_directory('yolo_detection'), 'models', 'best.onnx'))
img = np.random.randint(0, 255, (480, 640, 3), dtype=np.uint8)
d.detect(img)
t = []
for _ in range(10):
    d.detect(img); t.append(d.last_inference_ms)
print(f'OK  model {list(d.names.values())} | inference ~{np.mean(t):.0f} ms')
EOF
echo "========================================"
echo "Done. Test with:"
echo "   sudo docker exec -it ros-humble bash"
echo "   source /root/vision_ws/setup_vision.sh"
echo "   ros2 launch yolo_detection yolo.launch.py"
IN_CONTAINER
