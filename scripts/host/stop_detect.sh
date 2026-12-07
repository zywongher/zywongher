#!/bin/bash
# 停止检测服务（用 pidfile，避免 pkill -f 匹配到自己的命令行）。
PIDFILE=/tmp/vision-detect.pid
if [ -f "$PIDFILE" ]; then
  p=$(cat "$PIDFILE" 2>/dev/null)
  if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then
    kill "$p" && echo "已停止 pid $p"
  fi
  rm -f "$PIDFILE"
else
  echo "没有找到 pidfile，服务可能未运行"
fi
