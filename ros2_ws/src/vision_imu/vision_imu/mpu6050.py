"""MPU6050 驱动：I2C 读加速度/角速度，静止校准零偏，供卡尔曼滤波使用。

树莓派 GPIO（物理引脚号）：
  MPU6050 VCC  -> 3V3   (物理 1 脚)   ← 绝对不要接 5V
  MPU6050 GND  -> GND   (物理 6 脚)
  MPU6050 SDA  -> GPIO2 (物理 3 脚, I2C1 SDA)
  MPU6050 SCL  -> GPIO3 (物理 5 脚, I2C1 SCL)
  MPU6050 AD0  -> GND   (地址 0x68) 或 3V3 (地址 0x69)
  MPU6050 INT  -> 可不接；要接中断可用 GPIO17 (物理 11 脚)

启用 I2C：sudo raspi-config -> Interface Options -> I2C -> Yes
验证：    i2cdetect -y 1   应看到 0x68（AD0 接 3V3 则为 0x69）

mock=True 时不碰硬件，用带零漂的仿真数据自检，方便没有树莓派时验证链路。
"""

import math
import struct
import time

G = 9.80665  # 标准重力 m/s^2

# 量程 -> 灵敏度（原始LSB每单位）
GYRO_SENS = {250: 131.0, 500: 65.5, 1000: 32.8, 2000: 16.4}      # LSB / (°/s)
ACCEL_SENS = {2: 16384.0, 4: 8192.0, 8: 4096.0, 16: 2048.0}      # LSB / g

REG = {
    'PWR_MGMT_1': 0x6B,
    'SMPLRT_DIV': 0x19,
    'CONFIG': 0x1A,
    'GYRO_CONFIG': 0x1B,
    'ACCEL_CONFIG': 0x1C,
    'ACCEL_XOUT_H': 0x3B,
}


def _to_int16(high, low):
    v = (high << 8) | low
    return v - 65536 if v >= 32768 else v


class MPU6050:
    def __init__(self, bus=1, addr=0x68, gyro_range=250, accel_range=2,
                 dlpf=1, sample_div=9, mock=False):
        self.bus_no = int(bus)
        self.addr = int(addr)
        self.gyro_range = int(gyro_range)
        self.accel_range = int(accel_range)
        self.dlpf = int(dlpf)
        self.sample_div = int(sample_div)
        self.mock = bool(mock)
        self.gyro_sens = GYRO_SENS[self.gyro_range]
        self.accel_sens = ACCEL_SENS[self.accel_range]
        self.gyro_bias = [0.0, 0.0, 0.0]  # 静止校准出的零偏 (LSB)
        self.accel_bias = [0.0, 0.0, 0.0]  # 加速度计零偏 (LSB)
        self.g_ref = None                 # 校准姿态的重力方向（单位向量），角度零基准
        self.i2c = None
        self._mock_t0 = time.monotonic()
        self._mock_calibrating = False  # 校准阶段输出静止数据，否则会把运动当零偏
        if not self.mock:
            self._open()

    # ---------- 硬件初始化 ----------
    def _open(self):
        try:
            from smbus2 import SMBus
        except ImportError as e:
            raise RuntimeError('缺少 smbus2：pip install smbus2') from e
        self.i2c = SMBus(self.bus_no)
        self.i2c.write_byte_data(self.addr, REG['PWR_MGMT_1'], 0x80)  # reset
        time.sleep(0.1)
        self.i2c.write_byte_data(self.addr, REG['PWR_MGMT_1'], 0x01)  # 唤醒, 陀螺时钟
        self.i2c.write_byte_data(self.addr, REG['CONFIG'], self.dlpf & 0x07)
        self.i2c.write_byte_data(self.addr, REG['SMPLRT_DIV'], self.sample_div & 0xFF)
        self.i2c.write_byte_data(
            self.addr, REG['GYRO_CONFIG'],
            {250: 0, 500: 1, 1000: 2, 2000: 3}[self.gyro_range] << 3)
        self.i2c.write_byte_data(
            self.addr, REG['ACCEL_CONFIG'],
            {2: 0, 4: 1, 8: 2, 16: 3}[self.accel_range] << 3)
        time.sleep(0.05)

    def close(self):
        if self.i2c is not None:
            self.i2c.close()
            self.i2c = None

    # ---------- 原始数据 ----------
    def read_raw(self):
        """返回 (ax,ay,az,gx,gy,gz,temp) 原始 LSB。"""
        if self.mock:
            return self._mock_raw()
        b = self.i2c.read_i2c_block_data(self.addr, REG['ACCEL_XOUT_H'], 14)
        ax = _to_int16(b[0], b[1])
        ay = _to_int16(b[2], b[3])
        az = _to_int16(b[4], b[5])
        temp = _to_int16(b[6], b[7])
        gx = _to_int16(b[8], b[9])
        gy = _to_int16(b[10], b[11])
        gz = _to_int16(b[12], b[13])
        return ax, ay, az, gx, gy, gz, temp

    def _mock_raw(self):
        """仿真：roll/pitch 缓慢摆动 + 恒定零漂 + 加速度噪声。
        校准阶段输出静止数据（陀螺=零偏、加速度=重力），否则会把运动算成零偏。"""
        t = time.monotonic() - self._mock_t0
        if self._mock_calibrating:
            return (0, 0, int(self.accel_sens),
                    int(3.0 * self.gyro_sens), int(-1.5 * self.gyro_sens),
                    int(0.4 * self.gyro_sens), 0)
        roll = 12.0 * math.sin(0.7 * t)
        pitch = 8.0 * math.sin(0.45 * t)
        roll_rate = 12.0 * 0.7 * math.cos(0.7 * t)  # 真实角速度
        pitch_rate = 8.0 * 0.45 * math.cos(0.45 * t)
        ax = -math.sin(math.radians(pitch)) * self.accel_sens
        ay = math.sin(math.radians(roll)) * self.accel_sens
        az = math.cos(math.radians(roll)) * math.cos(math.radians(pitch)) * self.accel_sens
        ax += 180.0 * math.sin(31.0 * t)  # 模拟加速度计抖动
        ay += 180.0 * math.sin(27.0 * t)
        gx = (roll_rate + 3.0) * self.gyro_sens + 40.0 * math.sin(23.0 * t)
        gy = (pitch_rate - 1.5) * self.gyro_sens + 40.0 * math.sin(19.0 * t)
        gz = 0.4 * self.gyro_sens
        temp = 0  # temp_raw=0 -> 36.71°C
        return (int(ax), int(ay), int(az), int(gx), int(gy), int(gz), temp)

    # ---------- 零偏校准 ----------
    def calibrate(self, samples=200, delay=0.01):
        """静止时求陀螺仪平均零偏；次数×延时即校准时长（默认约2秒）。"""
        sx = sy = sz = 0.0
        axs = ays = azs = 0.0
        self._mock_calibrating = True
        for _ in range(int(samples)):
            ax, ay, az, gx, gy, gz, _ = self.read_raw()
            sx += gx
            sy += gy
            sz += gz
            axs += ax
            ays += ay
            azs += az
            time.sleep(delay)
        n = float(samples)
        self._mock_calibrating = False
        self.gyro_bias = [sx / n, sy / n, sz / n]
        # 姿态零基准 = 校准时的重力方向单位向量。
        # 不再假设 az=+1g（传感器可能正放/倒放/侧放），角度输出的是相对此姿态的增量。
        gx_avg, gy_avg, gz_avg = axs / n, ays / n, azs / n
        gn = math.sqrt(gx_avg ** 2 + gy_avg ** 2 + gz_avg ** 2)
        self.g_ref = (gx_avg / gn, gy_avg / gn, gz_avg / gn) if gn > 1e-6 else (0, 0, 1)
        self.accel_bias = [0.0, 0.0, 0.0]  # 不再用绝对零偏，靠 g_ref 相对基准
        return list(self.gyro_bias)

    # ---------- 工程单位读取 ----------
    def read(self):
        """返回 dict：
          ax/ay/az : m/s^2（已减加速度零偏）
          gx/gy/gz : °/s（已减静止零偏，供卡尔曼预测）
          temp     : °C
          acc_roll / acc_pitch : 由重力方向算出的角度（度），作为观测量
        """
        ax, ay, az, gx, gy, gz, temp_raw = self.read_raw()
        ax_ms2 = ax / self.accel_sens * G
        ay_ms2 = ay / self.accel_sens * G
        az_ms2 = az / self.accel_sens * G
        # 先减 LSB 零偏，再换算成 °/s（gyro_bias 存的是原始 LSB）
        gx_dps = (gx - self.gyro_bias[0]) / self.gyro_sens
        gy_dps = (gy - self.gyro_bias[1]) / self.gyro_sens
        gz_dps = (gz - self.gyro_bias[2]) / self.gyro_sens
        temp_c = temp_raw / 340.0 + 36.71

        # 相对校准姿态的倾角（向量夹角，不跨 atan2 分支）
        g_now = (ax / self.accel_sens, ay / self.accel_sens, az / self.accel_sens)
        gn = math.sqrt(sum(v * v for v in g_now))
        g_unit = tuple(v / gn for v in g_now) if gn > 1e-6 else (0, 0, 1)
        if self.g_ref is not None:
            from .kalman import relative_tilt
            acc_roll, acc_pitch = relative_tilt(g_unit, self.g_ref)
        else:
            acc_roll = acc_pitch = 0.0
        # 加速度可信：模长接近 1g（无运动加速度干扰）
        acc_ok = abs(gn - 1.0) < 0.15
        return {
            'ax': ax_ms2, 'ay': ay_ms2, 'az': az_ms2,
            'gx': gx_dps, 'gy': gy_dps, 'gz': gz_dps,
            'temp': temp_c,
            'acc_roll': acc_roll, 'acc_pitch': acc_pitch,
            'acc_ok': acc_ok,
        }


if __name__ == '__main__':
    # 无硬件自检：校准 -> 连续读 5 秒，打印加速度角度与零偏
    mpu = MPU6050(mock=True)
    print('mock 校准零偏 =', [round(v, 2) for v in mpu.calibrate(samples=100)])
    for i in range(5):
        d = mpu.read()
        print('acc_roll=%7.2f  acc_pitch=%7.2f  gx=%6.2f  gy=%6.2f  temp=%.1f'
              % (d['acc_roll'], d['acc_pitch'], d['gx'], d['gy'], d['temp']))
        time.sleep(1)
    mpu.close()
