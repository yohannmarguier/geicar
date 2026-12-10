# Computer vision: YOLOv8 object detection on the Jetson Nano

The car detects **bouteille / canette** with a YOLOv8n model trained on a
custom dataset (`dataset_2classes`, training run `dechets_v2-2`). The detection
runs on the Jetson Nano, inside the `ros-humble` docker container, as a ROS2 node.

> The previous model (until December 2026) also had a `gobelet` class. The
> current model **does not detect cups (`gobelet`)** any more: it was trained on
> bottles and cans only. Add cups back to the dataset and re-train if needed.

```
usb_cam ──image_raw──▶ yolo_detection_node ──detections────────▶ (Raspberry: car_control…)
                                            ├─detections/image──▶ (ROS PC: rqt_image_view)
                                            └─http :8080────────▶ (any browser, live view)
```

The YOLO node does not open the camera itself: the `usb_cam` node does it
(`/dev/video0`, YUYV 640x480, 10 FPS by default) and publishes `image_raw`.
Both launch files start `usb_cam` together with the YOLO node.

| Topic              | Type                         | Content                                         |
|--------------------|------------------------------|-------------------------------------------------|
| `detections`       | `interfaces/DetectionArray`  | All boxes of one frame (class, score, x, y, w, h in pixels) |
| `detections/image` | `sensor_msgs/Image`          | Camera image with boxes drawn (only computed if someone subscribes) |

Files:
- [ros2_ws/src/yolo_detection](.): the ROS2 package
  - `yolo_detection/yolo_detector.py`: the inference itself (numpy + onnxruntime, **no PyTorch**)
  - `yolo_detection/yolo_node.py`: the ROS2 node
  - `yolo_detection/web_stream.py`: small web server to watch the camera + boxes in a browser
  - `config/params.yaml`: thresholds, model, topic…
  - `models/best.onnx`: the trained model (input 320x320). Other models are not stored in git (see `models/README.md`)
- [ros2_ws/src/interfaces/msg/Detection.msg](../interfaces/msg/Detection.msg) and `DetectionArray.msg`
  (also copied in `raspberryPI3/ros2_ws/src/interfaces` so the Raspberry can subscribe)
- [playground/yolo-onnx-test.py](../../../playground/yolo-onnx-test.py): test the model without ROS (PC or Jetson)

## Status (what was tested)

| Item | Status |
|------|--------|
| Same detections as ultralytics on the validation set (PC, current model: same classes on 91/91 images) | Tested |
| Node on the car: camera -> YOLO -> web live view, in an isolated workspace of the `ros-humble` container | Tested with the **previous** model (inference ~121 ms on the Jetson CPU, ~5 FPS with the browser open on the Jetson). Same network size, so similar timings are expected |
| Current model (`dechets_v2-2`) on the car | **Not tested yet**: only validated on the PC (see the table in section 1) |
| `gobelet` class | Not in the current model |
| Start from `geicar.jetson.launch.py` (with lidar + system check) | Not tested on the car |
| `detections` received on the Raspberry (`interfaces` rebuilt there) | Not tested |
| Use of the detections to approach an object / by the arm | Not implemented |

## Why ONNX + onnxruntime?

The ROS2 Humble container is Ubuntu 22.04 / Python 3.10 **without GPU access**,
and JetPack 4 (Jetson Nano) only provides CUDA for Python 3.6 on the host.
Installing PyTorch + ultralytics in the container is heavy and would run on CPU
anyway. An ONNX model with onnxruntime only needs one `pip install`, gives the
same detections as ultralytics (checked on the validation set), and the class
names / input size are read from the model itself.

## 1. Export the model (on your PC, where it was trained)

```sh
# in the training venv
pip install onnx onnxslim
yolo export model=runs/detect/train/weights/best.pt format=onnx imgsz=320 opset=12 simplify=True
```

- **Do not** add `nms=True`: the node does the NMS itself.
- `imgsz` is the network input size. The current model was trained at 640 and
  exported at 320. Results on the `dataset_2classes` validation set (91 images,
  22 bottles, 16 cans — a small set, so treat the numbers as indicative), measured
  with `yolo val` on the ONNX files:

  | Model                                   | imgsz | mAP50 | mAP50-95 | Inference on a PC CPU |
  |-----------------------------------------|-------|-------|----------|-----------------------|
  | `best.onnx` (current, `dechets_v2-2`)   | 320   | 0.957 | 0.830    | ~20 ms                |
  | `dechets_v2-2` 640 export (not in git)  | 640   | 0.953 | 0.880    | ~67 ms                |
  | previous `best.onnx` (3 classes)        | 320   | 0.204 | 0.176    | ~20 ms                |

  The Jetson Nano CPU is roughly 10x slower than a PC: use **320** to get a usable
  frame rate, and switch to 640 only if box precision matters more than speed.
  To re-export the current model:
  `yolo export model=runs/detect/dechets_v2-2/weights/best.pt format=onnx imgsz=320 opset=12 simplify=True`

Check the exported model on your PC before going to the car:

```sh
pip install onnxruntime opencv-python numpy
python jetsonNano/playground/yolo-onnx-test.py --model best.onnx              # webcam
python jetsonNano/playground/yolo-onnx-test.py --model best.onnx --source img.jpg
python jetsonNano/playground/yolo-onnx-test.py --model best.onnx --benchmark 50
```

Copy it into `jetsonNano/ros2_ws/src/yolo_detection/models/best.onnx`.

## 2. Install on the Jetson

### 2a. Isolated test install (recommended, nothing permanent)

Several people work on the car: this method does **not** modify the car's
`~/ros2_ws`, `.bashrc`, docker or apt packages. Everything goes into
`/root/vision_ws` inside the `ros-humble` container, built from a git checkout.

On the Jetson host (prompt `jetson@geicar`), with internet:
```sh
git clone -b feat/computer-vision https://github.com/yohannmarguier/geicar.git ~/geicar_git
bash ~/geicar_git/jetsonNano/ros2_ws/src/yolo_detection/tools/install_isolated.sh
```
- Lidar and camera must be plugged in: the container refuses to start without
  `/dev/ttyUSB0` and `/dev/video0`.
- Without internet in the container, give a folder of aarch64/cp310 wheels
  (onnxruntime, `numpy<2`, their dependencies and pip, downloaded on a PC with
  `pip download --platform manylinux2014_aarch64 --python-version 3.10 --only-binary=:all: onnxruntime "numpy<2" pip`)
  as first argument of the script.
- The script ends with 3 lines starting with `OK`.

In every terminal used for the tests:
```sh
sudo docker exec -it ros-humble bash
source /root/vision_ws/setup_vision.sh
```

Update after a `git pull`: run `install_isolated.sh` again.
Remove everything:
```sh
sudo docker exec ros-humble rm -rf /root/vision_ws
rm -rf ~/geicar_git
```

> The overlay uses the `interfaces` package of the git checkout, which may differ
> from the one built in the car's `~/ros2_ws`. Only use the `setup_vision.sh`
> terminals for vision tests.

### 2b. Permanent install (once the work is merged and validated by the team)

Inside the container: copy `yolo_detection`, `interfaces` and `geicar_start_jetson`
into `~/ros2_ws/src`, install `onnxruntime` and `numpy<2` (e.g. `apt install python3-pip`
then `pip3 install onnxruntime "numpy<2"`), and build:
```sh
cd ~/ros2_ws
colcon build --packages-select interfaces yolo_detection geicar_start_jetson
source install/local_setup.bash
```
**Do the same for `interfaces` on the Raspberry** (`raspberryPI3/ros2_ws`) so it
knows the new `Detection` / `DetectionArray` messages.

## 3. Step-by-step test on the car

Test each link of the chain in order: if a step fails, the next ones cannot work.

```
camera ─USB─▶ Jetson host ─docker─▶ container ─usb_cam─▶ image_raw ─YOLO─▶ detections + web view
  (3.1)          (3.2)                 (3.3)                (3.4)             (3.5 / 3.6)
```

### 3.0 Connect to the Jetson

The Jetson is on the car's internal network (`192.168.1.10`), only reachable
through the Raspberry (see [general/how_to_use.md](../../../../general/how_to_use.md)):
```sh
ssh pi@10.105.1.XX            # from your PC (password geicar)
ssh jetson@192.168.1.10       # from the Raspberry
```

### 3.1 The Jetson sees the camera

Plug the camera **before** starting the container, then on the Jetson host:
```sh
ls /dev/video*                               # expected: /dev/video0
v4l2-ctl --list-devices                      # name of the camera
v4l2-ctl -d /dev/video0 --list-formats-ext   # 'YUYV' with 640x480 must be listed
```
If the camera is `/dev/video1` (several cameras), pass that device to docker
and set `video_device` in [usb_cam/config/params.yaml](../usb_cam/config/params.yaml).

### 3.2 The container sees the camera

```sh
sudo docker start ros-humble
sudo docker exec -it ros-humble bash         # a 2nd terminal: same command again
ls /dev/video0                               # inside the container
```
If `/dev/video0` is missing, the container was created without access to it.
**This container is shared by the team: agree with them before re-creating it.**
Re-create it **keeping everything installed inside** (lidar on ttyUSB0 too):
```sh
exit                                         # back on the Jetson host
sudo docker stop ros-humble
sudo docker commit ros-humble ros-humble-saved
sudo docker rm ros-humble
sudo docker run -it --device=/dev/ttyUSB0 --device=/dev/video0 --net=host      --name=ros-humble ros-humble-saved
```

### 3.3 The camera publishes in ROS

Terminal 1 (container):
```sh
ros2 run usb_cam usb_cam_node_exe
```
Terminal 2 (container):
```sh
ros2 topic hz /image_raw                     # expected: ~10 Hz
ros2 topic echo /image_raw --no-arr --once   # width: 640, height: 480, encoding: rgb8
```
Stop terminal 1 (Ctrl+C) when it works: only one program at a time can use the camera.

### 3.4 Start camera + YOLO

```sh
source /root/vision_ws/setup_vision.sh      # isolated install (2a) only
ros2 launch yolo_detection yolo.launch.py
```
Expected logs:
```
Live view: http://<jetson_ip>:8080/
YOLO ready: best.onnx | input 320x320 | 2 classes ['bouteille', 'canette'] | ...
First image received: 640x480 rgb8
 3.0 FPS | inference  300 ms | canette(0.87)
```
If you get `No image received on 'image_raw'...` every 5 s, go back to 3.1-3.3.

### 3.5 See what the camera sees (from your PC)

The YOLO node serves the camera image **with the boxes drawn** on port 8080.
As the Jetson is behind the Raspberry, open an SSH tunnel from your PC
(Windows PowerShell, macOS or Linux), and keep this terminal open:
```sh
ssh -L 8080:192.168.1.10:8080 pi@10.105.1.XX
```
Then open **http://localhost:8080** in your browser.
(`http://localhost:8080/snapshot.jpg` gives a single image, handy to save tests.)

> If the page does not load: `sudo ufw status` on the Jetson must allow
> `192.168.1.1` (the Raspberry), see [initial_configuration.md](../../../initial_configuration.md).

### 3.6 Check the detections

On the Jetson (container) or the Raspberry (after rebuilding `interfaces`):
```sh
ros2 topic echo /detections
ros2 topic hz /detections
```

What to test, watching the browser:
- Each class (bouteille, canette) seen alone, then several at once
- A cup (`gobelet`) must **not** be detected as a bottle or can (not a class of the current model)
- Distance: from how far is each object still detected?
- Position: center, left and right edges of the image
- Lighting: room light, outdoor, backlight
- False detections on an empty floor / other objects

Tune without rebuilding:
```sh
ros2 launch yolo_detection yolo.launch.py   # uses config/params.yaml
# or
ros2 run yolo_detection yolo_node --ros-args -p conf_threshold:=0.6   -p model_path:=$HOME/ros2_ws/install/yolo_detection/share/yolo_detection/models/my_other_model.onnx
```
(with `ros2 run`, start `usb_cam` in another terminal.)

### 3.7 Whole car

Once vision works alone, start everything (lidar + camera + YOLO + system check):
```sh
ros2 launch geicar_start_jetson geicar.jetson.launch.py
```
For the real runs, set `publish_annotated_image: false` (and `web_port: 0` if
not needed) in `params.yaml` to save CPU and network.

### Without ROS (optional)

To check only the camera + model, without ROS (camera not used by `usb_cam`):
```sh
python3 yolo-onnx-test.py --model best.onnx --source 0 --no-show --web-port 8080
```

## 4. Use the detections (e.g. in car_control on the Raspberry)

```cpp
#include "interfaces/msg/detection_array.hpp"

subscription_detections_ = this->create_subscription<interfaces::msg::DetectionArray>(
    "detections", 10, std::bind(&car_control::detectionsCallback, this, _1));

void detectionsCallback(const interfaces::msg::DetectionArray & msg) {
    for (const auto & d : msg.detections) {
        // Horizontal position of the object: -1 (left) .. +1 (right)
        float center = (d.x + d.width / 2.0f) / msg.image_width * 2.0f - 1.0f;
        // Box height relative to the image: bigger = closer
        float size = (float)d.height / msg.image_height;
        RCLCPP_INFO(this->get_logger(), "%s %.2f center=%.2f size=%.2f",
                    d.class_name.c_str(), d.score, center, size);
    }
}
```
(add `interfaces` to the dependencies of the package in `CMakeLists.txt` / `package.xml`,
it is already the case for `car_control`.)

## Parameters (`config/params.yaml`)

| Name                      | Default        | Description |
|---------------------------|----------------|-------------|
| `model_path`              | `<share>/models/best.onnx` | ONNX model to load |
| `backend`                 | `onnxruntime`  | `onnxruntime` or `opencv` (OpenCV DNN, needs OpenCV ≥ 4.7) |
| `conf_threshold`          | `0.4`          | Minimum confidence |
| `iou_threshold`           | `0.5`          | NMS overlap threshold |
| `num_threads`             | `4`            | CPU threads |
| `max_fps`                 | `0.0`          | Limit the processing rate (0 = as fast as possible) |
| `image_topic`             | `image_raw`    | Input image topic |
| `publish_annotated_image` | `true`         | Publish `detections/image` |
| `web_port`                | `8080`         | Live view in a browser (0 = disabled) |

## Troubleshooting

- **`Model not found`**: `best.onnx` was not in `models/` when `colcon build` ran, rebuild.
- **`No module named onnxruntime`**: step 2.3 was done outside the container.
- **`numpy.core.multiarray failed to import` / NumPy 1.x vs 2.x**: `pip3 install "numpy<2"`.
- **No image / camera error**: see steps 3.1 to 3.3.
- **`Cannot start web view on port 8080`**: another program uses the port, set `web_port` to another value.
- **Too slow**: use the 320 model, lower `num_threads` if the lidar node lags,
  or set `max_fps` to free CPU for the other nodes.

## Going further: GPU (TensorRT)

The Nano's GPU is not reachable from the current container. To get much faster
inference (typically several times faster than CPU, in FP16), the model can be converted to
a TensorRT engine **on the Jetson host** (JetPack ships `trtexec`):
```sh
/usr/src/tensorrt/bin/trtexec --onnx=best.onnx --saveEngine=best.engine --fp16
```
and run either on the host (Python 3.6 + tensorrt + pycuda) or in a container
with `--runtime nvidia` based on an `l4t` image. This needs a different
container than `arm64v8/ros:humble-ros-base`, so it is left as a next step.
