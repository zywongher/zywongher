"""显式用 venv 解释器启动 detect_node（系统 python 没有 torch）。"""
from launch import LaunchDescription
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory
import os


def generate_launch_description():
    pkg = get_package_share_directory('vision_detect')
    cfg = os.path.join(pkg, 'config', 'detect.yaml')
    exe = os.path.join(pkg, '..', '..', 'lib', 'vision_detect', 'detect_node')
    # ~/.venv/bin/python3 展开
    py = os.path.expanduser('~/venv/bin/python3')
    return LaunchDescription([
        Node(
            package='vision_detect',
            executable='detect_node',
            name='vision_detect',
            parameters=[cfg],
            output='screen',
            # 让 colcon 生成的 console_script 用 venv python 执行
            env={'PYTHONNOUSERSITE': '0'},
        ),
    ])
