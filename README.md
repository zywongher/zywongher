# 实时视觉识别系统：USB 摄像头 → ROS 2 → YOLO → WebSocket → 多端查看

一套运行在 Linux / 树莓派上的端到端实时视觉识别链路：摄像头采集、ROS 2 传输、YOLO 推理、WebSocket 推流，浏览器和安卓手机远程查看画面与检测框。包含在 100 张以内小数据集上完成 YOLO 训练与部署验证的完整过程。

```
USB 摄像头 --USB/UVC--> 采集节点 --ROS 2 DDS--> 推理节点 --WebSocket/TCP--> 浏览器 / Android App
   (物理层)                (进程间)               (网络层)                 (应用层)
```

## 核心特性

- **实时链路**：采集 20fps，ROS 2 QoS `BEST_EFFORT + KEEP_LAST(1)` 丢旧保新，端到端延迟约 143ms
- **YOLO 推理**：YOLOv8n，可切换模型；模型加载失败自动降级为纯预览（画面照常显示）
- **多端查看**：浏览器零安装、原生 Kotlin 安卓 App，共用同一地址
- **鲁棒性**：JPEG 头尾（SOI/EOI）坏帧检测、版本号去重推送、单份共享槽广播
- **公网访问**：可选 frp 穿透 + token 访问控制，手机 4G 也能看
- **MPU6050 姿态**：I2C 读陀螺仪 + 加速度计，卡尔曼滤波在线消零漂，监控页面实时显示 roll/pitch/yaw 与姿态仪
- **可训练**：数据集生成、模型训练、部署验证全流程

## 性能指标（实测，树莓派 4B / Ubuntu 24.04 / ROS 2 Jazzy）

| 指标 | 优化前 | 优化后 |
|---|---|---|
| 图像推流帧率 | 7.4 fps（推理阻塞） | **27 fps**（推流与推理解耦） |
| 端到端延迟 | 172 ms | **7 ms**（推流不等推理） |
| 推理帧率 | 3.0 fps | 7~8 fps（独立线程异步） |
| 单帧推理耗时 | 332 ms | 112~158 ms |
| IMU 角度更新率 | 7.4 Hz（绑在图像帧上） | **100 Hz**（独立 `/ws/imu` 通道，实测 124Hz） |
| 采集帧率 | — | **20 fps**（帧间隔标准差 0.0002s） |
| 采集画面 | — | 640×480，约 52 KB/帧，真实画面非白帧 |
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
└── frp/               公网穿透配置模板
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

`detect_node` 订阅该话题，**另开独立 WebSocket `/ws/imu` 以 100Hz 直接推送角度**——不绑在图像帧上，所以陀螺仪数值和 3D 显示的实时性 = IMU 采样率（100Hz），与图像 27fps、推理 7fps 完全无关。前端直接显示原始角度、不做插值（100Hz 数据本身已足够顺滑，插值反而引入滞后）。图像帧头仍带 `imu` 快照作为旧客户端兜底。IMU 节点不在线时前端显示"未连接"，画面与检测不受影响。重新校准（保持静止）可调用服务：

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

## 技术原理

### 四层协议栈

| 层级 | 协议 / 技术 | 作用 | 选型理由 |
|---|---|---|---|
| L1 设备层 | USB 2.0 + UVC | 摄像头图像进内存 | UVC 免驱；MJPG 一帧 52KB，YUYV 原始一帧 614KB（12 倍），USB 带宽吃不下 20fps |
| L2 进程间 | ROS 2 DDS / RTPS | 采集 → 推理 | 去中心化无 master，QoS 可配，同机自动走共享内存零拷贝；序列化用 CDR |
| L3 网络层 | WebSocket over TCP | 推理结果 → 浏览器 / App | 一次握手长连接双向推送，比 HTTP 轮询省去每次请求头 |
| L4 应用层 | HTTP + Canvas | 页面加载、健康检查、画框 | 检测框用矢量坐标由前端绘制，框与图物理分离，不可能错位 |

### 推流帧格式（自定义二进制协议）

```
[4 字节 uint32 小端 = JSON 头长度 N][N 字节 UTF-8 JSON][JPEG 图像字节]
```

JSON 头：`{"w":640,"h":480,"dets":[{"x1":..,"y1":..,"x2":..,"y2":..,"cls":2,"name":"square","conf":0.51}],"fps":8.5,"infer_ms":112,"lat_ms":143,"n":146,"detect":true,"bad":0,"imu":{"roll":3.2,"pitch":-1.5,"yaw":12.0,"gx":0.1,"gy":-0.2,"gz":0.4,"temp":36.7,"bias_x":0.02,"bias_y":-0.01,"still":true,"valid":true}}`（`imu` 为 MPU6050 姿态，`null` 表示未连接）

服务端发原图 + 矢量框，而不是把框画进图里：框只有几十字节，画进像素要重新压缩、损失画质；前端 Canvas 画框清晰可缩放、可交互。

### 流量控制（核心）

QoS 取 `BEST_EFFORT + KEEP_LAST(1)`：不重传、不确认，队列只存 1 帧，新帧覆盖旧帧，推理节点永远拿到最新帧，延迟有上界。原方案 `RELIABLE` + 队列深度 100 在采集 20fps / 推理 3fps 时积压 61MB，端到端延迟 956ms。

**本质权衡**：实时系统要的是"最新"而不是"全部"。视频丢一两帧人眼无感，但看几秒前的画面无法接受——这是可靠性与时效性的经典取舍。

三层流控：源端按 fps 节流；传输层 DDS 丢旧保新；消费端取走即清空。WebSocket 层 8ms 轮询 + 版本号去重，无新帧不占带宽；N 个客户端读同一份共享槽，只增加 N 次网络发送，不是 N 倍推理。

### 关于 protobuf

本项目**没有使用 protobuf**。进程间用 ROS 2 DDS（CDR 序列化），网络侧用自定义二进制帧 + JSON 头。protobuf 是序列化格式而非消息中间件；【实测】网络传输仅约 5ms，推理占 112ms，把 JSON 头换成 protobuf 省的是几百字节和零点几毫秒，对端到端延迟几乎无影响，且浏览器端要引入 protobufjs 增加复杂度。若传输的检测框数据量大，可考虑用它替换 JSON 头。

### 性能分解（推理是绝对瓶颈）

| 阶段 | 估算耗时 | 依据 |
|---|---|---|
| 摄像头曝光 + USB 传输 | ~40-50ms | 20fps 节拍 + USB 2.0 传 52KB |
| OpenCV 解码 + JPEG 编码 | ~10-20ms | 640×480 软解 / 压缩 |
| DDS 进程间传输 | <1ms | 同机共享内存零拷贝 |
| **YOLO 推理** | **~112ms（实测）** | 主要瓶颈，占端到端约 78% |
| 后处理 + WebSocket 推送 | ~4-10ms | 少量框、局域网 |
| 前端解码渲染 | ~10-16ms | Canvas 画框 |

> 除"YOLO 推理 112ms"为实测外，其余为理论推算，待实测回填。网络仅约 5ms，优化网络收益极小，优先级应是 **模型/算力 > 采集参数 > 网络**。

CNN 计算量 ∝ 输入图像面积（H×W）：640²=409600，320²=102400，4 倍面积差，实测 3 倍加速。`imgsz` 640→320 是帧率提升主因。树莓派 4B 无 NPU，YOLOv8n（2.7M 参数、6.8 GFLOPs）在 CPU 上 112ms 属正常；`torch.set_num_threads(4)` 用满 4 核。

### 网页技术

FastAPI 提供 `GET /`、`GET /health`、`WS /ws`、`WS /ws/imu`；uvicorn 作为 ASGI 服务器，事件循环 + 协程单进程支撑多 WebSocket 客户端（同步框架每连接占一线程会爆炸）；HTML5 Canvas 画原图与矢量框；asyncio 每客户端一个轮询协程互不阻塞。

### 三线程解耦（实时性关键）

detect_node 进程内三条线程各司其职，互不阻塞：

| 线程 | 职责 | 频率 |
|---|---|---|
| spin | `spin_once` 只做回调（图像解码 + IMU 写共享槽），绝不推理 | 跟随话题 |
| preview | 取最新帧直接 JPEG 编码推流，**不等推理** | 27 fps |
| infer | 独立对最新帧推理，结果写回检测框缓存 | 7~8 fps |

**为什么这样改**：原架构在单个 worker 里"推理完才推流"，图像帧率被推理拖到 7fps、延迟 172ms；IMU 角度也塞在帧头里，跟着变成 7Hz。解耦后图像按采集帧率推（27fps、延迟 7ms），检测框异步更新（滞后一帧但视觉无感），IMU 走独立 `/ws/imu` 通道保持 50Hz。前端用 `requestAnimationFrame` + 角度插值把 50Hz 数据平滑到 60fps 渲染 3D 陀螺仪。

代价：检测框比画面滞后约一帧（~130ms），但画面流畅度和角度实时性大幅提升——实时系统里这是正确的取舍（要"实时"不要"同步"）。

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
