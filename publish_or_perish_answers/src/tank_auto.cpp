// 戦車ゲームの練習 自動の解答例: 走るのも砲塔も撃つのも, このノードが行う.
//   旗 (/tank/goal) があれば旗まで走る.
//   向かってくる弾 (/tank/bullets) があれば, その弾の通り道から外れる向きに走る. 無ければ止まる.
//   砲塔は一番近い敵に向け, 向いたら撃つ.
// 受ける: /tank/pose, /tank/enemies, /tank/bullets, /tank/turret_now, /tank/goal
// 送る:   /tank/cmd_vel, /tank/turret
// 呼ぶ:   /tank/fire
#include <algorithm>
#include <chrono>
#include <cmath>
#include <optional>

#include "geometry_msgs/msg/point.hpp"
#include "geometry_msgs/msg/pose.hpp"
#include "geometry_msgs/msg/pose_array.hpp"
#include "geometry_msgs/msg/twist.hpp"
#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/float64.hpp"
#include "std_srvs/srv/trigger.hpp"

using namespace std::chrono_literals;
using Trigger = std_srvs::srv::Trigger;

namespace
{
constexpr double kPi = 3.14159265358979323846;
double wrap(double a)
{
  return std::atan2(std::sin(a), std::cos(a));
}
// 盤の中で走ってよい範囲 [m] (盤は 8.0 x 5.6 m, 外周の石垣が 0.4 m)
constexpr double kMinX = 0.9, kMaxX = 7.1, kMinY = 0.9, kMaxY = 4.7;
}  // namespace

class TankAuto : public rclcpp::Node
{
public:
  TankAuto()
  : Node("tank_auto")
  {
    pose_sub_ = create_subscription<geometry_msgs::msg::Pose>(
      "/tank/pose", 10, [this](const geometry_msgs::msg::Pose & m) {pose_ = m;});
    enemies_sub_ = create_subscription<geometry_msgs::msg::PoseArray>(
      "/tank/enemies", 10, [this](const geometry_msgs::msg::PoseArray & m) {enemies_ = m;});
    bullets_sub_ = create_subscription<geometry_msgs::msg::PoseArray>(
      "/tank/bullets", 10, [this](const geometry_msgs::msg::PoseArray & m) {bullets_ = m;});
    turret_sub_ = create_subscription<std_msgs::msg::Float64>(
      "/tank/turret_now", 10, [this](const std_msgs::msg::Float64 & m) {turret_now_ = m.data;});
    goal_sub_ = create_subscription<geometry_msgs::msg::Point>(
      "/tank/goal", 10, [this](const geometry_msgs::msg::Point & m) {
        goal_ = m;
        goal_time_ = now();
      });
    cmd_pub_ = create_publisher<geometry_msgs::msg::Twist>("/tank/cmd_vel", 10);
    turret_pub_ = create_publisher<std_msgs::msg::Float64>("/tank/turret", 10);
    fire_ = create_client<Trigger>("/tank/fire");
    last_fire_ = now();
    goal_time_ = now() - rclcpp::Duration::from_seconds(10.0);
    timer_ = create_wall_timer(50ms, [this] {on_timer();});
  }

private:
  void on_timer()
  {
    if (!pose_) {
      return;
    }
    const auto & p = pose_->position;
    // 車体の向き: z 軸まわりだけ回っているクォータニオンから
    const double yaw = 2.0 * std::atan2(pose_->orientation.z, pose_->orientation.w);
    geometry_msgs::msg::Twist cmd;
    const bool has_goal = goal_ && (now() - goal_time_).seconds() < 0.5;
    if (has_goal) {
      drive_to(p.x, p.y, yaw, goal_->x, goal_->y, cmd);
    } else {
      dodge(p.x, p.y, yaw, cmd);
      if (!enemies_.poses.empty()) {
        const auto & e = nearest(p.x, p.y);
        aim_and_fire(std::atan2(e.position.y - p.y, e.position.x - p.x));
      }
    }
    cmd_pub_->publish(cmd);
  }

  const geometry_msgs::msg::Pose & nearest(double x, double y) const
  {
    return *std::min_element(
      enemies_.poses.begin(), enemies_.poses.end(), [x, y](const auto & a, const auto & b) {
        return std::hypot(a.position.x - x, a.position.y - y) < std::hypot(b.position.x - x, b.position.y - y);
      });
  }

  // 向きのずれに比例して回り, 向いてから進む
  void drive_to(double x, double y, double yaw, double gx, double gy, geometry_msgs::msg::Twist & cmd)
  {
    const double d = std::hypot(gx - x, gy - y);
    if (d < 0.1) {
      return;
    }
    const double err = wrap(std::atan2(gy - y, gx - x) - yaw);
    cmd.angular.z = std::clamp(3.0 * err, -3.0, 3.0);
    cmd.linear.x = std::abs(err) < 0.4 ? std::min(0.8, 1.5 * d) : 0.0;
  }

  // 3.5 m 以内に, 通り道が自分から 0.5 m 以内を通る弾があれば, 通り道から外れる向きに走る.
  // 外れる向きの先が盤の端なら, 逆の向きにする. 前進と後退のうち, 回る量が少ない方を使う
  void dodge(double x, double y, double yaw, geometry_msgs::msg::Twist & cmd)
  {
    double best = 1e9, move = 0.0;
    for (const auto & b : bullets_.poses) {
      const double h = 2.0 * std::atan2(b.orientation.z, b.orientation.w);
      const double ux = std::cos(h), uy = std::sin(h);
      const double rx = x - b.position.x, ry = y - b.position.y;
      const double ahead = rx * ux + ry * uy;    // 弾の進む向きに, 自分がどれだけ先にいるか
      const double side = ux * ry - uy * rx;     // 通り道から, 自分が左にどれだけ離れているか
      if (ahead > 0.0 && ahead < 3.5 && std::abs(side) < 0.5 && ahead < best) {
        best = ahead;
        move = side >= 0.0 ? h + kPi / 2 : h - kPi / 2;
        const double ax = x + 0.8 * std::cos(move), ay = y + 0.8 * std::sin(move);
        if (ax < kMinX || ax > kMaxX || ay < kMinY || ay > kMaxY) {
          move += kPi;
        }
      }
    }
    if (best > 1e8) {
      return;   // 向かってくる弾はない
    }
    double target = move, v = 0.9;
    if (std::abs(wrap(move - yaw)) > kPi / 2) {
      target = move + kPi;
      v = -0.9;
    }
    const double err = wrap(target - yaw);
    cmd.angular.z = std::clamp(4.0 * err, -3.0, 3.0);
    cmd.linear.x = v * std::max(0.0, std::cos(err));
  }

  void aim_and_fire(double angle)
  {
    std_msgs::msg::Float64 out;
    out.data = angle;
    turret_pub_->publish(out);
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
  rclcpp::Subscription<geometry_msgs::msg::PoseArray>::SharedPtr bullets_sub_;
  rclcpp::Subscription<std_msgs::msg::Float64>::SharedPtr turret_sub_;
  rclcpp::Subscription<geometry_msgs::msg::Point>::SharedPtr goal_sub_;
  rclcpp::Publisher<geometry_msgs::msg::Twist>::SharedPtr cmd_pub_;
  rclcpp::Publisher<std_msgs::msg::Float64>::SharedPtr turret_pub_;
  rclcpp::Client<Trigger>::SharedPtr fire_;
  rclcpp::TimerBase::SharedPtr timer_;
  std::optional<geometry_msgs::msg::Pose> pose_;
  std::optional<geometry_msgs::msg::Point> goal_;
  geometry_msgs::msg::PoseArray enemies_;
  geometry_msgs::msg::PoseArray bullets_;
  double turret_now_ = 0.0;
  bool busy_ = false;
  rclcpp::Time last_fire_;
  rclcpp::Time goal_time_;
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<TankAuto>());
  rclcpp::shutdown();
  return 0;
}
