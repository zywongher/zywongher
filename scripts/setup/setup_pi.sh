#!/bin/bash
# 树莓派一键配置脚本 —— Ubuntu 24.04 (noble) + ROS 2 Jazzy + aarch64
# 前置：Ubuntu 24.04 已装好、能上网、sudo 可用。
# 负责：装 ROS 2 Jazzy + 系统依赖 + venv + CPU torch(aarch64) + 推理依赖 + 权重。
# 注意：不能用 set -u（ROS setup.bash 引用未定义变量会静默退出）。
set -o pipefail

PROJ="${VISION_PROJECT:-$HOME/vision_project}"
PY="${VISION_PYTHON:-$HOME/venv/bin/python3}"
MIRROR="https://pypi.tuna.tsinghua.edu.cn/simple"
# sudo 密码：优先用环境变量 SUDO_PASS，其次 <YOUR_PASSWORD>。用 sudo -S 从 stdin 读，后台不卡。
SUDO_PASS="${SUDO_PASS:-<YOUR_PASSWORD>}"
SUDO="sudo -S -p ''"

echo "============================================"
echo " 视觉链路环境配置 (树莓派 Ubuntu 24.04 / Jazzy / arm64)"
echo " 项目目录: $PROJ"
echo " 当前用户: $(whoami)"
echo "============================================"

# ---- 0. 确认系统 ----
CODENAME=$(. /etc/os-release && echo "$VERSION_CODENAME")
ARCH=$(dpkg --print-architecture)
echo "系统代号: $CODENAME  架构: $ARCH"
if [ "$CODENAME" != "noble" ]; then
  echo "警告: 本脚本针对 Ubuntu 24.04 (noble)，当前是 $CODENAME"
  echo "      若非 noble，ROS 2 版本需相应调整，请先确认。"
fi

# ---- 1. ROS 2 Jazzy ----
echo "[1/6] 安装 ROS 2 Jazzy..."
if [ ! -d /opt/ros/jazzy ]; then
  echo "$SUDO_PASS" | sudo -S apt update && echo "$SUDO_PASS" | sudo -S apt upgrade -y
  echo "$SUDO_PASS" | sudo -S apt install -y software-properties-common curl locales
  echo "$SUDO_PASS" | sudo -S add-apt-repository universe -y
  echo "$SUDO_PASS" | sudo -S curl -sSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key \
    -o /usr/share/keyrings/ros-archive-keyring.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] http://packages.ros.org/ros2/ubuntu noble main" > /tmp/ros2.list.tmp
  echo "$SUDO_PASS" | sudo -S cp /tmp/ros2.list.tmp /etc/apt/sources.list.d/ros2.list
  echo "$SUDO_PASS" | sudo -S apt update
  echo "$SUDO_PASS" | sudo -S apt install -y ros-jazzy-ros-base ros-dev-tools
else
  echo "ROS 2 Jazzy 已存在，跳过"
fi

# ---- 2. 系统依赖 ----
echo "[2/6] 安装系统依赖..."
echo "$SUDO_PASS" | sudo -S apt install -y \
  python3-venv python3-pip \
  libopencv-dev \
  v4l-utils ffmpeg \
  curl wget i2c-tools

# ---- 3. venv ----
echo "[3/6] 建立 Python venv..."
if [ ! -x "$PY" ]; then
  python3 -m venv --system-site-packages "$HOME/venv"
fi
"$HOME/venv/bin/pip" install --upgrade pip setuptools wheel -i "$MIRROR"

# ---- 4. torch CPU 版（aarch64 有官方 wheel）----
echo "[4/6] 安装 CPU 版 torch..."
if ! "$PY" -c "import torch" 2>/dev/null; then
  "$HOME/venv/bin/pip" install torch==2.5.1 torchvision==0.20.1 \
    --index-url https://download.pytorch.org/whl/cpu \
    || "$HOME/venv/bin/pip" install torch torchvision \
    --index-url https://download.pytorch.org/whl/cpu
fi

# ---- 5. 推理依赖 ----
echo "[5/6] 安装 ultralytics/opencv/fastapi..."
"$HOME/venv/bin/pip" install -r "$PROJ/ros2_ws/src/vision_detect/requirements.txt" -i "$MIRROR"
# numpy 锁 1.x（Python 3.12 可装 1.26.4，cv2/torch ABI 兼容）
"$HOME/venv/bin/pip" install "numpy==1.26.4" --force-reinstall -i "$MIRROR"

# websockets（uvicorn WebSocket 支持，之前踩过坑）
"$HOME/venv/bin/pip" install "websockets>=12.0" -i "$MIRROR"

# ---- 6. 权重 ----
echo "[6/6] 下载 YOLOv8n 权重..."
if [ ! -f "$HOME/yolov8n.pt" ]; then
  # 优先 ghproxy 镜像（GitHub 直连常不通）
  curl -sL --max-time 180 -o "$HOME/yolov8n.pt" \
    "https://gh-proxy.com/https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt"
  sz=$(stat -c%s "$HOME/yolov8n.pt" 2>/dev/null || echo 0)
  if [ "$sz" -lt 1000000 ]; then
    echo "镜像下载不完整($sz 字节)，改用 ultralytics 自动下载"
    rm -f "$HOME/yolov8n.pt"
    cd "$HOME"
    "$PY" -c "from ultralytics import YOLO; YOLO('yolov8n.pt')"
    [ -f yolov8n.pt ] && mv yolov8n.pt "$HOME/yolov8n.pt"
  fi
fi

# ---- 验证 ----
echo "============================================"
echo "  环境自检"
echo "============================================"
source /opt/ros/jazzy/setup.bash
echo "ROS_DISTRO=$ROS_DISTRO"
"$PY" -c "
import torch, ultralytics, cv2, numpy, fastapi, uvicorn, websockets
print('torch', torch.__version__)
print('ultralytics', ultralytics.__version__)
print('opencv', cv2.__version__)
print('numpy', numpy.__version__)
" || echo "自检失败，请把输出发我"
ls -lh "$HOME/yolov8n.pt" 2>/dev/null || echo "警告: 权重未就位"
echo "完成。下一步：编译工作空间（见 docs/树莓派部署手册.md）。"
