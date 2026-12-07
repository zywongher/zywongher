// 链路探针：只订阅 /image_raw/compressed，不推理不显示。
// 统计：帧率、带宽、帧间隔分位(p50/p95/p99)、端到端延迟、卡顿次数。
// 用法：ros2 run vision_probe probe_node --ros-args -p seconds:=15.0

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <optional>
#include <thread>
#include <vector>

#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/compressed_image.hpp"

class ProbeNode : public rclcpp::Node {
 public:
  ProbeNode() : rclcpp::Node("vision_probe") {
    seconds_ = declare_parameter<double>("seconds", 10.0);
    topic_ = declare_parameter<std::string>("topic", "/image_raw/compressed");

    rclcpp::QoS qos(rclcpp::KeepLast(1));
    qos.best_effort();
    sub_ = create_subscription<sensor_msgs::msg::CompressedImage>(
        topic_, qos,
        [this](const sensor_msgs::msg::CompressedImage::SharedPtr msg) {
          auto now = std::chrono::steady_clock::now();
          if (last_) {
            double dt = std::chrono::duration<double>(now - *last_).count();
            gaps_.push_back(dt * 1000.0);
          }
          last_ = now;
          bytes_ += msg->data.size();
          ++n_;
          if (!t0_) t0_ = now;
          // 端到端延迟：本机收帧时刻 - 采集端打的时间戳（需两机对时）
          int64_t stamp_ns = msg->header.stamp.sec * 1000000000LL +
                             msg->header.stamp.nanosec;
          int64_t now_ns = now.time_since_epoch().count();
          if (stamp_ns > 0) {
            lat_.push_back((now_ns - stamp_ns) / 1000000.0);
          }
        });
  }

  void report() {
    if (n_ == 0) {
      RCLCPP_WARN(get_logger(), "未收到任何帧，检查采集节点是否启动、topic 是否一致");
      return;
    }
    double dur = std::chrono::duration<double>(
        std::chrono::steady_clock::now() - *t0_).count();
    double fps = n_ / dur;
    double mbps = bytes_ * 8.0 / dur / 1e6;
    double kb = bytes_ / static_cast<double>(n_) / 1024.0;

    auto pct = [](std::vector<double> v, double p) {
      if (v.empty()) return 0.0;
      std::sort(v.begin(), v.end());
      size_t idx = static_cast<size_t>(p * (v.size() - 1));
      return v[idx];
    };
    int stall = static_cast<int>(std::count_if(
        gaps_.begin(), gaps_.end(), [](double g) { return g > 200.0; }));

    RCLCPP_INFO(get_logger(), "====== 链路报告 (%.1fs) ======", dur);
    RCLCPP_INFO(get_logger(), "平均帧率   %.1f fps (%ld 帧)", fps, n_);
    RCLCPP_INFO(get_logger(), "平均带宽   %.2f Mbps", mbps);
    RCLCPP_INFO(get_logger(), "平均帧大小 %.1f KB", kb);
    RCLCPP_INFO(get_logger(), "帧间隔 p50/p95/p99  %.1f / %.1f / %.1f ms",
                pct(gaps_, 0.50), pct(gaps_, 0.95), pct(gaps_, 0.99));
    RCLCPP_INFO(get_logger(), "端到端延迟 p50 %.1f ms (需两机对时才有意义)",
                pct(lat_, 0.50));
    RCLCPP_INFO(get_logger(), "卡顿次数(>200ms) %d", stall);
  }

  bool done() const {
    return t0_ && std::chrono::duration<double>(
        std::chrono::steady_clock::now() - *t0_).count() >= seconds_;
  }

 private:
  double seconds_{10.0};
  std::string topic_;
  rclcpp::Subscription<sensor_msgs::msg::CompressedImage>::SharedPtr sub_;
  std::optional<std::chrono::steady_clock::time_point> t0_, last_;
  uint64_t n_{0}, bytes_{0};
  std::vector<double> gaps_, lat_;
};

int main(int argc, char** argv) {
  rclcpp::init(argc, argv);
  auto node = std::make_shared<ProbeNode>();
  while (rclcpp::ok() && !node->done()) {
    rclcpp::spin_some(node);
    std::this_thread::sleep_for(std::chrono::milliseconds(10));
  }
  node->report();
  rclcpp::shutdown();
  return 0;
}
