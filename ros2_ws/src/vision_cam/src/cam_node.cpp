// 采集节点：V4L2 → JPEG → sensor_msgs/CompressedImage
//
// 关键实测结论（2026-12-05 树莓派）：
//   这颗摄像头（0c45:64ab）用最朴素的 cv::VideoCapture(0) 能正常出画面，
//   但强制设 FOURCC=MJPG / CAP_PROP_FPS / buffersize / 锁 V4L2 控件
//   反而导致输出纯白帧（mean=253, std=2.4）。
//   所以这里刻意不设任何 capture 参数，让驱动用默认格式（实测 640x480）。
//
// QoS：BEST_EFFORT + KEEP_LAST(1)，发布/订阅一致，宁可丢帧绝不排队。
// 节流：按 fps 参数睡到目标节拍，避免高速摄像头冲垮下游推理节点。
// 坏帧检测：发出前校验 JPEG 头(FFD8)/尾(FFD9)，坏帧丢弃并计数，防止前端画面撕裂。

#include <chrono>
#include <cstdint>
#include <memory>
#include <string>
#include <thread>
#include <vector>

#include <opencv2/core.hpp>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/videoio.hpp>

#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/compressed_image.hpp"

namespace vision_cam {

class CamNode : public rclcpp::Node {
 public:
  CamNode() : rclcpp::Node("vision_cam") {
    device_ = declare_parameter<std::string>("device", "/dev/video0");
    topic_ = declare_parameter<std::string>("topic", "/image_raw/compressed");
    fps_ = declare_parameter<double>("fps", 20.0);
    quality_ = declare_parameter<int>("quality", 80);
    frame_id_ = declare_parameter<std::string>("frame_id", "camera_optical_frame");
    print_every_ = declare_parameter<int>("print_every", 40);

    rclcpp::QoS qos(rclcpp::KeepLast(1));
    qos.best_effort();
    pub_ = create_publisher<sensor_msgs::msg::CompressedImage>(topic_, qos);
  }

  bool open_camera() {
    // 关键：用设备索引打开，不指定 CAP_V4L2、不设 FOURCC/分辨率/控件。
    // device_ 形如 "/dev/video0"，取其末尾数字作为索引。
    int index = 0;
    const std::string prefix = "/dev/video";
    if (device_.rfind(prefix, 0) == 0 && device_.size() > prefix.size()) {
      try {
        index = std::stoi(device_.substr(prefix.size()));
      } catch (...) {
        index = 0;
      }
    }
    cap_.open(index);  // 等价于 cv2.VideoCapture(0)
    if (!cap_.isOpened()) {
      RCLCPP_ERROR(get_logger(), "打不开摄像头（索引 %d，设备 %s）", index, device_.c_str());
      return false;
    }
    const int w = static_cast<int>(cap_.get(cv::CAP_PROP_FRAME_WIDTH));
    const int h = static_cast<int>(cap_.get(cv::CAP_PROP_FRAME_HEIGHT));
    RCLCPP_INFO(get_logger(), "摄像头已打开 (索引 %d) %dx%d -> %s (q%d)",
                index, w, h, topic_.c_str(), quality_);
    return true;
  }

  void run() {
    const double frame_interval = fps_ > 0 ? 1.0 / fps_ : 0.0;
    std::vector<uint8_t> jpeg;
    const std::vector<int> jpeg_params{cv::IMWRITE_JPEG_QUALITY, quality_};
    auto t0 = std::chrono::steady_clock::now();
    auto next_t = t0;
    int64_t n = 0;
    int64_t fail = 0;
    int64_t bad = 0;

    while (rclcpp::ok()) {
      cv::Mat frame;
      if (!cap_.read(frame) || frame.empty()) {
        if (++fail % 100 == 1) {
          RCLCPP_WARN(get_logger(), "取帧失败（累计 %ld 次）", static_cast<long>(fail));
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
        continue;
      }
      if (!cv::imencode(".jpg", frame, jpeg, jpeg_params)) {
        RCLCPP_WARN(get_logger(), "JPEG 编码失败");
        continue;
      }

      // 坏帧检测：SOI=FFD8 开头，EOI=FFD9 结尾。
      // MJPG 走等时传输，链路吃不下时内核可能交出半截帧，
      // 前端照样能解但会撕裂。这里最低成本挡掉头尾不对的帧。
      const bool soi_ok = jpeg.size() >= 2 &&
          jpeg[0] == 0xFF && jpeg[1] == 0xD8;
      const bool eoi_ok = jpeg.size() >= 2 &&
          jpeg[jpeg.size() - 2] == 0xFF && jpeg[jpeg.size() - 1] == 0xD9;
      if (!soi_ok || !eoi_ok) {
        ++bad;
        if (bad % 50 == 1) {
          RCLCPP_WARN(get_logger(), "坏帧丢弃（累计 %ld 帧，头/尾不完整）",
                      static_cast<long>(bad));
        }
        continue;
      }

      sensor_msgs::msg::CompressedImage msg;
      msg.header.stamp = now();
      msg.header.frame_id = frame_id_;
      msg.format = "jpeg";
      msg.data.assign(jpeg.begin(), jpeg.end());
      pub_->publish(msg);
      ++n;

      if (frame_interval > 0) {
        next_t += std::chrono::duration_cast<std::chrono::steady_clock::duration>(
            std::chrono::duration<double>(frame_interval));
        auto now_t = std::chrono::steady_clock::now();
        if (next_t > now_t) {
          std::this_thread::sleep_for(next_t - now_t);
        } else {
          next_t = now_t;
        }
      }

      if (print_every_ > 0 && n % print_every_ == 0) {
        const double dt = std::chrono::duration<double>(
            std::chrono::steady_clock::now() - t0).count();
        RCLCPP_INFO(get_logger(), "%ld 帧 | %5.1f fps | %5.1f KB/帧 | 坏帧 %ld",
                    static_cast<long>(n), n / dt, jpeg.size() / 1024.0,
                    static_cast<long>(bad));
      }
    }
  }

 private:
  cv::VideoCapture cap_;
  rclcpp::Publisher<sensor_msgs::msg::CompressedImage>::SharedPtr pub_;
  std::string device_;
  std::string topic_;
  std::string frame_id_;
  int quality_{80};
  int print_every_{40};
  double fps_{20.0};
};

}  // namespace vision_cam

int main(int argc, char** argv) {
  rclcpp::init(argc, argv);
  auto node = std::make_shared<vision_cam::CamNode>();
  if (!node->open_camera()) {
    rclcpp::shutdown();
    return 1;
  }
  node->run();
  rclcpp::shutdown();
  return 0;
}
