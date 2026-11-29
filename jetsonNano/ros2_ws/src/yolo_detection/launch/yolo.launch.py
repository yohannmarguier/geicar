"""Starts the camera + the YOLO detection node (useful to test vision alone)."""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    params = os.path.join(get_package_share_directory('yolo_detection'),
                          'config', 'params.yaml')

    camera_node = Node(
        package='usb_cam',
        executable='usb_cam_node_exe',
        emulate_tty=True,
    )

    yolo_node = Node(
        package='yolo_detection',
        executable='yolo_node',
        parameters=[params],
        output='screen',
        emulate_tty=True,
    )

    return LaunchDescription([camera_node, yolo_node])
