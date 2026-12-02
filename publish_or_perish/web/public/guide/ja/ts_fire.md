# 自分のノードで, 向けて撃つ (的 2 つ)

## やること

前の課題の `aim_node` に、撃つ部分を足す。砲塔が一番近い敵を向いたら、service `/tank/fire` を呼んで撃つ。盤の的 2 つを、`aim_node` が撃った弾で倒せば済む。

走るのはキーでよい。この盤の的は、自分の初めの位置からまっすぐ撃てば当たる。

## 説明

### ノードから service を呼ぶ

CLI の課題では `ros2 service call` で撃った。ノードの中からは、Client を作って呼ぶ。次の例は、ノードを起動して 3 秒たったら、1 回だけ `/tank/mine` (地雷を置く) を呼ぶ (課題とは別の例)。

```cpp
#include <std_srvs/srv/trigger.hpp>
using Trigger = std_srvs::srv::Trigger;
```

```cpp
// コンストラクタの中
mine_ = create_client<Trigger>("/tank/mine");
timer_ = create_wall_timer(3s, [this] {on_timer();});
```

```cpp
void on_timer()
{
  if (done_) {
    return;
  }
  done_ = true;
  mine_->async_send_request(
    std::make_shared<Trigger::Request>(),
    [this](rclcpp::Client<Trigger>::SharedFuture future) {
      RCLCPP_INFO(get_logger(), "%s", future.get()->message.c_str());
    });
}
```

| 書き方 | 意味 |
|---|---|
| `create_client<Trigger>("/tank/mine")` | service `/tank/mine` を呼ぶ Client を作る |
| `rclcpp::Client<Trigger>::SharedPtr` | Client をしまっておくメンバ変数の型 |
| `async_send_request(要求, 関数)` | 要求を送り、返事が来たら 2 つ目の関数を呼ぶ。返事を待たずにすぐ戻る |
| `std::make_shared<Trigger::Request>()` | 空の要求 |
| `future.get()->success` `future.get()->message` | 返事。できたか (bool) と、結果の文 |

返事は英語で返る。撃てたときは、ターミナルに次のように出る (ノードの名前と数は例)。

```output
[INFO] [1730000000.123456789] [aim_node]: {{msg:tank.fired|left=4}}
```

### 撃つのは, 向いてから

砲塔は 4 rad/s で回るので、向きを送ってから向き終わるまで時間がかかる。今の向きは `/tank/turret_now` (`std_msgs/msg/Float64`) に出ている。送った向きと今の向きの差が小さくなってから撃つ。

角度の差は、そのまま引き算すると困ることがある。たとえば 3.1 rad と -3.1 rad はほとんど同じ向き (左) だが、引き算すると 6.2 になる。差を -π〜π に直すには、次のように書く。

```cpp
double diff = std::atan2(std::sin(a - b), std::cos(a - b));
```

### 撃ちすぎない

- 出ている弾が 5 発あると、もう撃てない (`success` が `false` で返る)。
- 返事を待っている間に次を呼ぶと、呼んだ数だけ弾が出る。返事が来るまでは次を呼ばない。
- 撃ってから 0.5 秒くらいは次を撃たないようにすると、弾が無駄にならない。

## 手順

1. `aim_node.cpp` に、Subscriber をもう 1 つ (`/tank/turret_now`) と、Client (`/tank/fire`) を足す。
2. タイマーの関数で、向きを送ったあと、次の 3 つがそろったら撃つ。
   - 送った向きと今の向きの差が 0.05 rad 未満
   - 返事を待っていない
   - 前に撃ってから 0.5 秒以上たった
3. package.xml に `std_srvs` が無ければ足す。

```xml
  <depend>std_srvs</depend>
```

4. ビルドして起動する。

```bash
cd ~/src26_ws
colcon build --symlink-install --merge-install --packages-select tutorial_nodes
ros2 run tutorial_nodes aim_node
```

## 使うもの

| 書き方 | 意味 |
|---|---|
| `now()` | 今の時刻 (`rclcpp::Time`)。`(now() - last_).seconds()` で、`last_` からたった秒数 |
| `rclcpp::Time last_;` | 時刻をしまっておくメンバ変数 |
| `std::abs(x)` | x の絶対値 (`#include <cmath>`) |

## ヒント

<details><summary>ヒント 1: 足すメンバ変数</summary>

```cpp
rclcpp::Subscription<std_msgs::msg::Float64>::SharedPtr turret_now_sub_;
rclcpp::Client<Trigger>::SharedPtr fire_;
double turret_now_ = 0.0;
bool busy_ = false;     // 返事を待っている
rclcpp::Time last_fire_;
```

`last_fire_` はコンストラクタで `last_fire_ = now();` にしておく。

</details>

<details><summary>ヒント 2: 撃つかどうか</summary>

```cpp
double diff = std::atan2(std::sin(angle - turret_now_), std::cos(angle - turret_now_));
if (std::abs(diff) < 0.05 && !busy_ && (now() - last_fire_).seconds() > 0.5) {
  // ここで busy_ = true; last_fire_ = now(); にしてから呼ぶ
}
```

返事を受ける関数の中で `busy_ = false;` に戻す。

</details>

ヒントを読んでも動かないときは、書いたコードを持って講師に聞く。

## うまくいかないとき

- **撃たない:** 撃つ条件のどれがそろっていないかを `RCLCPP_INFO` で出して確かめる。`/tank/turret_now` を受けていないと、`turret_now_` が 0 のままで、差が小さくならない。
- **1 回撃ったあと撃たなくなった:** 返事を受ける関数で `busy_` を `false` に戻していない。
- **返事に {{msg:tank.fire_full|max=5}} と出る:** 弾を出しすぎている。前に撃ってからの時間を見る。
- **済まない:** マウスやキーで撃った弾、`ros2 service call` で撃った弾は数えない。R で最初に戻す。
