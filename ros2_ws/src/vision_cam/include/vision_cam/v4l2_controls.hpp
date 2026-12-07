// V4L2 控件直写封装：不 fork v4l2-ctl 子进程，用 VIDIOC_S_CTRL 直接下发。
#pragma once

#include <string>

namespace vision_cam {

struct V4l2ControlSet {
  int exposure = -1;    // 单位 100µs，-1 表示不设置
  int gain = -1;        // -1 表示不设置
  int brightness = -1;  // -1 表示不设置
};

// 返回成功下发的控件数量；打不开设备返回 -1。
// 顺序固定：关动态降帧 → 关自动增益 → 手动曝光 → 曝光时间 → 增益 → 亮度。
// 每个控件写完回读校验，驱动截断时打印警告到 stderr。
int apply_controls(const std::string& device, const V4l2ControlSet& ctl);

}  // namespace vision_cam
