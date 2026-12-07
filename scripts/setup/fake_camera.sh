#!/bin/bash
# 造一个假 UVC 摄像头（虚拟机没有真实摄像头时用）。
# 通过 v4l2loopback 在 /dev/video9 造设备，用 ffmpeg 测试图推流。
# 用法：bash fake_camera.sh &  然后改 cam.yaml 的 device: /dev/video9
set -o pipefail

DEV=/dev/video9
echo "加载 v4l2loopback 到 $DEV ..."
sudo modprobe v4l2loopback video_nr=9 card_label="FakeCam" exclusive_caps=1 2>/dev/null \
  || { echo "modprobe 失败：可能需要先装 v4l2loopback-dkms"; exit 1; }

sleep 1
echo "推送测试图到 $DEV（Ctrl-C 停止）..."
ffmpeg -re -f lavfi -i "testsrc2=size=640x480:rate=20" \
  -vf format=yuv422p -f v4l2 "$DEV"
