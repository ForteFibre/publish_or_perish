// 戦車ゲームの練習 半自動の解答例: 一番近い敵に砲塔を向け, 向いたら撃つ. 走るのはキー (このノードは走らない).
// 受ける: /tank/pose (自分の位置), /tank/enemies (敵の位置), /tank/turret_now (今の砲塔の向き)
// 送る:   /tank/turret (砲塔を向ける向き)
// 呼ぶ:   /tank/fire (撃つ)
#include <chrono>
#include <cmath>
#include <optional>

#include "geometry_msgs/msg/pose.hpp"
#include "geometry_msgs/msg/pose_array.hpp"
#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/float64.hpp"
#include "std_srvs/srv/trigger.hpp"

using namespace std::chrono_literals;
using Trigger = std_srvs::srv::Trigger;

namespace
{
double wrap(double a)
{
  return std::atan2(std::sin(a), std::cos(a));
}
}  // namespace

class TankSemi : public rclcpp::Node
{
public:
  TankSemi()
  : Node("tank_semi")
  {
    pose_sub_ = create_subscription<geometry_msgs::msg::Pose>(
      "/tank/pose", 10, [this](const geometry_msgs::msg::Pose & m) {pose_ = m;});
    enemies_sub_ = create_subscription<geometry_msgs::msg::PoseArray>(
      "/tank/enemies", 10, [this](const geometry_msgs::msg::PoseArray & m) {enemies_ = m;});
    turret_sub_ = create_subscription<std_msgs::msg::Float64>(
      "/tank/turret_now", 10, [this](const std_msgs::msg::Float64 & m) {turret_now_ = m.data;});
    turret_pub_ = create_publisher<std_msgs::msg::Float64>("/tank/turret", 10);
    fire_ = create_client<Trigger>("/tank/fire");
    last_fire_ = now();
    timer_ = create_wall_timer(50ms, [this] {on_timer();});
  }

private:
  void on_timer()
  {
    if (!pose_ || enemies_.poses.empty()) {
      return;
    }
    // 一番近い敵
    const auto & p = pose_->position;
    double best = 1e9, angle = 0.0;
    for (const auto & e : enemies_.poses) {
      const double dx = e.position.x - p.x, dy = e.position.y - p.y;
      const double d = std::hypot(dx, dy);
      if (d < best) {
        best = d;
        angle = std::atan2(dy, dx);
      }
    }
    std_msgs::msg::Float64 out;
    out.data = angle;
    turret_pub_->publish(out);
    // 向いていて, 前に撃ってから 0.6 秒たっていて, 返事待ちでなければ撃つ
    if (std::abs(wrap(angle - turret_now_)) < 0.05 && !busy_ && (now() - last_fire_).seconds() > 0.6) {
      busy_ = true;
      last_fire_ = now();
      fire_->async_send_request(
        std::make_shared<Trigger::Request>(),
        [this](rclcpp::Client<Trigger>::SharedFuture future) {
          RCLCPP_INFO(get_logger(), "%s", future.get()->message.c_str());
          busy_ = false;
        });
    }
  }

  rclcpp::Subscription<geometry_msgs::msg::Pose>::SharedPtr pose_sub_;
  rclcpp::Subscription<geometry_msgs::msg::PoseArray>::SharedPtr enemies_sub_;
  rclcpp::Subscription<std_msgs::msg::Float64>::SharedPtr turret_sub_;
  rclcpp::Publisher<std_msgs::msg::Float64>::SharedPtr turret_pub_;
  rclcpp::Client<Trigger>::SharedPtr fire_;
  rclcpp::TimerBase::SharedPtr timer_;
  std::optional<geometry_msgs::msg::Pose> pose_;
  geometry_msgs::msg::PoseArray enemies_;
  double turret_now_ = 0.0;
  bool busy_ = false;
  rclcpp::Time last_fire_;
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<TankSemi>());
  rclcpp::shutdown();
  return 0;
}
