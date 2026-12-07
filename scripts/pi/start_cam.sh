#!/bin/bash
# 启动采集节点（前台运行，Ctrl-C 停止）。改 YAML 后重启即可，不用重编译。
set -o pipefail
PROJ="${VISION_PROJECT:-$HOME/vision_project}"
WS="$PROJ/ros2_ws"

source /opt/ros/humble/setup.bash
source "$WS/install/setup.bash"

# 单机测试不要设 wire.xml；双机有线直连时才启用：
# [ -f "$PROJ/config/wire.xml" ] && export FASTRTPS_DEFAULT_PROFILES_FILE="$PROJ/config/wire.xml"

echo "启动 vision_cam（Ctrl-C 停止）..."
exec ros2 run vision_cam cam_node \
  --ros-args --params-file "$WS/install/vision_cam/share/vision_cam/config/cam.yaml"
