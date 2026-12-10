from setuptools import setup

setup(
    name='vision_imu',
    version='1.0.0',
    packages=['vision_imu'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/vision_imu']),
        ('share/vision_imu', ['package.xml']),
        ('share/vision_imu/config', ['config/imu.yaml']),
        ('share/vision_imu/launch', ['launch/imu.launch.py']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='wzy',
    maintainer_email='wzy@example.com',
    description='MPU6050 IMU node with Kalman filter for drift-free angle output',
    license='MIT',
    entry_points={
        'console_scripts': [
            'imu_node = vision_imu.imu_node:main',
        ],
    },
)
