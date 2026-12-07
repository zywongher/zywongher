#!/bin/bash
# 虚拟机一键配置脚本 —— Ubuntu 22.04 + ROS 2 Humble
# 前置：ROS 2 Humble 已装（本虚拟机已确认装好）。本脚本负责：
#   1. 建 venv（--system-site-packages，Python 3.10）
#   2. 装 CPU 版 torch + 推理依赖
#   3. 下载 yolov8n 权重
#   4. 装 v4l2 / ffmpeg / v4l2loopback（假摄像头用）
# 注意：不要用 set -u（ROS setup.bash 引用未定义变量会静默退出）。
set -o pipefail

PROJ="${VISION_PROJECT:-$HOME/vision_project}"
PY="${VISION_PYTHON:-$HOME/venv/bin/python3}"
MISSION="yolov8n"

echo "============================================"
echo " 视觉链路环境配置 (Ubuntu 22.04 / Humble)"
echo " 项目目录: $PROJ"
echo "============================================"

# ---- 1. 系统依赖 ----
echo "[1/5] 安装系统依赖..."
sudo apt update
sudo apt install -y \
  python3-venv python3-pip \
  libopencv-dev \
  v4l-utils ffmpeg \
  curl wget

# ---- 2. venv ----
echo "[2/5] 建立 Python venv..."
if [ ! -x "$PY" ]; then
  python3 -m venv --system-site-packages "$HOME/venv"
fi
"$HOME/venv/bin/pip" install --upgrade pip setuptools wheel -i https://pypi.tuna.tsinghua.edu.cn/simple

# ---- 3. torch CPU 版 ----
echo "[3/5] 安装 CPU 版 torch + torchvision..."
"$HOME/venv/bin/pip" install \
  torch==2.5.1+cpu torchvision==0.20.1+cpu \
  --index-url https://download.pytorch.org/whl/cpu \
  || echo "警告: CPU 版 torch 固定版本安装失败，尝试不带版本号:"
if ! "$PY" -c "import torch" 2>/dev/null; then
  "$HOME/venv/bin/pip" install torch torchvision \
    --index-url https://download.pytorch.org/whl/cpu
fi

# ---- 4. 推理依赖 ----
echo "[4/5] 安装 ultralytics/opencv/fastapi..."
"$HOME/venv/bin/pip" install -r "$PROJ/ros2_ws/src/vision_detect/requirements.txt" \
  -i https://pypi.tuna.tsinghua.edu.cn/simple
# numpy 必须 1.x
"$HOME/venv/bin/pip" install "numpy==1.26.4" --force-reinstall \
  -i https://pypi.tuna.tsinghua.edu.cn/simple

# ---- 5. 下载权重 ----
echo "[5/5] 下载 YOLOv8n 权重..."
if [ ! -f "$HOME/${MISSION}.pt" ]; then
  "$HOME/venv/bin/python3" - <<'PYEOF'
from ultralytics import YOLO
m = YOLO('yolov8n.pt')  # 自动下载到当前目录
print('权重已下载: yolov8n.pt')
PYEOF
  if [ -f "yolov8n.pt" ]; then
    mv -f yolov8n.pt "$HOME/yolov8n.pt"
  fi
fi

# ---- 验证 ----
echo "============================================"
echo "  环境自检"
echo "============================================"
"$PY" -c "import torch, ultralytics, cv2, numpy, fastapi, uvicorn; \
print('torch', torch.__version__); \
print('ultralytics', ultralytics.__version__); \
print('opencv', cv2.__version__); \
print('numpy', numpy.__version__)" || echo "自检失败，请把日志发我"
ls -lh "$HOME/yolov8n.pt" 2>/dev/null || echo "警告: 权重未就位"

echo "完成。下一步：编译工作空间（见 README 第2步）。"
