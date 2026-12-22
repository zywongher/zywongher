"""姿态解算：卡尔曼滤波估计陀螺零偏 + 互补滤波融合加速度计。

状态向量 x = [angle, bias]
  angle : 相对校准姿态的角度（度）——输出值
  bias  : 陀螺仪零偏（度/秒）——零漂的根源，在线估计并扣除

关键设计（解决"静止时角度跳变"）：
  1. 角度是**相对校准姿态的增量**，不是绝对方位。校准时当前姿态记为 0°，
     所以传感器正放/倒放/侧放都能用，输出始终是"相对初始姿态倾斜了多少"。
  2. 加速度计不直接当角度用（那会在 ±180° 附近跨 atan2 分支剧烈跳变），
     而是算成"相对校准姿态的角度差"，且只在**可信时**参与修正：
       - 加速度模长接近 1g（无运动加速度干扰）
       - 角度差在 ±60° 内（远离 atan2 分支边界）
     不满足时只用陀螺积分，绝不引入跳变。
  3. 静止时（三轴角速度都很小）启动零速修正：把估计出的 bias 直接扣除，
     让静止角度稳定不漂。

yaw 无磁力计，只能陀螺积分 + 静止衰减抑制漂移，无法给出绝对航向——硬件限制。
"""

import math


class Kalman1D:
    def __init__(self, q_angle=0.001, q_bias=0.003, r_measure=0.5):
        """q_angle 角度过程噪声，q_bias 零偏过程噪声，r_measure 加速度观测噪声。
        r 调大 -> 更信陀螺（平滑、抗抖动），这是静止稳定的关键。"""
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

    def update(self, measured_angle, gyro_rate, dt, accel_ok=True):
        """用加速度计观测修正陀螺积分。accel_ok=False 时跳过观测（防止跳变）。"""
        dt = max(1e-4, min(float(dt), 0.25))
        p00, p01 = self.P[0]
        p10, p11 = self.P[1]

        # --- 预测：陀螺积分（已扣零偏） ---
        rate = float(gyro_rate) - self.bias
        self.angle += dt * rate
        p00 += dt * (dt * p11 - p01 - p10 + self.q_angle)
        p01 -= dt * p11
        p10 -= dt * p11
        p11 += self.q_bias * dt

        # --- 观测更新：加速度计角度（仅在可信时） ---
        if accel_ok:
            s = p00 + self.r_measure
            if s > 1e-12:
                k0 = p00 / s
                k1 = p10 / s
                y = wrap_180(float(measured_angle) - self.angle)
                self.angle += k0 * y
                self.bias += k1 * y
                p00_t, p01_t = p00, p01
                p00 -= k0 * p00_t
                p01 -= k0 * p01_t
                p10 -= k1 * p00_t
                p11 -= k1 * p01_t
        self.P = [[p00, p01], [p10, p11]]
        return self.angle

    def zero_velocity_update(self, strength=0.02):
        """静止时把估计出的零偏进一步收敛到当前值（零速修正），抑制残漂。"""
        self.bias *= (1.0 - strength)


def wrap_180(a):
    """把角度归一化到 [-180, 180)，避免 ±180 跳变。"""
    return (float(a) + 180.0) % 360.0 - 180.0


def gravity_basis(ax, ay, az):
    """把三轴加速度归一化为重力方向单位向量。"""
    n = math.sqrt(ax * ax + ay * ay + az * az)
    if n < 1e-6:
        return (0.0, 0.0, 1.0)
    return (ax / n, ay / n, az / n)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _norm(v):
    n = math.sqrt(_dot(v, v))
    return tuple(x / n for x in v) if n > 1e-9 else (0.0, 0.0, 1.0)


def relative_tilt(g_now, g_ref):
    """当前重力相对校准基准的带符号 roll/pitch 倾角（度）。

    以 g_ref 为"上"轴建立基准坐标系，投影当前重力方向。
    静止（g_now≈g_ref）时两角都≈0，任何摆放姿态（正/倒/侧放）都稳定，
    且用 atan2 而非 acos，保留倾斜方向符号，也不跨 ±180 分支。
    """
    up = _norm(g_ref)
    # 基准前轴：世界 Y 轴在垂直于 up 的平面上的投影
    fwd = _cross(up, (0.0, 1.0, 0.0))
    if _dot(fwd, fwd) < 1e-8:           # up 与 Y 平行时换参考轴
        fwd = _cross(up, (1.0, 0.0, 0.0))
    fwd = _norm(fwd)
    right = _norm(_cross(fwd, up))

    # 当前重力在基准坐标系中的分量
    along_up = _dot(g_now, up)
    along_right = _dot(g_now, right)
    along_fwd = _dot(g_now, fwd)
    roll = math.degrees(math.atan2(along_right, along_up))   # 绕前轴倾斜
    pitch = math.degrees(math.atan2(-along_fwd, along_up))   # 绕右轴倾斜
    return wrap_180(roll), wrap_180(pitch)


def euler_to_quaternion(roll_deg, pitch_deg, yaw_deg):
    """Z-Y-X 内旋转四元数（保留供标准 IMU 话题使用）。"""
    r = math.radians(roll_deg) / 2.0
    p = math.radians(pitch_deg) / 2.0
    y = math.radians(yaw_deg) / 2.0
    cr, sr = math.cos(r), math.sin(r)
    cp, sp = math.cos(p), math.sin(p)
    cy, sy = math.cos(y), math.sin(y)
    return (
        sr * cp * cy - cr * sp * sy,
        cr * sp * cy + sr * cp * sy,
        cr * cp * sy - sr * sp * cy,
        cr * cp * cy + sr * sp * sy,
    )


if __name__ == '__main__':
    # 自检：静止时陀螺只有零偏噪声，加速度计有抖动 → 角度应稳定不漂
    kf = Kalman1D()
    import random
    random.seed(0)
    for i in range(1000):
        gyro = 0.05 + 0.3 * random.gauss(0, 1)   # 零偏0.05 + 噪声
        acc = 0.5 * random.gauss(0, 1)            # 加速度角度抖动
        kf.update(acc, gyro, 0.01, accel_ok=True)
        if i % 100 == 0:
            kf.zero_velocity_update()
    print('静止1000步后：角度=%.2f° 零偏估计=%.3f°/s（真值0.05）' % (kf.angle, kf.bias))
