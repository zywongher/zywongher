# 实时视觉识别系统：USB 摄像头 → ROS 2 → YOLO → WebSocket → 多端查看

一套运行在 Linux/树莓派上的端到端实时视觉识别链路，支持浏览器、安卓手机、桌面端远程查看画面与检测框，并包含 YOLO 模型训练与部署的完整流程。

```
USB 摄像头 → V4L2 采集 → ROS 2 DDS → YOLOv8n 推理 → WebSocket → 浏览器 / Android App / Tauri 桌面端
```

## 核心特性

- **实时链路**：摄像头 20fps 采集，ROS 2 QoS `BEST_EFFORT + KEEP_LAST(1)` 丢旧保新，端到端延迟约 143ms
- **YOLO 推理**：YOLOv8n，支持切换模型；模型加载失败自动降级为纯预览（画面照常显示）
- **多端查看**：浏览器零安装、Android App（原生 Kotlin）、Tauri 桌面端
- **鲁棒性**：JPEG 头尾（SOI/EOI）坏帧检测、版本号去重推送、单份共享槽广播
- **公网访问**：可选 frp 穿透 + token 访问控制，手机 4G 也能看
- **可训练**：含数据集生成、模型训练、部署验证的完整文档

## 性能指标（实测，树莓派 4B / Ubuntu 24.04 / ROS 2 Jazzy）

| 指标 | 优化前 | 优化后 |
|---|---|---|
| 推理帧率 | 3.0 fps | **8.5 fps** |
| 推理耗时 | 332 ms | **112 ms** |
| 端到端延迟 | 371 ms | **143 ms** |
| 采集帧率 | — | **20 fps** |

## 目录结构

```
vision_project/
├── ros2_ws/           ROS 2 工作空间：三个节点（采集/推理/探针）
├── scripts/           部署、启动、体检脚本
├── config/            系统配置模板
├── docs/              技术文档（部署手册、训练说明、深度技术总结等）
├── tauri-app/          Tauri 桌面端
├── android_app/        安卓手机 App（Kotlin + OkHttp）
└── frp/                公网穿透配置模板
```

## 快速开始

### 1. 环境

Ubuntu 22.04 + ROS 2 Humble 或 Ubuntu 24.04 + ROS 2 Jazzy，Python 3.10/3.12，OpenCV 4.x，ultralytics + PyTorch（CPU 即可）。

### 2. 编译与启动

```bash
cd ros2_ws
source /opt/ros/<你的ROS版本>/setup.bash
colcon build --symlink-install
source install/setup.bash

# 终端 A：采集
ros2 run vision_cam cam_node --ros-args --params-file install/vision_cam/share/vision_cam/config/cam.yaml
# 终端 B：推理 + Web 服务
<venv>/bin/python3 install/vision_detect/lib/vision_detect/detect_node --ros-args --params-file install/vision_detect/share/vision_detect/config/detect.yaml
```

浏览器打开 `http://<设备IP>:8000`。

### 3. 安卓 App

用 Android Studio 打开 `android_app/`，输入设备地址（局域网 IP 或 frp 公网地址）即可查看。详见 `android_app/README.md`。

## 文档

| 文档 | 内容 |
|---|---|
| `docs/树莓派部署手册.md` | 从零部署到树莓派 |
| `docs/深度技术总结.md` | 通信协议、流量控制、性能分析、底层原理 |
| `docs/项目成果汇报.md` | 量化成果与技术方法 |
| `docs/数字识别训练说明.md` | YOLO 训练与模型部署 |
| `frp/README.md` | 公网穿透配置 |
| `android_app/README.md` | 安卓 App 使用 |

## License

MIT
