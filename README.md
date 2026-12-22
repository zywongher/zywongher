<div align="center">

# 实时视觉识别系统

**USB 摄像头 → ROS 2 → YOLO 11 → WebSocket → 浏览器 / Android / 3D 陀螺仪**

![ROS2](https://img.shields.io/badge/ROS%202-Jazzy-22314E?logo=ros)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![C++](https://img.shields.io/badge/C%2B%2B-17-00599C?logo=c%2B%2B&logoColor=white)
![YOLO](https://img.shields.io/badge/YOLO-11n%20%28COCO%2080%29-00D4AA)
![Platform](https://img.shields.io/badge/Platform-Raspberry%20Pi%205-C51A4A?logo=raspberrypi&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

</div>

一套运行在 Linux / 树莓派上的端到端实时视觉识别链路：摄像头采集、ROS 2 传输、YOLO 推理、WebSocket 推流，浏览器和安卓手机远程查看画面与检测框。附带 MPU6050 姿态解算（卡尔曼消零漂）与实时 3D 陀螺仪。当前使用 Ultralytics 官方开源 **YOLO11n**（COCO 80 类：人/车/手机/杯子等），可随时换成自己的模型。

```
USB 摄像头 ──USB/UVC──► 采集节点 ──ROS 2 DDS──► 推理节点 ──WebSocket/TCP──► 浏览器 / Android
                                        ▲
MPU6050 ──I2C──► IMU 节点 ──DDS─────────┘  ──/ws/imu 100Hz──► 3D 陀螺仪
   物理层            进程间                 网络层                    应用层
```

## 目录

- [核心特性](#核心特性) · [视频演示](#视频演示) · [性能指标](#性能指标) · [目录结构](#目录结构) · [快速开始](#快速开始)
- [底层原理详解](#底层原理详解) — 数据帧打包 / USB / I2C / DDS / 卡尔曼 / 评估方法
- [技术原理](#技术原理) — 协议栈 / 流控 / 三线程解耦
- [YOLO 模型](#yolo-模型) · [鲁棒性优化](#鲁棒性优化) · [公网访问](#公网访问-frp--token)
- [安卓 App](#安卓-app-接入) · [问题排查](#关键问题排查) · [局限与改进](#局限与改进)

## 核心特性

- **实时链路**：采集 20fps，ROS 2 QoS `BEST_EFFORT + KEEP_LAST(1)` 丢旧保新
- **YOLO 推理**：官方 YOLO11n（COCO 80 类），三线程解耦推理不阻塞画面；失败自动降级纯预览
- **多端查看**：浏览器零安装 + 原生 Kotlin 安卓 App，共用同一地址
- **鲁棒性**：JPEG 头尾（SOI/EOI）坏帧检测、版本号去重、信号中断提示、单份共享槽广播
- **公网访问**：可选 frp 穿透 + token 访问控制，手机 4G 也能看
- **MPU6050 姿态**：I2C + 卡尔曼消零漂（静止峰峰 0.06°），100Hz 独立通道驱动 3D 陀螺仪
- **底层透明**：文中完整拆解帧格式、USB/UVC、V4L2、I2C 波形、DDS、滤波原理

## 视频演示

`video/` 目录附带两段实机运行录屏（H.264 / MP4，总计约 3.1 MB），点击文件名即可在 GitHub 内置播放器直接观看，也可下载到本地播放：

| 演示 | 文件 | 时长 | 大小 | 格式 |
|---|---|---|---|---|
| 视觉演示 1 | [1255947307.mp4](video/1255947307.mp4) | 5.6 s | 1.7 MB | H.264 / MP4 |
| 陀螺仪演示 2 | [648660162.mp4](video/648660162.mp4) | 13.7 s | 1.5 MB | H.264 / MP4 |

> 说明：GitHub 的 README 不允许内嵌 `<video>` 标签，因此采用直链方式；点击后在 GitHub 的 blob 预览页即可以播放器观看。

## 性能指标（实测，树莓派 5 / Ubuntu 24.04 / ROS 2 Jazzy）

| 指标 | 优化前 | 优化后 |
|---|---|---|
| 图像推流帧率 | 7.4 fps（推理阻塞） | **~20 fps**（推流与推理解耦） |
| 链路延迟 | 172 ms | **7~50 ms**（推流不等推理） |
| 推理线程 | 阻塞主链路 | 独立线程异步（YOLO11n 180~330ms） |
| IMU 角度更新率 | 7.4 Hz（绑在图像帧上） | **100 Hz**（独立 `/ws/imu`，实测 124Hz） |
| 采集帧率 | — | **20 fps**（帧间隔标准差 0.0002s） |
| 采集画面 | — | 640×480，约 40~52 KB/帧，真实画面非白帧 |
| IMU 静止稳定性 | 峰峰 38° | **峰峰 0.06°**（姿态零基准 + 卡尔曼） |
| 局域网访问 | — | HTTP 200 |

## 目录结构

```
vision_project/
├── ros2_ws/           ROS 2 工作空间：四个节点
│   ├── vision_cam/     C++ 摄像头采集
│   ├── vision_detect/  Python YOLO 推理 + Web 服务 + 前端页面
│   ├── vision_probe/   C++ 链路探针
│   └── vision_imu/     Python MPU6050 采集 + 卡尔曼消零漂
├── android_app/       安卓手机 App（Kotlin + OkHttp）
├── frp/               公网穿透配置模板
└── video/             实机运行演示视频（MP4）
```

## 快速开始

### 1. 环境

Ubuntu 22.04 + ROS 2 Humble 或 Ubuntu 24.04 + ROS 2 Jazzy，Python 3.10/3.12，OpenCV 4.x，ultralytics + PyTorch（CPU 即可）。

核心依赖版本：torch 2.5.1 (CPU) / torchvision 0.20.1 / ultralytics 8.3.0 / opencv-python 4.10.0.84 / numpy 1.26.4 / fastapi 0.115.0 / uvicorn 0.30.0 / websockets。

### 2. 编译与启动

```bash
cd ros2_ws
source /opt/ros/<你的ROS版本>/setup.bash
colcon build --packages-select vision_cam vision_probe --cmake-args -DCMAKE_BUILD_TYPE=Release
colcon build --packages-select vision_detect vision_imu --symlink-install
source install/setup.bash

# 终端 A：采集
ros2 run vision_cam cam_node --ros-args --params-file install/vision_cam/share/vision_cam/config/cam.yaml
# 终端 B：推理 + Web 服务
<venv>/bin/python3 install/vision_detect/lib/vision_detect/detect_node \
  --ros-args --params-file install/vision_detect/share/vision_detect/config/detect.yaml
# 终端 C（可选）：MPU6050 姿态，无陀螺仪可不启动，画面照常
pip install smbus2   # 系统 python 装一次
ros2 run vision_imu imu_node --ros-args --params-file install/vision_imu/share/vision_imu/config/imu.yaml
```

浏览器打开 `http://<设备IP>:8000`；健康检查 `curl http://<设备IP>:8000/health`。

**摄像头关键坑**：必须用最朴素的方式打开 `cv::VideoCapture(0)`，不指定后端、不设 FOURCC / 分辨率 / 控件。本项目摄像头（`0c45:64ab`）实测强制设置 MJPG + 控件会得到纯白帧（mean=253, std=2.4），朴素打开才是真实画面（mean≈148, std≈52）。`cam.yaml` 里的分辨率 / fourcc / 控件参数已标注"不使用"，换摄像头时也不要打开。运行用户需加入 `video` 组才能访问 `/dev/video*`。

### 3. MPU6050 陀螺仪（可选）

#### 3.1 GPIO 接线（树莓派 5，40pin 物理引脚号）

**先澄清一件事**：树莓派 5 的 40pin 排针与 4B **物理兼容、编号完全一致**。GPIO2/GPIO3 在 Pi 5 上仍是 I2C1 的 SDA/SCL（物理脚 3/5），所以接线和老项目一模一样，不用改线序。Pi 5 新增的额外 I2C 总线（i2c0/i2c2/i2c3…）都不用管，我们只用默认的 i2c1。

| MPU6050 | 树莓派 5 | 物理引脚 | 说明 |
|---|---|---|---|
| VCC | 3V3 | 1 | **必须 3.3V，严禁接 5V（脚 2/4）** |
| GND | GND | 6 | 共地 |
| SDA | GPIO2 (I2C1 SDA) | 3 | 数据线，板上已有 1.8kΩ 上拉 |
| SCL | GPIO3 (I2C1 SCL) | 5 | 时钟线，板上已有 1.8kΩ 上拉 |
| AD0 | GND 或 3V3 | 6 / 1 | 接 GND 地址 `0x68`，接 3V3 地址 `0x69` |
| INT | 可不接（可接 GPIO17=脚 11） | 11 | 本节点用定时轮询，不依赖中断脚 |

> 引脚号是**物理位置编号**（1~40），不是 BCM GPIO 编号。GPIO2/GPIO3 是板上唯一自带上拉电阻的 I2C 脚，所以直接接即可，无需外接上拉。

**Pi 5 启用 I2C 的三个要点（和 4B 的差异都在这）**：

1. **Pi 5 官方系统默认已启用 I2C1**（用于 HAT 识别），多数情况不用做任何配置，`/dev/i2c-1` 直接存在。先跑一次 `ls /dev/i2c-*` 确认。
2. **配置文件路径变了**：Pi 5 用 `/boot/firmware/config.txt`（老 Pi 是 `/boot/config.txt`）。若 `/dev/i2c-1` 不存在，在此文件加 `dtparam=i2c_arm=on` 后重启；或用 `sudo raspi-config → Interface Options → I2C → Yes`。
3. **我们的 Ubuntu 24.04 系统可能没装 raspi-config**，直接改配置文件更稳。

```bash
ls /dev/i2c-*                       # 先看有没有 i2c-1，有就跳过下面两步
sudo raspi-config                   # 没有就启用（若系统带此工具）
# 或者：echo "dtparam=i2c_arm=on" | sudo tee -a /boot/firmware/config.txt
sudo reboot
sudo apt install -y i2c-tools
i2cdetect -y 1                      # 应看到 0x68（AD0 接 3V3 则为 0x69）
pip install smbus2                  # 驱动依赖
```

Pi 5 若用 **GPIO4/GPIO5 等其他脚** 做 I2C 才需要额外 overlay，且 overlay 名字带 `-pi5` 后缀（如 `dtoverlay=i2c2-pi5`）——本项目不用，直接用脚 3/5 即可避开这些坑。

把 `imu.yaml` 的 `i2c_addr` 按 `i2cdetect` 结果改成 `0x68`/`0x69`，`i2c_bus` 保持 `1`。**上电校准约 2 秒，期间保持传感器不动**（节点启动时会打印静止零偏）。无硬件调试可把 `mock: true`，用带零漂的仿真数据验证链路。

#### 3.2 angles 话题

节点以 100Hz 发布 `/imu/angles`（`std_msgs/Float32MultiArray`，QoS `BEST_EFFORT + depth 1`；MPU6050 内部采样 200Hz 过采样，滤波更稳），`data` 数组下标：

```
[0]roll [1]pitch [2]yaw (°)  [3]gx [4]gy [5]gz (°/s)
[6]ax [7]ay [8]az (m/s²)  [9]temp (°)  [10]bias_x [11]bias_y (°/s)
[12]still(0/1)  [13]stamp(unix s)  [14]valid(0/1)
```

`detect_node` 订阅该话题，**另开独立 WebSocket `/ws/imu` 以 100Hz 直接推送角度**——不绑在图像帧上，所以陀螺仪数值和 3D 显示的实时性 = IMU 采样率（100Hz），与图像 20fps、推理 3~6fps 完全无关。前端直接显示原始角度、不做插值（100Hz 数据本身已足够顺滑，插值反而引入滞后）。图像帧头仍带 `imu` 快照作为旧客户端兜底。IMU 节点不在线时前端显示"未连接"，画面与检测不受影响。重新校准（保持静止）可调用服务：

```bash
ros2 service call /vision_imu/recalibrate std_srvs/srv/Empty
```

#### 3.3 卡尔曼滤波消零漂原理

陀螺仪积分角度**短期平滑但有零漂**（零偏积分会随时间无限累加）；加速度计由重力方向算角度**长期无漂但抖动大**（振动、运动加速度干扰）。卡尔曼滤波把两者融合：

- **预测**：`angle += (gyro - bias) × dt`，bias 作为状态量随时间随机游走；
- **观测**：`z = atan2(ay, az)`（roll）、`atan2(-ax, √(ay²+az²))`（pitch）；
- **更新**：卡尔曼增益自动决定这一帧更信谁——陀螺稳定时信陀螺，加速度计变化明显时用观测把 bias 拉回来。

**姿态零基准（关键）**：校准时记录当前重力方向作为零基准，输出的是"相对校准姿态的倾角"，所以传感器正放、倒放、侧放都稳定——不会出现绝对角度在 ±180° 附近跨 atan2 分支剧烈跳变（实测修复前静止峰峰 38°，修复后 0.06°）。加速度计只在模长接近 1g（无运动加速度污染）时参与修正；静止时靠它锁定角度，配合零速修正把残余零偏收敛到 0。

上电先静止采样求陀螺零偏（硬件校准），运行中卡尔曼在线估计残余零偏（软件校准）。自检实测：陀螺零漂 3°/s，6 秒内 bias 估计收敛到 2.87，静止角稳定 0.14°；实机静止 200 帧峰峰仅 0.06°。

**yaw 的限制（如实说明）**：MPU6050 没有磁力计，重力方向给不出航向参考，因此 yaw 只能靠陀螺积分，无法彻底消除零漂。本项目在"三轴角速度接近 0 且加速度接近 1g"判定为静止时，让 yaw 缓慢向 0 衰减（`yaw_decay`）来抑制漂移。要绝对航向需加磁力计（如 MPU9250/QMC5883L）做九轴融合。

**部署坑**：多次重启 IMU 节点会残留"幽灵发布者"——进程死了但 DDS 发现信息要几十秒才过期，多个节点同时发布 `/imu/angles` 会让角度乱跳。重启后务必确认 `ros2 topic info /imu/angles` 的 Publisher count = 1。

### 4. 安卓 App

用 Android Studio 打开 `android_app/`，地址栏填 `<设备IP>:8000`（局域网），令牌留空，先点「测试」再点「连接」。也可用 GitHub Actions 自动构建 APK：推送后进入仓库 Actions 页，`Build VisionMonitor APK` 跑完在 Artifacts 下载 `VisionMonitor-debug`。App 要求 Android 7.0+（API 24），依赖 OkHttp 4.12，需 API 35 SDK 与 JDK 17。

## 底层原理详解

> 这一节回答"数据怎么从传感器变成屏幕上的画面"：每一层用什么格式、什么协议、在哪打包、在哪解算、为什么这么选、不用会怎样。

### 0. 全链路一图看懂

```
物理世界
  │  光（摄像头）/ 角速度与加速度（MPU6050）
  ▼
[设备层]  USB 摄像头 ──USB 2.0 / UVC──► /dev/video0        MPU6050 ──I2C──► /dev/i2c-1
  │                                                              │
  ▼                                                              ▼
[采集层]  vision_cam (C++)                                  vision_imu (Python)
          V4L2 读帧 → imencode JPEG                         smbus2 读寄存器 → 卡尔曼
  │                                                              │
  ├── ROS 2 topic /image_raw/compressed ──┐                      ├── ROS 2 topic /imu/angles
  │   (DDS / RTPS, BEST_EFFORT, depth 1)  │                      │   (DDS / RTPS, BEST_EFFORT, depth 1)
  ▼                                      ▼                      ▼
[解算层]                         vision_detect (Python, 三线程)
                                  spin 收数据 / preview 推流 / infer 推理
  │                                      │
  │                          WebSocket /ws       [4B 头长][JSON 头][JPEG 字节]
  │                          WebSocket /ws/imu   {"roll":..,"pitch":..,"yaw":..}
  ▼                                      ▼
[应用层]                     浏览器 Canvas / Android Kotlin App
                              解帧 → 解 JSON → 显示 JPEG → 按矢量坐标画框
```

**打包发生在**：`vision_cam`（JPEG 编码）、`vision_detect`（WebSocket 帧组装）、`vision_imu`（角度数组）。
**解算发生在**：`vision_detect`（YOLO 推理）、浏览器/App（帧解析 + 画框 + 3D 陀螺仪渲染）。

### 1. 平台与整体架构

| 项目 | 值 |
|---|---|
| 主控平台 | 树莓派 5（4 核 ARM Cortex-A76, 8GB, aarch64）+ Ubuntu 24.04 LTS |
| 中间件 | ROS 2 Jazzy（DDS 通信） |
| 推理框架 | PyTorch 2.5.1 CPU + Ultralytics 8.3.0 |
| Web 服务 | FastAPI + uvicorn（ASGI） |
| 前端 | 原生 HTML5 Canvas + 原生 Kotlin（无前端框架） |
| 总线 | USB 2.0（摄像头）+ I2C1（IMU） |

**会不会有问题（诚实清单）**：
- **CPU 无 NPU**：YOLO11n 推理 180~330ms，只能异步跑，画面和框不同步（滞后一帧）
- **USB 等时传输**：带宽不够时内核交出半截帧 → 靠 SOI/EOI 校验丢弃
- **I2C 无磁力计**：yaw 无法消除零漂，只能静止衰减
- **DDS 幽灵发布者**：节点重启后旧发布者信息要几十秒过期，多节点同发会让角度乱跳
- **system 时钟不同步**：跨机算 `lat_ms` 会出假值，所以延迟改用本地单调时钟
- **microSD 随机 IO 慢**：但图像在内存处理，影响小

### 2. USB 摄像头：格式、数据量、V4L2

**UVC（USB Video Class）**：免驱标准。摄像头插上后不需装驱动，内核自动识别为一个视频设备 `/dev/video0`。

**USB 传输类型对比**：

| 类型 | 特点 | 用途 | 本项目 |
|---|---|---|---|
| 等时传输 Isochronous | 按时到达、允许丢包、无重传 | 视频流 | ✅ 摄像头走这个 |
| 批量传输 Bulk | 可靠、有重传、不保证时限 | 打印/U 盘 | 不用 |
| 中断传输 Interrupt | 小数据、低延迟轮询 | 鼠标/HID | 不用 |
| 控制传输 Control | 配置用 | 枚举设备 | 初始化时用 |

视频选等时传输是因为**实时性 > 完整性**：丢一帧无所谓，但重传会造成卡顿和延迟堆积（队头阻塞）。

**数据量计算**（640×480）：

| 格式 | 每像素 | 每帧大小 | 20fps 带宽 | 评价 |
|---|---|---|---|---|
| YUYV（未压缩） | 2 字节 | 614,400 B ≈ 600 KB | 12 MB/s | 原始，USB 带宽吃紧 |
| MJPG（JPEG 压缩） | 可变 | 40~52 KB | 0.8~1 MB/s | ✅ 压缩 12 倍，本项目用 |
| RGB24 | 3 字节 | 921,600 B ≈ 900 KB | 18 MB/s | 更大，不用 |

USB 2.0 理论 480Mbps（60MB/s），但等时传输会预留带宽，实际可用约 40MB/s——所以 600KB×20fps=12MB/s 虽能跑，但和其他设备共享时容易掉帧，MJPG 更稳。

**V4L2 是什么**：Video4Linux2，Linux 内核的视频设备驱动框架。它把摄像头抽象成文件 `/dev/video0`，应用层通过 `ioctl()` 设置格式、通过 `mmap()` 或 `read()` 取帧。OpenCV 的 `cv::VideoCapture(0)` 底层就是调 V4L2。

**为什么不手动设 FOURCC/分辨率**：本项目摄像头（`0c45:64ab`）实测强制设置 `CAP_V4L2 + FOURCC=MJPG + 锁控件` 会得到**纯白帧**（像素 mean=253, std=2.4），朴素 `VideoCapture(0)` 让内核自选最优参数才是真实画面（mean≈148, std≈52）。这就是"设备兼容性 > 显式控制"的实战教训。

### 3. I2C 与 MPU6050：波形、协议、为什么

**I2C（Inter-Integrated Circuit）**：两线制（SDA 数据 + SCL 时钟），开漏输出 + 上拉电阻，主从架构。树莓派 GPIO2/GPIO3 是硬件 I2C1，板上自带 1.8kΩ 上拉。

**I2C 一帧完整波形**（读 MPU6050 寄存器为例）：

```
空闲:    SCL ───────────────────────────────────────
         SDA ─────────────────────────────────────── (都高)

起始位S: SCL ───┐                                    SCL 高时 SDA 拉低
         SDA ───┴─── 低

地址帧:  SCL ─┬─┬─┬─┬─┬─┬─┬─┬─┬─                    8 个时钟
         SDA  0x68<<1 | R/W(1=读)                   7位地址 + 1位读写

ACK:     SCL ───────────┬─                          第9个时钟
         SDA ───────────┴──低──                    从机拉低应答

数据帧:  SCL ─┬─┬─┬─┬─┬─┬─┬─┬─┬─                    8 位数据
         SDA  D7 D6 D5 D4 D3 D2 D1 D0

NACK:    主机拉高 SDA（读最后一字节时）

停止位P: SCL ───────────────┐                       SCL 高时 SDA 拉高
         SDA ───────────────┴── 高
```

**为什么用 I2C**：MPU6050 只有 100Hz/200Hz 的低速数据（每轴 16bit × 6 轴 ≈ 12 字节），I2C 400kHz 足够，且只占 2 根线，适合传感器。

**不用 I2C 会怎样**：换 SPI 要 4 根线（CS/SCK/MOSI/MISO）但更快（1MHz+）；换 UART 要 2 根线但只能点对点、无地址（不能多个传感器共线）；I2C 的优势是**一根总线挂多个设备**（靠 7 位地址区分，MPU6050 是 0x68/0x69）。

**传感器传输方式速查**：

| 传感器 | 常用接口 | 速率 | 为什么 | 不用会怎样 |
|---|---|---|---|---|
| MPU6050 陀螺仪 | I2C / SPI | 400kHz / 1MHz | 低速小数据，I2C 省脚 | SPI 更快但费脚；UART 无寻址 |
| 摄像头 | USB UVC | 480Mbps | 大数据量视频 | 并口 DVP 线多、MIPI CSI 需专用座 |
| GPS | UART | 9600~115200 | 文本协议 NMEA，中速 | I2C 距离短不适合 |
| 编码器 | GPIO 中断 / PWM | — | 实时计数 | 轮询会丢脉冲 |
| 温湿度 (DS18B20) | 1-Wire | 16kbps | 一根线挂多个 | 成本高 |

### 4. ROS 2 DDS：进程间怎么传

**DDS（Data Distribution Service）**：发布-订阅中间件，用 RTPS 协议 over UDP。特点：
- **去中心化**：没有 ROS 1 的 master，节点自动发现彼此
- **QoS 可配**：可靠性、历史深度、持久性等
- **同机零拷贝**：同一台机器上的发布者/订阅者自动走共享内存，传输 <1ms
- **CDR 序列化**：ROS 消息用 Common Data Representation 编码（二进制，比 JSON 紧凑）

**本项目 QoS 设置**：

```python
QoSProfile(
    depth=1,                              # 队列只存1帧
    history=HistoryPolicy.KEEP_LAST,      # 保留最新
    reliability=ReliabilityPolicy.BEST_EFFORT,  # 不重传
)
```

**为什么这么设**：见"流量控制"节——实时视频要"最新"不要"全部"。

### 5. 数据帧打包：帧头帧尾、在哪打包、为什么

**WebSocket 图像帧格式**（自定义二进制协议）：

```
┌─────────────┬──────────────────┬─────────────────────┐
│ 4 字节头长   │ N 字节 JSON 头    │ JPEG 图像字节        │
│ uint32 小端  │ UTF-8 编码        │ SOI...EOI           │
│ = N          │ 元数据            │ FF D8 ... FF D9     │
└─────────────┴──────────────────┴─────────────────────┘
 ↑ 帧头(长度)   ↑ 帧头(内容)        ↑ 帧尾(EOI 标记)
```

**两层"帧头帧尾"别混淆**：
1. **自定义帧的帧头**：4 字节长度 + JSON（告诉你图像多大、有哪些框、什么时间）
2. **JPEG 自身的帧头帧尾**：`FF D8`(SOI, Start of Image) 开头、`FF D9`(EOI, End of Image) 结尾——用于坏帧检测

**打包位置**：`detect_node.py` 的 `Hub.pack()`：

```python
def pack(self):
    return struct.pack('<I', len(self.header)) + self.header + self.jpeg
    #      ↑ 4字节小端 uint32      ↑ JSON 头            ↑ JPEG 字节
```

**解算位置**：
- 浏览器 `index.html` 的 `drawFrame()`：读 4 字节头长 → 切 JSON → 切 JPEG → `Blob` + `Image` 解码 → Canvas 画框
- 安卓 `MainActivity.kt` + `FrameView.kt`：同样解析，ImageView 显示、Canvas 叠加框

**为什么用 4 字节头长 + JSON 头**：
- **定长前缀**：接收端先读 4 字节就知道后面多长，可以一次收完整帧，不用分隔符（JPEG 字节里可能出现任意值，不能靠特殊字符分割）
- **JSON 可读**：调试时直接打印，比 protobuf 直观；头只有 200~500 字节，占一帧 52KB 的 <1%，性能无损
- **发原图 + 矢量框**：框只是坐标（几十字节），让前端画——清晰可缩放、可交互，且框和画面物理分离不可能错位。如果服务端把框画进像素再压缩，既费时又损画质

**为什么不用 protobuf**：protobuf 是序列化格式（不是消息中间件），比 JSON 小 3~10 倍。但本项目网络传输仅约 5ms、推理占 180ms，换 protobuf 省的是零点几毫秒，对端到端延迟无影响，还要引入 `protobufjs` 增加前端复杂度——**收益远小于成本**。

### 6. 互补滤波 vs 卡尔曼滤波：原理与评估

**问题背景**：陀螺仪积分角度**短期准、长期漂**（零偏积分无限累加）；加速度计由重力算角度**长期准、短期抖**（振动干扰）。两者互补。

**互补滤波（Complementary Filter）**：

```
angle = α × (angle + gyro_rate × dt) + (1-α) × accel_angle
```

- `α` 通常 0.98：98% 信陀螺（短期平滑），2% 信加速度计（长期拉回）
- 本质：陀螺高通 + 加速度计低通，一个参数搞定，计算极轻

**卡尔曼滤波（Kalman Filter）**：把"信谁"变成**时变的卡尔曼增益 K**，由协方差自动计算：

```
状态 x = [angle, bias]   （角度 + 陀螺零偏）

预测:  angle += (gyro - bias) × dt
       P = F·P·Fᵀ + Q        （协方差传播）

观测:  z = accel_angle
       K = P·Hᵀ·(H·P·Hᵀ + R)⁻¹   （卡尔曼增益）
       x = x + K·(z - H·x)        （用观测修正）
       P = (I - K·H)·P

Q = 过程噪声（陀螺漂移）, R = 观测噪声（加速度计抖动）
```

**本项目用的"卡尔曼 + 零速修正"混合方案**：
- `q_angle=0.001, q_bias=0.003, r_measure=0.5`：r 调大 = 更信陀螺（抗抖动）
- 姿态零基准：校准时记录重力方向，输出"相对校准姿态的倾角"，避开 atan2 跨 ±180° 跳变
- 零速修正（ZUPT）：静止时把估计的 bias 进一步收敛到 0

**为什么不用纯互补滤波**：互补滤波无法估计零偏（没有 bias 状态），只能靠固定 α 折中；卡尔曼能**在线估计 bias 并扣除**，长期漂移更小。代价是计算复杂（矩阵运算），但 MPU6050 只有 2 个一维滤波器，CPU 完全吃得下。

**怎么评估哪个算法更好**（工程方法）：

| 评估维度 | 方法 | 本项目的实测 |
|---|---|---|
| 静止稳定性 | 记录静止 N 帧，算标准差/峰峰值 | 修复前 roll 峰峰 38°，卡尔曼重写后 0.06° |
| 零漂速率 | 静止放置 10 分钟，看角度变化率 | bias 估计收敛到真值 ±0.02°/s |
| 阶跃响应 | 快速转 30° 再停，测收敛时间和超调 | 插值系数 0.55 → 约 3 帧收敛 |
| 动态跟踪 | 匀速转动，比较输出与真值 | 最大误差 1.36° |
| 计算开销 | `perf_counter` 测每帧滤波耗时 | 忽略不计（<0.01ms） |

**测试口诀**：先把传感器固定不动看漂不漂（稳态），再快速晃动看跟不跟手（动态），两者都好才算好。只调参数不测量等于没调。

### 7. 数据流向上每一层怎么设置才能达到目标

| 目标 | 在哪设置 | 怎么设 | 达到的效果 |
|---|---|---|---|
| 摄像头 20fps 不白屏 | `cam_node.cpp` | 朴素 `VideoCapture(0)`，不设 FOURCC | 真实画面，不强制参数 |
| 进程间不积压 | `detect_node.py` QoS | `BEST_EFFORT + depth 1` | 丢旧保新，延迟有上界 |
| 图像流畅不被推理拖 | `detect_node.py` 三线程 | preview 线程不等 infer | 20fps 推流、延迟 7~50ms |
| 角度实时 | `imu_node.py` + `/ws/imu` | 100Hz 独立 WebSocket | 角度 124Hz，与图像解耦 |
| 坏帧不撕裂 | `cam_node.cpp` + `detect_node.py` | SOI/EOI 校验 | 半截帧丢弃并计数 |
| 画面卡顿可感知 | `detect_node.py` header | `fresh` 字段 | 前端提示"视频信号中断" |
| 公网安全 | `detect.yaml` token | URL 带 token + Cookie + WS 校验 | 陌生人打不开 |
| IMU 消零漂 | `imu_node.py` 卡尔曼 | 姿态零基准 + ZUPT | 静止峰峰 0.06° |

---

## 应用层技术

### 四层协议栈速览

| 层级 | 协议 / 技术 | 作用 | 选型理由 |
|---|---|---|---|
| L1 设备层 | USB 2.0 + UVC / I2C | 图像与姿态进内存 | 详见[USB](#2-usb-摄像头格式数据量v4l2)与[I2C](#3-i2c-与-mpu6050波形协议为什么)节 |
| L2 进程间 | ROS 2 DDS / RTPS | 采集 → 推理 | 去中心化无 master，QoS 可配，同机共享内存零拷贝；CDR 序列化 |
| L3 网络层 | WebSocket over TCP | 结果 → 浏览器 / App | 一次握手长连接双向推送，比 HTTP 轮询省去每次请求头 |
| L4 应用层 | HTTP + Canvas | 页面加载、健康检查、画框 | 框用矢量坐标由前端绘制，框与图物理分离 |

### 流量控制（核心）

QoS 取 `BEST_EFFORT + KEEP_LAST(1)`：不重传、不确认，队列只存 1 帧，新帧覆盖旧帧，推理节点永远拿到最新帧，延迟有上界。原方案 `RELIABLE` + 队列深度 100 在采集 20fps / 推理 3fps 时积压 61MB，端到端延迟 956ms。

**本质权衡**：实时系统要的是"最新"而不是"全部"。视频丢一两帧人眼无感，但看几秒前的画面无法接受——可靠性与时效性的经典取舍。

三层流控：源端按 fps 节流；传输层 DDS 丢旧保新；消费端取走即清空。WebSocket 层版本号去重，无新帧不占带宽；N 个客户端读同一份共享槽，只增加 N 次网络发送，不是 N 倍推理。

### 性能分解（推理是瓶颈）

| 阶段 | 估算耗时 | 依据 |
|---|---|---|
| 摄像头曝光 + USB 传输 | ~40-50ms | 20fps 节拍 + USB 2.0 传 40~52KB |
| OpenCV 解码 + JPEG 编码 | ~10-20ms | 640×480 软解 / 压缩 |
| DDS 进程间传输 | <1ms | 同机共享内存零拷贝 |
| **YOLO11n 推理** | **180~330ms（实测）** | 主要瓶颈，独立线程异步 |
| 后处理 + WebSocket 推送 | ~4-10ms | 少量框、局域网 |
| 前端解码渲染 | ~10-16ms | Canvas 画框 |

网络仅约 5ms，优化网络收益极小，优先级应是 **模型/算力 > 采集参数 > 网络**。CNN 计算量 ∝ 输入图像面积：640²→320² 是 4 倍面积差，实测约 3 倍加速。树莓派 5 无 NPU，CPU 推理这个水平正常；`torch.set_num_threads(4)` 用满 4 核。

### 网页技术

FastAPI 提供 `GET /`、`GET /health`、`WS /ws`、`WS /ws/imu`；uvicorn 作为 ASGI 服务器，事件循环 + 协程单进程支撑多 WebSocket 客户端（同步框架每连接占一线程会爆炸）；HTML5 Canvas 画原图与矢量框；asyncio 每客户端一个轮询协程互不阻塞。

### 三线程解耦（实时性关键）

detect_node 进程内三条线程各司其职，互不阻塞：

| 线程 | 职责 | 频率 |
|---|---|---|
| spin | `spin_once` 只做回调（图像解码 + IMU 写共享槽），绝不推理 | 跟随话题 |
| preview | 取最新帧直接 JPEG 编码推流，**不等推理** | ~20 fps |
| infer | 独立对最新帧推理，结果写回检测框缓存 | 3~6 fps |

**为什么这样改**：原架构在单个 worker 里"推理完才推流"，图像帧率被推理拖到 7fps、延迟 172ms；IMU 角度也塞在帧头里跟着变成 7Hz。解耦后图像按采集帧率推（20fps、延迟 7~50ms），检测框异步更新（滞后一帧但视觉无感），IMU 走独立 `/ws/imu` 通道保持 100Hz。前端 `requestAnimationFrame` 直接显示原始角度（100Hz 已足够顺滑，插值反而引入滞后）渲染 3D 陀螺仪。

代价：检测框比画面滞后约一帧（180~330ms），但画面流畅度和角度实时性大幅提升——实时系统要"实时"不要"同步"。

## YOLO 模型

**当前部署：Ultralytics 官方开源 YOLO11n**（`yolo11n.pt`，MIT/AGPL 许可，从 HuggingFace 镜像下载）。COCO 80 类通用检测：person / bicycle / car / phone / cup 等日常物体。替换只需改 `detect.yaml` 的 `model` 路径并重启推理节点；模型加载失败自动降级纯预览。

**历史训练记录（旧模型已归档到树莓派 `~/model_backup/`）**：
- 数字模型：魔搭 `YOLO_digits640`，40 训练 + 10 验证，mAP50=0.253 → 50 张图不够，基本不可用
- 图形模型：自生成 circle/triangle/square 100 张，mAP50=0.402 → 能检出但有误检漏检
- 结论：50~100 张小数据集精度不足是数据量硬约束，不是代码缺陷。经验值：200 张 mAP≈0.7，500 张≈0.85，2000+ 张接近实用。要认真做建议用显卡训练。

**迁移学习**：加载 COCO 预训练权重微调比从零训练收敛快。换成自己的模型时把 `detect.yaml` 的 `model` 指向新权重、`imgsz` 按模型要求调整即可。

## 鲁棒性优化

- **推理可选降级**：模型路径错 / 权重损坏 / torch 异常时 `try/except` 捕获，只打 WARN 并自动切纯预览，画面照常推；帧头和 `/health` 新增 `detect` 字段标示模式。故障隔离，不让链路整体挂掉。
- **坏帧检测（JPEG SOI/EOI）**：UVC 走 USB 等时传输，带宽不够时内核交出半截帧，浏览器解出彩条撕裂画面。JPEG 头 `FF D8`(SOI)、尾 `FF D9`(EOI)，采集端 `imencode` 后校验、推理端解码前再校验，坏帧丢弃并计入 `bad` 字段。坏帧数持续上涨说明链路带宽不足，应降分辨率/帧率而非加缓冲。

## 公网访问（frp + token）

局域网只能同 WiFi 看。想用 4G/5G 看，用 frp 把端口转发出去：

```
手机(4G) --http://云主机IP:18000--> 云主机(frps) --隧道--> 树莓派(frpc) --127.0.0.1:8000--> 网页服务
```

云主机只跑 frps 转发一个端口，不存代码、不存画面帧。需公网 IP 云主机，安全组放行 7000（控制）与 18000（画面）。

1. 云主机装 frps：下载 frp 解压，编辑 `frps.toml` 改 `auth.token` 为强密码，`nohup ./frps -c frps.toml > frps.log 2>&1 &`。
2. 树莓派装 frpc（aarch64 版本）：编辑 `frpc.toml` 填 `serverAddr` 与同款 `auth.token`，`nohup ./frpc -c frpc.toml > frpc.log 2>&1 &`，日志出现 `login to server success` 即成功。
3. **必须设 token**：在 `detect.yaml` 的 `vision_detect.ros__parameters` 下加 `token: "你的访问令牌"` 并重启推理节点。浏览器首次打开 `http://云主机IP:18000/?token=你的访问令牌` 会种 7 天 Cookie，之后直接开即可；WebSocket `/ws?token=...` 握手校验，错误返回 4403。
4. App 填地址 `http://云主机IP:18000` + 令牌即可远程看。

**注意**：frp 的 `auth.token` 与网页的 `token` 是两回事，都要改；token 不要用默认值。不想公网访问时停掉 frpc，局域网不受影响。公网带宽建议降码率（`detect.yaml` quality 降到 70 或摄像头降到 640×480@15fps）。

## 安卓 App 接入

**手机不能作为"监听端口"的服务端**（手机在 NAT 后无公网 IP，外部无法主动连接）。正确模型是 App 作为**客户端**主动连 `ws://服务器IP:8000/ws`，解析 `[4B 头长][JSON][JPEG]` 二进制帧，ImageView 显示 JPEG、自定义 FrameView 叠加检测框。服务端无需任何改动，App 只是又一个客户端。

- **局域网**：手机与树莓派同一 WiFi，地址填 `<设备IP>:8000`，令牌留空，点「测试」再点「连接」。
- **公网**：按上节配好 frp，地址填 `http://云主机IP:18000`，令牌填服务端 token。
- **状态栏**：显示模式（推理 / 纯预览）、接收帧率、推理耗时、延迟、目标数、坏帧数。纯预览是服务端降级，不是 App 故障。
- 心跳 20s 保活（公网穿透防 NAT 超时）；`usesCleartextTraffic="true"` 允许局域网明文 WS。

## 关键问题排查

| 问题 | 定位方法 | 解决方案 |
|---|---|---|
| 摄像头纯白帧 | 逐格式抓帧做像素均值/方差统计（白帧 mean=253 std=2.4，正常 mean=148 std=52） | 去掉强制 FOURCC / 控件，改回朴素 `VideoCapture(0)` |
| apt 依赖冲突 | 日志定位 liblz4/libzstd/libdeflate 版本不匹配 | `--allow-downgrades` 降级运行库 |
| pip 拖数 GB CUDA 包 | 分析依赖树发现 ultralytics 间接升级 torch | 先装 CPU torch + 手动补依赖，再 `--no-deps` 装 ultralytics |
| Git LFS 指针文件导致图片损坏 | 文件头是 `version https://git-lfs...` 文本 | 装 git-lfs 并 `git lfs pull` |
| ROS 2 版本不匹配 | 多来源交叉验证系统版本 | Ubuntu 24.04 用官方支持的 Jazzy，22.04 用 Humble |
| APP 连不上但浏览器能开 | — | 地址要带 `http://` 和端口，先点「测试连接」 |
| 能看到页面但一直"等待第一帧" | — | 网页 token 通过但 WebSocket 没带 token，确认用带 token 的地址 |

## 局限与改进

1. **模型精度不足**：当前小数据集模型不可用，增至 200-500 张即可明显改善。
2. **实时性受限**：CPU 推理上限约 9fps；INT8 量化可 2-3 倍加速，导出 ONNX + NPU 可 5-10 倍，理论极限约 20-25fps，再高必须上 NPU。
3. **对时**：跨机部署时 `lat_ms` 用两端时钟算，需 chrony 对时否则出假值；同机链路不受影响。
4. **分段耗时**：除推理 112ms 为实测外，其余阶段为理论推算，待逐段打点回填。

## 与同类方案对比

技术路线与参考项目 `ros2-vision-stack` 高度同源（同样四段链路、QoS 丢旧保新、帧格式、前端画框）。本项目优势在**自己完成小数据集训练与部署、性能量化与原理分析、原生 App 直接解析协议**；参考项目在 V4L2 mmap 零拷贝采集、坏帧检测、拔插重连、端侧截图录像、跨机对时等工程鲁棒性上更完整。本项目已补齐推理降级、坏帧检测、frp、token 等增强项。

## License

MIT
