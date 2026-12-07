#!/bin/bash
# 查看检测服务状态。
echo "=== 健康状态 ==="
curl -s --max-time 2 http://127.0.0.1:8000/health || echo "服务未响应"
echo
echo "=== 进程 ==="
pgrep -af "vision_detect/detect_nod[e]" || echo "无检测进程"
echo "=== 日志末尾 ==="
tail -10 /tmp/vision-detect.log 2>/dev/null || echo "无日志"
