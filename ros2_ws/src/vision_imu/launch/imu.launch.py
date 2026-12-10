"""启动 MPU6050 IMU 节点（Python 包，用系统 python 即可）。"""
from launch import LaunchDescription
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory
import os


def generate_launch_description():
    pkg = get_package_share_directory('vision_imu')
    cfg = os.path.join(pkg, 'config', 'imu.yaml')
    return LaunchDescription([
        Node(
            package='vision_imu',
            executable='imu_node',
            name='vision_imu',
            parameters=[cfg],
            output='screen',
        ),
    ])
