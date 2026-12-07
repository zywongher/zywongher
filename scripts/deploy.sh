#!/bin/bash
# 从开发机一键同步项目到虚拟机/两台机器。
# 用法：HOST=<VM_USER>@<VM_IP> bash scripts/deploy.sh
#       HOST=<VM_USER>@<VM_IP> bash scripts/deploy.sh --build
set -o pipefail

HOST="${HOST:-<VM_USER>@<VM_IP>}"
PROJ="${VISION_PROJECT:-$HOME/vision_project}"
BUILD="${1:-}"

echo "同步 $PROJ -> $HOST:~/vision_project"
rsync -avz --exclude 'ros2_ws/build' --exclude 'ros2_ws/install' \
  --exclude 'ros2_ws/log' --exclude 'venv' --exclude 'node_modules' \
  --exclude '*.pt' --exclude '__pycache__' \
  "$PROJ/" "$HOST:~/vision_project/"

if [ "$BUILD" = "--build" ]; then
  echo "远程编译..."
  ssh "$HOST" 'cd ~/vision_project/ros2_ws && source /opt/ros/humble/setup.bash && \
    colcon build --packages-select vision_cam vision_probe --cmake-args -DCMAKE_BUILD_TYPE=Release && \
    colcon build --packages-select vision_detect --symlink-install'
fi
echo "完成"
