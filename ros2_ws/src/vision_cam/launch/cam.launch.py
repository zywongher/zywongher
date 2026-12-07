from launch import LaunchDescription
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory
import os


def generate_launch_description():
    pkg = get_package_share_directory('vision_cam')
    cfg = os.path.join(pkg, 'config', 'cam.yaml')
    return LaunchDescription([
        Node(
            package='vision_cam',
            executable='cam_node',
            name='vision_cam',
            parameters=[cfg],
            output='screen',
        ),
    ])
