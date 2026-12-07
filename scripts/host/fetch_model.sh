#!/bin/bash
# 下载 YOLOv8n 权重到 ~/yolov8n.pt（仓库不放二进制）。
set -o pipefail
PY="${VISION_PYTHON:-$HOME/venv/bin/python3}"

if [ -f "$HOME/yolov8n.pt" ]; then
  echo "权重已存在: $HOME/yolov8n.pt"
  exit 0
fi
echo "下载 yolov8n.pt ..."
cd "$HOME"
"$PY" - <<'PYEOF'
from ultralytics import YOLO
YOLO('yolov8n.pt')
PYEOF
ls -lh "$HOME/yolov8n.pt"
