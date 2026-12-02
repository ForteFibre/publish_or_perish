// 大会モード 練習「半自動」の解答例: 走るのは人 (キー), 機構は自分のノード.
//   画面の数字キー → /operator/button (Int32) を受けて, 決まった動きを順にする.
//     1: 構える   (爪を全部開く → アームを 0.15 m にする → リフトを 0.05 m に下ろす. このあとキーでボトルの組へ寄る.
//                 アームを先に縮める. 置いたあとは 0.46 m に伸びているので, 先に下ろすとハンドがボトルの上に乗る)
//     2: つかむ   (爪を全部閉じる → 0.5 秒待つ → リフトを 0.30 m に上げる → アームを 0 に縮める.
//                 縮めて運ぶ. 途中まで伸びたまま梯子の前を縦に走ると, ハンドが雑草ボトルの上を通って当たる)
//     3: 置く     (アームを伸ばしきる (0.46 m) → リフトを 0 に下ろす → 挟んでいる爪を 1 つ開ける → リフトを 0.30 m に上げる)
//     4: サイコロ (リフト 0.10 m → アームを 0.12 m 伸ばして押す → 縮める)
//     5: 合図     (/robot/signal)
//   publish  : /robot/arm/extend, /robot/arm/lift (Float64), /robot/hand/grip (Float64MultiArray)
//   subscribe: /operator/button (Int32), /robot/arm/extend_now, /robot/arm/lift_now (Float64), /robot/hand/holding (Int32MultiArray)
//   service  : /robot/signal (std_srvs/Trigger)
#include <chrono>
#include <cmath>
#include <vector>

#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/float64.hpp"
#include "std_msgs/msg/float64_multi_array.hpp"
#include "std_msgs/msg/int32.hpp"
#include "std_msgs/msg/int32_multi_array.hpp"
#include "std_srvs/srv/trigger.hpp"

using namespace std::chrono_literals;
using Float64 = std_msgs::msg::Float64;
using Trigger = std_srvs::srv::Trigger;

class SemiNode : public rclcpp::Node
{
public:
  SemiNode()
  : Node("semi_node")
  {
    extend_pub_ = create_publisher<Float64>("/robot/arm/extend", 10);
    lift_pub_ = create_publisher<Float64>("/robot/arm/lift", 10);
    grip_pub_ = create_publisher<std_msgs::msg::Float64MultiArray>("/robot/hand/grip", 10);
    extend_sub_ = create_subscription<Float64>(
      "/robot/arm/extend_now", 10, [this](const Float64 & m) {extend_now_ = m.data;});
    lift_sub_ = create_subscription<Float64>(
      "/robot/arm/lift_now", 10, [this](const Float64 & m) {lift_now_ = m.data;});
    holding_sub_ = create_subscription<std_msgs::msg::Int32MultiArray>(
      "/robot/hand/holding", 10, [this](const std_msgs::msg::Int32MultiArray & m) {
        holding_.assign(m.data.begin(), m.data.end());
      });
    button_sub_ = create_subscription<std_msgs::msg::Int32>(
      "/operator/button", 10, [this](const std_msgs::msg::Int32 & m) {on_button(m.data);});
    signal_client_ = create_client<Trigger>("/robot/signal");
    timer_ = create_wall_timer(50ms, [this] {on_timer();});
  }

private:
  // 動きの 1 段. Arm: アームとリフトの目標を出して着くまで待つ / Grip: 爪を全部同じにする / OpenOne: 挟んでいる爪を 1 つ開ける
  // Wait: 待つ / Signal: 合図の service を呼ぶ
  struct Step
  {
    enum Kind { Arm, Grip, OpenOne, Wait, Signal } kind;
    double a = -1, b = -1;   // Arm: 伸び, 高さ [m] (負なら変えない) / Grip: 0 開く〜1 閉じる / Wait: 秒
  };

  void on_button(int n)
  {
    if (!steps_.empty()) {
      RCLCPP_WARN(get_logger(), "前の動きの途中なので, ボタン %d は受け付けない", n);
      return;
    }
    if (n == 1) {
      steps_ = {{Step::Grip, 0.0}, {Step::Arm, 0.15, -1}, {Step::Arm, -1, 0.05}};
    } else if (n == 2) {
      steps_ = {{Step::Grip, 1.0}, {Step::Wait, 0.5}, {Step::Arm, -1, 0.30}, {Step::Arm, 0.0, -1}};
    } else if (n == 3) {
      steps_ = {{Step::Arm, 0.46, -1}, {Step::Arm, -1, 0.0}, {Step::OpenOne}, {Step::Wait, 0.4}, {Step::Arm, -1, 0.30}};
    } else if (n == 4) {
      steps_ = {{Step::Arm, -1, 0.10}, {Step::Arm, 0.12, -1}, {Step::Arm, 0.0, -1}};
    } else if (n == 5) {
      steps_ = {{Step::Signal}};
    }
    started_ = false;
    RCLCPP_INFO(get_logger(), "ボタン %d: %zu 段の動きを始める", n, steps_.size());
  }

  void on_timer()
  {
    if (steps_.empty()) {return;}
    Step & s = steps_.front();
    if (!started_) {
      started_ = true;
      start_time_ = now();
      begin(s);
    }
    const double elapsed = (now() - start_time_).seconds();
    bool done = true;
    if (s.kind == Step::Arm) {
      // 目標との差が 5 mm 以内になったら次へ. 3 秒たっても着かなければあきらめて次へ
      done = (std::abs(extend_now_ - extend_target_) < 0.005 && std::abs(lift_now_ - lift_target_) < 0.005) || elapsed > 3.0;
    } else if (s.kind == Step::Wait) {
      done = elapsed > s.a;
    }
    if (done) {
      steps_.erase(steps_.begin());
      started_ = false;
    }
  }

  // 段の始めに 1 回だけすること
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
      // 真ん中から順に, 挟んでいる爪を 1 つ開ける. 番号は 0 から: 前の列の 左・中・右, 奥の列の 左・中・右.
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

  rclcpp::Publisher<Float64>::SharedPtr extend_pub_, lift_pub_;
  rclcpp::Publisher<std_msgs::msg::Float64MultiArray>::SharedPtr grip_pub_;
  rclcpp::Subscription<Float64>::SharedPtr extend_sub_, lift_sub_;
  rclcpp::Subscription<std_msgs::msg::Int32MultiArray>::SharedPtr holding_sub_;
  rclcpp::Subscription<std_msgs::msg::Int32>::SharedPtr button_sub_;
  rclcpp::Client<Trigger>::SharedPtr signal_client_;
  rclcpp::TimerBase::SharedPtr timer_;
  std::vector<Step> steps_;
  std::vector<double> grip_ = std::vector<double>(6, 0.0);
  std::vector<int> holding_;
  bool started_ = false;
  rclcpp::Time start_time_;
  double extend_now_ = 0, lift_now_ = 0, extend_target_ = 0, lift_target_ = 0;
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<SemiNode>());
  rclcpp::shutdown();
  return 0;
}
