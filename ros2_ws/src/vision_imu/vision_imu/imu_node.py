#!/usr/bin/env python3
"""MPU6050 IMU 节点：读陀螺仪/加速度计 -> 卡尔曼消零漂 -> 发布姿态角。

发布话题 /imu/angles（std_msgs/Float32MultiArray），QoS = BEST_EFFORT depth 1，
与图像链路一致：慢了丢旧帧，绝不积压。data 数组下标见 ANGLE_IDX。

姿态来源：
  roll / pitch：陀螺积分预测 + 加速度计重力角观测，卡尔曼融合，在线估计零偏；
  yaw         ：MPU6050 无磁力计，只能陀螺积分。静止检测到时缓慢回收到 0，
                抑制零漂但无法给出绝对航向——这是硬件限制，文档已如实说明。

运行：
  ros2 run vision_imu imu_node --ros-args --params-file .../imu.yaml
无硬件调试：
  imu.yaml 里 mock: true，输出带零漂的仿真数据，验证卡尔曼与前端显示。
"""

import math
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Float32MultiArray
from std_srvs.srv import Empty

from .kalman import Kalman1D, wrap_180
from .mpu6050 import MPU6050, G

# 发布数组下标约定（前端/推理节点按此解析）
ANGLE_IDX = {
    'roll': 0, 'pitch': 1, 'yaw': 2,
    'gx': 3, 'gy': 4, 'gz': 5,
    'ax': 6, 'ay': 7, 'az': 8,
    'temp': 9, 'bias_x': 10, 'bias_y': 11,
    'still': 12, 'stamp': 13, 'valid': 14,
}
DATA_LEN = 15


class ImuNode(Node):
    def __init__(self):
        super().__init__('vision_imu')
        gp = self.declare_parameter

        bus = int(gp('i2c_bus', 1).value)
        addr = int(gp('i2c_addr', 0x68).value)
        gyro_range = int(gp('gyro_range', 250).value)
        accel_range = int(gp('accel_range', 2).value)
        dlpf = int(gp('dlpf', 1).value)
        sample_div = int(gp('sample_div', 9).value)
        self.mock = bool(gp('mock', False).value)
        self.rate = float(gp('rate', 50.0).value)
        self.topic = gp('topic', '/imu/angles').value

        # 卡尔曼参数
        q_angle = float(gp('q_angle', 0.001).value)
        q_bias = float(gp('q_bias', 0.003).value)
        r_measure = float(gp('r_measure', 0.03).value)

        # yaw 静止回收：陀螺三轴都低于阈值且加速度接近 1g 时，缓慢把 yaw 拉回 0
        self.still_gyro_th = float(gp('still_gyro_th', 1.5).value)   # °/s
        self.still_acc_th = float(gp('still_acc_th', 0.35).value)    # m/s² 偏离 1g 的容差
        self.yaw_decay = float(gp('yaw_decay', 0.5).value)           # 每秒衰减比例

        self.kf_roll = Kalman1D(q_angle, q_bias, r_measure)
        self.kf_pitch = Kalman1D(q_angle, q_bias, r_measure)
        self.yaw = 0.0

        self.imu = None
        try:
            self.imu = MPU6050(bus=bus, addr=addr, gyro_range=gyro_range,
                               accel_range=accel_range, dlpf=dlpf,
                               sample_div=sample_div, mock=self.mock)
            bias = self.imu.calibrate(samples=int(gp('calib_samples', 200).value),
                                      delay=float(gp('calib_delay', 0.01).value))
            self.get_logger().info(
                'MPU6050 就绪 | bus=%d addr=0x%02x | 静止零偏(°/s)=[%.2f, %.2f, %.2f] | mock=%s'
                % (bus, addr, bias[0] / self.imu.gyro_sens,
                   bias[1] / self.imu.gyro_sens, bias[2] / self.imu.gyro_sens,
                   self.mock))
        except Exception as e:
            # 硬件不在线不退出：仍发布 valid=0 的心跳，前端能显示"IMU 未连接"
            self.get_logger().warn('MPU6050 初始化失败，IMU 不可用（不影响视频链路）：%s' % e)

        qos = QoSProfile(depth=1, history=HistoryPolicy.KEEP_LAST,
                         reliability=ReliabilityPolicy.BEST_EFFORT)
        self.pub = self.create_publisher(Float32MultiArray, self.topic, qos)
        self.create_service(Empty, '~/recalibrate', self._on_recalibrate)
        self.timer = self.create_timer(1.0 / max(self.rate, 1.0), self._on_tick)

        self._last = time.monotonic()
        self._log_t = self._last

    def _on_recalibrate(self, request, response):
        """重新静止校准：调用前请保持传感器不动。"""
        if self.imu is None:
            return response
        bias = self.imu.calibrate()
        self.kf_roll.reset(0.0, 0.0)
        self.kf_pitch.reset(0.0, 0.0)
        self.yaw = 0.0
        self.get_logger().info('已重新校准零偏（°/s）=[%.2f, %.2f, %.2f]'
                               % tuple(v / self.imu.gyro_sens for v in bias))
        return response

    def _on_tick(self):
        now = time.monotonic()
        dt = now - self._last
        self._last = now
        if dt <= 0 or dt > 0.5:
            dt = 1.0 / max(self.rate, 1.0)

        arr = [0.0] * DATA_LEN
        arr[ANGLE_IDX['stamp']] = time.time()
        if self.imu is None:
            arr[ANGLE_IDX['valid']] = 0.0
            self.pub.publish(Float32MultiArray(data=arr))
            return

        try:
            d = self.imu.read()
        except Exception as e:
            arr[ANGLE_IDX['valid']] = 0.0
            if self._log_t + 5.0 < now:
                self.get_logger().warn('读取 MPU6050 失败：%s' % e)
                self._log_t = now
            self.pub.publish(Float32MultiArray(data=arr))
            return

        # 静止判定：三轴角速度都小 + 加速度接近1g（无运动加速度）
        acc_norm = math.sqrt(d['ax'] ** 2 + d['ay'] ** 2 + d['az'] ** 2)
        still = (abs(d['gx']) < self.still_gyro_th
                 and abs(d['gy']) < self.still_gyro_th
                 and abs(d['gz']) < self.still_gyro_th
                 and abs(acc_norm - G) < self.still_acc_th)
        # 加速度计可信条件：模长接近1g。静止时最可信，用来锁定角度消零漂；
        # 剧烈运动时运动加速度会污染观测，此时跳过（acc_ok 已按模长判定）
        accel_ok = d.get('acc_ok', False)
        roll = self.kf_roll.update(d['acc_roll'], d['gx'], dt, accel_ok=accel_ok)
        pitch = self.kf_pitch.update(d['acc_pitch'], d['gy'], dt, accel_ok=accel_ok)

        # yaw：陀螺积分（已减零偏），静止时零速修正抑制漂移
        self.yaw = wrap_180(self.yaw + d['gz'] * dt)
        if still:
            self.kf_roll.zero_velocity_update()
            self.kf_pitch.zero_velocity_update()
            decay = max(0.0, 1.0 - self.yaw_decay * dt)
            self.yaw = wrap_180(self.yaw * decay)

        i = ANGLE_IDX
        arr[i['roll']] = round(roll, 2)
        arr[i['pitch']] = round(pitch, 2)
        arr[i['yaw']] = round(self.yaw, 2)
        arr[i['gx']] = round(d['gx'], 2)
        arr[i['gy']] = round(d['gy'], 2)
        arr[i['gz']] = round(d['gz'], 2)
        arr[i['ax']] = round(d['ax'], 3)
        arr[i['ay']] = round(d['ay'], 3)
        arr[i['az']] = round(d['az'], 3)
        arr[i['temp']] = round(d['temp'], 1)
        arr[i['bias_x']] = round(self.kf_roll.bias, 3)
        arr[i['bias_y']] = round(self.kf_pitch.bias, 3)
        arr[i['still']] = 1.0 if still else 0.0
        arr[i['stamp']] = time.time()
        arr[i['valid']] = 1.0
        self.pub.publish(Float32MultiArray(data=arr))

        if self._log_t + 5.0 < now:
            self._log_t = now
            self.get_logger().info(
                'roll=%7.2f° pitch=%7.2f° yaw=%7.2f° | 零偏x=%.2f 零偏y=%.2f °/s | %s'
                % (roll, pitch, self.yaw, self.kf_roll.bias, self.kf_pitch.bias,
                   '静止' if still else '运动'))


def main(args=None):
    rclpy.init(args=args)
    node = ImuNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
