from glob import glob

from setuptools import setup

package_name = 'yolo_detection'

setup(
    name=package_name,
    version='0.1.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/launch', glob('launch/*.launch.py')),
        ('share/' + package_name + '/config', glob('config/*.yaml')),
        # Your trained model(s): put best.onnx in models/ then run colcon build
        ('share/' + package_name + '/models', glob('models/*.onnx')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='geicar',
    maintainer_email='geicar@todo.todo',
    description='YOLOv8 (ONNX) object detection on the GeiCar camera',
    license='TODO',
    entry_points={
        'console_scripts': [
            'yolo_node = yolo_detection.yolo_node:main',
        ],
    },
)
