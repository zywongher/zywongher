from setuptools import setup

setup(
    name='vision_detect',
    version='1.0.0',
    packages=['vision_detect'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/vision_detect']),
        ('share/vision_detect', ['package.xml']),
        ('share/vision_detect/config', ['config/detect.yaml']),
        ('share/vision_detect/launch', ['launch/detect.launch.py']),
        ('share/vision_detect/web', ['web/index.html']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='<USERNAME>',
    maintainer_email='<YOUR_EMAIL>',
    description='YOLOv8 inference + WebSocket streaming',
    license='MIT',
    entry_points={
        'console_scripts': [
            'detect_node = vision_detect.detect_node:main',
        ],
    },
)
