#!/bin/bash
# 环境自检：只读，不修改任何东西。
# 用法：bash verify_env.sh
source /opt/ros/humble/setup.bash 2>/dev/null
PROJ="${VISION_PROJECT:-$HOME/vision_project}"
PY="${VISION_PYTHON:-$HOME/venv/bin/python3}"

echo "=== 系统 ==="
lsb_release -d 2>/dev/null
echo "ROS_DISTRO=$ROS_DISTRO"
echo "=== 工具 ==="
for t in colcon git curl python3; do
  command -v "$t" >/dev/null 2>&1 && echo "  $t: $(command -v $t)" || echo "  $t: 缺失"
done
echo "=== ROS 包 ==="
for p in rclcpp sensor_msgs; do
  ros2 pkg prefix "$p" >/dev/null 2>&1 && echo "  $p: 有" || echo "  $p: 缺失"
done
echo "=== Python 环境 ==="
[ -x "$PY" ] && "$PY" -c "
import sys
print('  python:', sys.version.split()[0])
for m in ['torch','ultralytics','cv2','numpy','fastapi','uvicorn','rclpy']:
    try:
        mm=__import__(m); print('  %s: %s' % (m, getattr(mm,'__version__','ok')))
    except Exception as e:
        print('  %s: 缺失 (%s)' % (m, e))
" || echo "  venv 未建: $PY"
echo "=== 权重 ==="
ls -lh "$HOME/yolov8n.pt" 2>/dev/null || echo "  缺失 ~/yolov8n.pt"
echo "=== 摄像头 ==="
for d in /dev/video*; do [ -e "$d" ] && echo "  $d"; done
echo "=== 项目 ==="
[ -d "$PROJ/ros2_ws/src" ] && echo "  源码在 $PROJ/ros2_ws/src" || echo "  未找到 $PROJ"
