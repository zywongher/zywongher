"""一维卡尔曼滤波：融合陀螺仪角速度与加速度计角度，在线估计零漂。

状态向量 x = [angle, bias]
  angle : 真实角度（度）
  bias  : 陀螺仪零偏（度/秒）——这就是"零漂"的来源

预测（靠陀螺仪）：
  angle_k = angle_{k-1} + (gyro_rate - bias) * dt
  bias 随机游走（假设短时间内不变，加过程噪声 Q_bias）

观测（靠加速度计）：
  z = atan2(ax, az) 等由重力方向算出的角度
  加速度计短期抖动大（振动、运动加速度），但长期无漂移

卡尔曼增益自动决定这一轮更信谁：
  dt 小 / 陀螺稳定 -> 信陀螺，角度平滑
  加速度计变化明显 -> 用观测把 bias 拉回来，抑制零漂

只有 roll/pitch 能用加速度计观测。yaw 没有重力参考，
单靠 MPU6050（无磁力计）无法消除 yaw 零漂，见 imu_node.py 的静止回收策略。
"""

import math


class Kalman1D:
    def __init__(self, q_angle=0.001, q_bias=0.003, r_measure=0.03):
        """q_angle 角度过程噪声，q_bias 零偏过程噪声，r_measure 加速度计观测噪声。
        调参直觉：r 调大 -> 更信陀螺（更平滑但可能有残漂）；
                  r 调小 -> 更信加速度计（跟手但抖动大）。"""
        self.q_angle = float(q_angle)
        self.q_bias = float(q_bias)
        self.r_measure = float(r_measure)
        self.angle = 0.0
        self.bias = 0.0
        self.P = [[0.0, 0.0], [0.0, 0.0]]

    def reset(self, angle=0.0, bias=0.0):
        self.angle = float(angle)
        self.bias = float(bias)
        self.P = [[0.0, 0.0], [0.0, 0.0]]

    def update(self, measured_angle, gyro_rate, dt):
        """返回滤波后的角度（度）。dt 单位秒，gyro_rate 单位度/秒。"""
        dt = max(1e-4, min(float(dt), 0.25))  # 防止卡顿后 dt 过大炸掉协方差
        p00, p01 = self.P[0]
        p10, p11 = self.P[1]

        # --- 预测 ---
        rate = float(gyro_rate) - self.bias
        self.angle += dt * rate
        # P = F P F^T + Q, F = [[1, -dt], [0, 1]]
        p00 += dt * (dt * p11 - p01 - p10 + self.q_angle)
        p01 -= dt * p11
        p10 -= dt * p11
        p11 += self.q_bias * dt

        # --- 观测更新 ---
        s = p00 + self.r_measure
        if s <= 1e-12:
            return self.angle
        k0 = p00 / s
        k1 = p10 / s
        y = float(measured_angle) - self.angle
        self.angle += k0 * y
        self.bias += k1 * y

        p00_t, p01_t = p00, p01
        p00 -= k0 * p00_t
        p01 -= k0 * p01_t
        p10 -= k1 * p00_t
        p11 -= k1 * p01_t
        self.P = [[p00, p01], [p10, p11]]
        return self.angle


def wrap_180(a):
    """把角度归一化到 [-180, 180)，避免 ±180 跳变。"""
    return (float(a) + 180.0) % 360.0 - 180.0


def euler_to_quaternion(roll_deg, pitch_deg, yaw_deg):
    """Z-Y-X 内旋（yaw -> pitch -> roll）转四元数，供 sensor_msgs/Imu 使用。"""
    r = math.radians(roll_deg) / 2.0
    p = math.radians(pitch_deg) / 2.0
    y = math.radians(yaw_deg) / 2.0
    cr, sr = math.cos(r), math.sin(r)
    cp, sp = math.cos(p), math.sin(p)
    cy, sy = math.cos(y), math.sin(y)
    return (
        sr * cp * cy - cr * sp * sy,  # x
        cr * sp * cy + sr * cp * sy,  # y
        cr * cp * sy - sr * sp * cy,  # z
        cr * cp * cy + sr * sp * sy,  # w
    )


if __name__ == '__main__':
    # 自检：陀螺读数 = 真实角速度 + 3°/s 零偏；加速度计角度抖动大但无漂移。
    # 验证滤波能把 bias 估计出来、且角度跟随真值。
    kf = Kalman1D()
    bias = 3.0
    dt = 0.01
    true_roll = 0.0
    max_err = 0.0
    for i in range(1000):
        rate = 20.0 * math.sin(i * dt * 0.8)          # 真实角速度 (°/s)
        true_roll += rate * dt
        gyro = rate + bias + 0.05 * math.sin(i * 0.1)  # 陀螺：真实+零偏+噪声
        accel = true_roll + 2.0 * math.sin(i * 0.3)    # 加速度计：真值+大抖动
        est = kf.update(accel, gyro, dt)
        max_err = max(max_err, abs(wrap_180(est - true_roll)))
    print('bias 估计 = %.3f °/s（真实 %.1f），滤波角 = %.2f°（真值 %.2f°），最大误差 %.2f°'
          % (kf.bias, bias, kf.angle, true_roll, max_err))
