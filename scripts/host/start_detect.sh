#!/bin/bash
# 启动主机端检测服务（后台）+ 自动打开浏览器。
# 行为：已在跑 -> 直接开浏览器；没在跑 -> 后台起 detect_node，等 /health 通。
# 用 setsid + nohup：脚本退出后节点继续跑，关掉终端也不影响。
# 注意不能用 set -u：ROS 的 setup.bash 引用未定义变量会静默退出。
set -o pipefail

PROJ="${VISION_PROJECT:-$HOME/vision_project}"
WS="$PROJ/ros2_ws"
URL="http://127.0.0.1:8000"
LOG=/tmp/vision-detect.log
PIDFILE=/tmp/vision-detect.pid
PY="${VISION_PYTHON:-$HOME/venv/bin/python3}"

open_browser() {
  command -v xdg-open >/dev/null && xdg-open "$URL" >/dev/null 2>&1 &
}
pid_alive() {
  [ -f "$PIDFILE" ] || return 1
  local p; p=$(cat "$PIDFILE" 2>/dev/null)
  [ -n "$p" ] && kill -0 "$p" 2>/dev/null
}

if pid_alive; then
  echo "已在运行 (pid $(cat "$PIDFILE"))，直接打开页面"
  open_browser
  exit 0
fi
if [ ! -x "$PY" ]; then
  echo "找不到 $PY（YOLO 推理依赖 venv 里的 ultralytics/torch）"
  exit 1
fi

if ! curl -s --max-time 1 "$URL/health" >/dev/null 2>&1; then
  rm -f "$PIDFILE"
  source /opt/ros/humble/setup.bash
  source "$WS/install/setup.bash"
  # 双机有线直连时才启用 wire.xml；单机测试不设
  # [ -f "$PROJ/config/wire.xml" ] && export FASTRTPS_DEFAULT_PROFILES_FILE="$PROJ/config/wire.xml"
  setsid nohup "$PY" \
    "$WS/install/vision_detect/lib/vision_detect/detect_node" \
    --ros-args \
    --params-file "$WS/install/vision_detect/share/vision_detect/config/detect.yaml" \
    > "$LOG" 2>&1 < /dev/null &
  # 权重加载 + DDS 发现约 5~10s，最多等 30s
  for _ in $(seq 1 60); do
    if curl -s --max-time 1 "$URL/health" >/dev/null 2>&1; then break; fi
    sleep 0.5
  done
fi

if curl -s --max-time 2 "$URL/health" >/dev/null 2>&1; then
  pgrep -f "vision_detect/detect_nod[e]" | head -1 > "$PIDFILE"
  echo "已启动 (pid $(cat "$PIDFILE"))：$URL"
  echo "局域网访问: http://<VM_IP>:8000"
  open_browser
else
  echo "启动失败，日志末尾："
  tail -20 "$LOG" 2>/dev/null
  exit 1
fi
