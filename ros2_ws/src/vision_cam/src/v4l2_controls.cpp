// V4L2 控件直写实现。用 ioctl(VIDIOC_S_CTRL / VIDIOC_G_CTRL) 而非 fork 外部命令。
#include "vision_cam/v4l2_controls.hpp"

#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <linux/videodev2.h>
#include <sys/ioctl.h>
#include <unistd.h>

namespace vision_cam {
namespace {

// 写一个控件，回读校验；成功返回 0，失败返回 -1。
int set_ctrl(int fd, uint32_t id, int32_t value, const char* name) {
  struct v4l2_control ctrl {};
  ctrl.id = id;
  ctrl.value = value;
  if (::ioctl(fd, VIDIOC_S_CTRL, &ctrl) < 0) {
    std::fprintf(stderr, "[v4l2] 控件 %s (id=0x%x) 下发失败: %s\n",
                 name, id, std::strerror(errno));
    return -1;
  }
  struct v4l2_control readback {};
  readback.id = id;
  if (::ioctl(fd, VIDIOC_G_CTRL, &readback) == 0 && readback.value != value) {
    std::fprintf(stderr, "[v4l2] 警告: 控件 %s 请求 %d，驱动实际为 %d（被截断）\n",
                 name, value, readback.value);
  }
  return 0;
}

}  // namespace

int apply_controls(const std::string& device, const V4l2ControlSet& ctl) {
  // 不能加 O_NONBLOCK 之外的模式；控件设置是即时操作，打开即可。
  int fd = ::open(device.c_str(), O_RDWR);
  if (fd < 0) {
    std::fprintf(stderr, "[v4l2] 打开 %s 失败: %s\n", device.c_str(), std::strerror(errno));
    return -1;
  }
  int applied = 0;

#ifdef V4L2_CID_EXPOSURE_DYNAMIC_FRAMERATE
  // 关掉动态帧率：暗光下自动拉长曝光会把帧率压到 10fps。有些内核没有这个控件，失败可忽略。
  if (set_ctrl(fd, V4L2_CID_EXPOSURE_DYNAMIC_FRAMERATE, 0, "exposure_dynamic_framerate") == 0) {
    ++applied;
  }
#endif
  // 关自动增益：否则增益值会被驱动自动覆盖。
  if (set_ctrl(fd, V4L2_CID_AUTOGAIN, 0, "autogain") == 0) {
    ++applied;
  }
  // 切手动曝光（V4L2_EXPOSURE_MANUAL = 1）。
  if (set_ctrl(fd, V4L2_CID_EXPOSURE_AUTO, V4L2_EXPOSURE_MANUAL, "exposure_auto") == 0) {
    ++applied;
  }
  if (ctl.exposure >= 0) {
    if (set_ctrl(fd, V4L2_CID_EXPOSURE_ABSOLUTE, ctl.exposure, "exposure_absolute") == 0) {
      ++applied;
    }
  }
  if (ctl.gain >= 0) {
    if (set_ctrl(fd, V4L2_CID_GAIN, ctl.gain, "gain") == 0) {
      ++applied;
    }
  }
  if (ctl.brightness >= 0) {
    if (set_ctrl(fd, V4L2_CID_BRIGHTNESS, ctl.brightness, "brightness") == 0) {
      ++applied;
    }
  }

  ::close(fd);
  return applied;
}

}  // namespace vision_cam
