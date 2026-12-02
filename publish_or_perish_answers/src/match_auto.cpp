// 大会モード 練習「自動」の解答例: 人は何もせず, 自分のノードだけで満開宣言まで.
//   スタートゾーン → サイコロを押して目を 5 に → 桜ボトルの組 (5 本) をつかむ → 共通ゾーン 1〜5 に置く
//   → 次の組 → 6〜10 → 次の組 → 11, 12 → 合図 (満開宣言)
//   publish  : /robot/cmd_vel (Twist), /robot/arm/extend, /robot/arm/lift (Float64), /robot/hand/grip (Float64MultiArray)
//   subscribe: /robot/pose (Pose), /robot/arm/extend_now, /robot/arm/lift_now (Float64), /robot/hand/holding (Int32MultiArray)
//   service  : /robot/signal (std_srvs/Trigger)
// 位置は /robot/pose の座標 (原点はフィールドの中心, x 右, y 奥, 向き 0 = +x).
#include <algorithm>
#include <chrono>
#include <cmath>
#include <initializer_list>
#include <vector>

#include "geometry_msgs/msg/pose.hpp"
#include "geometry_msgs/msg/twist.hpp"
#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/float64.hpp"
#include "std_msgs/msg/float64_multi_array.hpp"
#include "std_msgs/msg/int32_multi_array.hpp"
#include "std_srvs/srv/trigger.hpp"

using namespace std::chrono_literals;
using Float64 = std_msgs::msg::Float64;
using Trigger = std_srvs::srv::Trigger;

class AutoNode : public rclcpp::Node
{
public:
  AutoNode()
  : Node("auto_node")
  {
    cmd_pub_ = create_publisher<geometry_msgs::msg::Twist>("/robot/cmd_vel", 10);
    extend_pub_ = create_publisher<Float64>("/robot/arm/extend", 10);
    lift_pub_ = create_publisher<Float64>("/robot/arm/lift", 10);
    grip_pub_ = create_publisher<std_msgs::msg::Float64MultiArray>("/robot/hand/grip", 10);
    pose_sub_ = create_subscription<geometry_msgs::msg::Pose>(
      "/robot/pose", 10, [this](const geometry_msgs::msg::Pose & m) {
        // 向きはクォータニオン. 床の上で回るだけなので, z と w から角度 [rad] が求まる
        x_ = m.position.x;
        y_ = m.position.y;
        th_ = 2.0 * std::atan2(m.orientation.z, m.orientation.w);
        has_pose_ = true;
      });
    extend_sub_ = create_subscription<Float64>(
      "/robot/arm/extend_now", 10, [this](const Float64 & m) {extend_now_ = m.data;});
    lift_sub_ = create_subscription<Float64>(
      "/robot/arm/lift_now", 10, [this](const Float64 & m) {lift_now_ = m.data;});
    holding_sub_ = create_subscription<std_msgs::msg::Int32MultiArray>(
      "/robot/hand/holding", 10, [this](const std_msgs::msg::Int32MultiArray & m) {
        holding_.assign(m.data.begin(), m.data.end());
      });
    signal_client_ = create_client<Trigger>("/robot/signal");
    plan();
    timer_ = create_wall_timer(50ms, [this] {on_timer();});
  }

private:
  struct Step
  {
    enum Kind { Goto, Arm, Grip, OpenOne, Wait, Signal } kind;
    // Goto: x, y, 向き, 速さの上限 / Arm: 伸び, 高さ (負なら変えない) / Grip: 0 開く〜1 閉じる / Wait: 秒
    double a = 0, b = 0, c = 0, d = 0;
  };
  static Step go(double x, double y, double yaw, double v = 2.0) {return {Step::Goto, x, y, yaw, v};}
  static Step arm(double extend, double lift) {return {Step::Arm, extend, lift, 0, 0};}
  static Step grip(double v) {return {Step::Grip, v, 0, 0, 0};}
  static Step wait(double sec) {return {Step::Wait, sec, 0, 0, 0};}

  static constexpr double PI = M_PI;
  // リフトの高さ [m]: 運ぶとき / 挟むとき / 置くとき (床まで下ろす).
  // マスを移るときも CARRY に上げる. 低いと, 持っている横の列のボトルが, 置いたばかりのボトル (高さ 0.213 m) を横切って倒す
  static constexpr double CARRY = 0.30, GRAB = 0.05, PLACE = 0.0;

  void add(std::initializer_list<Step> s) {steps_.insert(steps_.end(), s);}

  // やることの順番. 数字は試して決めた位置 [m]
  void plan()
  {
    // サイコロ (x -0.37): 右 (+x) を向いて手前 (x -0.76) へ. リフト 0.1 m でアームを伸ばして押すと 1 回転がる (1 → 5)
    add({go(-3.112, -3.112, 0), go(-0.76, -3.118, 0), arm(0.0, 0.10), arm(0.12, -1), arm(0.0, -1)});
    // まっすぐ奥 (y -2.1) へ出てから左へ行く. 斜めに行くと, 台車の角がエリア 1 と 2 の境の木枠 (y -2.76, x -1.86 より左) に当たる
    add({go(-0.76, -2.1, 0)});
    // 桜ボトルは 5 本ずつ 3 組. 組の真ん中の段の y が 1.462, 1.774, 2.086
    fetch(1.462);
    deliver({1, 2, 3, 4, 5});
    fetch(1.774);
    deliver({6, 7, 8, 9, 10});
    fetch(2.086);
    deliver({11, 12});
    steps_.push_back({Step::Signal});
  }

  // 桜ゾーンの組 (真ん中の段の y = yc) をつかむ. 左 (-x) を向き, アームを 0.15 m 伸ばして, 横からハンドを差し込む.
  // 機体の中心が x -2.897 のとき, 組の 2 列 (x -3.322 と -3.237) が爪の間に入る
  void fetch(double yc)
  {
    // 長い木枠の左の通り道 (x -2.68) を通る. 回るのは, 台車の角が木枠に当たらない y -2.1 と y 0.7 で
    // 置いたあとは, 空だった爪が閉じたまま残っている. 走り出す前に全部開ける
    add({grip(0.0), arm(0.15, CARRY), go(-2.68, -2.1, 0), go(-2.68, -2.1, PI), go(-2.68, 0.7, PI), go(-2.70, yc, PI),
      arm(-1, GRAB), go(-2.897, yc, PI, 0.3), grip(1.0), wait(0.5), arm(-1, CARRY),
      // つかんだら, まっすぐ右 (x -2.70) へ下がる. 斜めに下がると, 台車の角が桜ゾーンの下の木枠の端 (-2.962, 1.224) に当たる
      go(-2.70, yc, PI)});
  }

  // 白線の外 (x = -0.735) からアームを伸ばして, 共通ゾーンに 1 本ずつ置く
  void deliver(const std::vector<int> & zones)
  {
    add({go(-2.68, 0.7, PI), go(-2.68, 0.7, 0), go(-2.68, -2.1, 0), go(-0.735, -2.1, 0), arm(0.46, -1)});
    for (int z : zones) {
      // 共通ゾーン z の中心の y. 1 番は -2.288, 2 番から 12 番は 0.5 m ずつ奥 (-1.769 + 0.5 (z - 2))
      const double y = z == 1 ? -2.288 : -1.769 + 0.5 * (z - 2);
      add({go(-0.735, y, 0), arm(-1, PLACE), {Step::OpenOne}, wait(0.4), arm(-1, CARRY)});
    }
    add({go(-0.735, -2.1, 0)});
  }

  void on_timer()
  {
    if (!has_pose_ || steps_.empty()) {
      if (steps_.empty() && !said_done_) {
        RCLCPP_INFO(get_logger(), "全部終わった");
        said_done_ = true;
        rclcpp::shutdown();
      }
      return;
    }
    Step & s = steps_.front();
    if (!started_) {
      started_ = true;
      start_time_ = now();
      begin(s);
    }
    const double elapsed = (now() - start_time_).seconds();
    bool done = true;
    if (s.kind == Step::Goto) {
      done = drive_to(s.a, s.b, s.c, s.d) || elapsed > 15.0;
    } else if (s.kind == Step::Arm) {
      done = (std::abs(extend_now_ - extend_target_) < 0.005 && std::abs(lift_now_ - lift_target_) < 0.005) || elapsed > 3.0;
    } else if (s.kind == Step::Wait) {
      done = elapsed > s.a;
    }
    if (done) {
      steps_.erase(steps_.begin());
      started_ = false;
    }
  }

  // 段の始めに 1 回だけすること (目標を送る, service を呼ぶ)
  void begin(const Step & s)
  {
    if (s.kind == Step::Arm) {
      if (s.a >= 0) {extend_target_ = s.a;}
      if (s.b >= 0) {lift_target_ = s.b;}
      Float64 e, l;
      e.data = extend_target_;
      l.data = lift_target_;
      extend_pub_->publish(e);
      lift_pub_->publish(l);
    } else if (s.kind == Step::Grip) {
      grip_.assign(6, s.a);
      send_grip();
    } else if (s.kind == Step::OpenOne) {
      // 挟んでいる爪を 1 つ開ける (真ん中から). 番号は 0 から: 前の列の 左・中・右, 奥の列の 左・中・右.
      // /robot/hand/holding は, 床に下ろしていても挟んでいれば 1
      for (int i : {1, 0, 2, 4, 3, 5}) {
        if (i < static_cast<int>(holding_.size()) && holding_[i] && grip_[i] > 0.5) {
          grip_[i] = 0.0;
          break;
        }
      }
      send_grip();
    } else if (s.kind == Step::Signal) {
      signal_client_->async_send_request(
        std::make_shared<Trigger::Request>(),
        [this](rclcpp::Client<Trigger>::SharedFuture f) {RCLCPP_INFO(get_logger(), "%s", f.get()->message.c_str());});
    }
  }

  void send_grip()
  {
    std_msgs::msg::Float64MultiArray m;
    m.data = grip_;
    grip_pub_->publish(m);
  }

  // (x, y, 向き) へ近づく速度を出す. 着いたら true. 速度はずれに比例させ, vmax [m/s] と 2 rad/s で頭打ちにする
  bool drive_to(double x, double y, double yaw, double vmax)
  {
    const double ex = x - x_, ey = y - y_;
    const double eyaw = std::atan2(std::sin(yaw - th_), std::cos(yaw - th_));
    geometry_msgs::msg::Twist cmd;
    // 向きは 0.005 rad (0.3°) まで合わせる. ハンドは台車の中心から 0.43 m 前にあるので, 0.02 rad ずれると横に 8.5 mm ずれてつかめない
    if (std::hypot(ex, ey) < 0.006 && std::abs(eyaw) < 0.005) {
      cmd_pub_->publish(cmd);   // 0 を送って止める
      return true;
    }
    // ずれはフィールドの向きなので, 機体の向き (前 x, 左 y) に直す
    const double c = std::cos(th_), s = std::sin(th_);
    double vx = 2.5 * (c * ex + s * ey), vy = 2.5 * (-s * ex + c * ey);
    const double v = std::hypot(vx, vy);
    if (v > vmax) {
      vx *= vmax / v;
      vy *= vmax / v;
    }
    cmd.linear.x = vx;
    cmd.linear.y = vy;
    cmd.angular.z = std::clamp(3.0 * eyaw, -2.0, 2.0);
    cmd_pub_->publish(cmd);
    return false;
  }

  rclcpp::Publisher<geometry_msgs::msg::Twist>::SharedPtr cmd_pub_;
  rclcpp::Publisher<Float64>::SharedPtr extend_pub_, lift_pub_;
  rclcpp::Publisher<std_msgs::msg::Float64MultiArray>::SharedPtr grip_pub_;
  rclcpp::Subscription<geometry_msgs::msg::Pose>::SharedPtr pose_sub_;
  rclcpp::Subscription<Float64>::SharedPtr extend_sub_, lift_sub_;
  rclcpp::Subscription<std_msgs::msg::Int32MultiArray>::SharedPtr holding_sub_;
  rclcpp::Client<Trigger>::SharedPtr signal_client_;
  rclcpp::TimerBase::SharedPtr timer_;
  std::vector<Step> steps_;
  std::vector<double> grip_ = std::vector<double>(6, 0.0);
  std::vector<int> holding_;
  double x_ = 0, y_ = 0, th_ = 0;   // /robot/pose の位置 [m] と向き [rad]
  bool has_pose_ = false, started_ = false, said_done_ = false;
  rclcpp::Time start_time_;
  double extend_now_ = 0, lift_now_ = 0, extend_target_ = 0, lift_target_ = 0;
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<AutoNode>());
  rclcpp::shutdown();
  return 0;
}
