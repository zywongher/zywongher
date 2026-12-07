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
- **可训练**：数据集生成、模型训练、部署验证全流程

## 性能指标（实测，树莓派 4B / Ubuntu 24.04 / ROS 2 Jazzy）

| 指标 | 优化前 | 优化后 |
|---|---|---|
| 推理帧率 | 3.0 fps | **8.5 fps** |
| 单帧推理耗时 | 332 ms | **112 ms** |
| 端到端延迟 | 371 ms | **143 ms** |
| 采集帧率 | — | **20 fps**（帧间隔标准差 0.0002s） |
| 采集画面 | — | 640×480，约 52 KB/帧，真实画面非白帧 |
| 局域网访问 | — | HTTP 200 |

## 目录结构

```
vision_project/
├── ros2_ws/           ROS 2 工作空间：三个节点（采集 / 推理 / 链路探针）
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
colcon build --packages-select vision_detect --symlink-install
source install/setup.bash

# 终端 A：采集
ros2 run vision_cam cam_node --ros-args --params-file install/vision_cam/share/vision_cam/config/cam.yaml
# 终端 B：推理 + Web 服务
<venv>/bin/python3 install/vision_detect/lib/vision_detect/detect_node \
  --ros-args --params-file install/vision_detect/share/vision_detect/config/detect.yaml
```

浏览器打开 `http://<设备IP>:8000`；健康检查 `curl http://<设备IP>:8000/health`。

**摄像头关键坑**：必须用最朴素的方式打开 `cv::VideoCapture(0)`，不指定后端、不设 FOURCC / 分辨率 / 控件。本项目摄像头（`0c45:64ab`）实测强制设置 MJPG + 控件会得到纯白帧（mean=253, std=2.4），朴素打开才是真实画面（mean≈148, std≈52）。`cam.yaml` 里的分辨率 / fourcc / 控件参数已标注"不使用"，换摄像头时也不要打开。运行用户需加入 `video` 组才能访问 `/dev/video*`。

### 3. 安卓 App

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

JSON 头：`{"w":640,"h":480,"dets":[{"x1":..,"y1":..,"x2":..,"y2":..,"cls":2,"name":"square","conf":0.51}],"fps":8.5,"infer_ms":112,"lat_ms":143,"n":146,"detect":true,"bad":0}`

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

FastAPI 提供 `GET /`、`GET /health`、`WS /ws`；uvicorn 作为 ASGI 服务器，事件循环 + 协程单进程支撑多 WebSocket 客户端（同步框架每连接占一线程会爆炸）；HTML5 Canvas 画原图与矢量框；asyncio 每客户端一个轮询协程互不阻塞。

## YOLO 模型训练（如实说明精度）

- **数字模型**：魔搭社区 `YOLO_digits640`（印刷体 + 手写数字 0-9，Apache 2.0），完整 5000 训练 + 200 验证；按"100 张以内"要求抽取 **40 训练 + 10 验证**，YOLOv8n 15 epoch、imgsz 240、CPU，约 6 分钟，产出 `digits_best.pt`（5.4MB）。**精度 mAP50=0.253、Precision≈0.01 → 基本不可用**。
- **图形模型**：按电赛 C 题规格（白底黑实心图形、旋转、多目标）自动生成 circle/triangle/square 三类共 100 张，YOLOv8n 20 epoch、imgsz 320，约 12 分钟，产出 `shapes_best.pt`。**mAP50=0.402**，验证图上能检出三类但有误检漏检。
- **结论**：50 张图（每类仅 4-5 张）不足以支撑 10 类数字检测，泛化能力几乎没有，这是数据量硬约束而非代码缺陷。经验值：50 张 mAP≈0.25 不可用，200 张≈0.7 能用，500 张≈0.85 稳定，2000+ 张接近实用。若要认真做，建议在带显卡的机器上用 2000 张训练约 20 分钟，精度可达 0.9+，训完把 best.pt 传回树莓派。
- **迁移学习**：加载 COCO 预训练权重微调，比从零训练收敛更快。切回通用 COCO 模型（80 类）时把 `detect.yaml` 的 `model` 改回对应权重、`imgsz` 改回 640，通用模型精度高但慢（3fps / 371ms）。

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
