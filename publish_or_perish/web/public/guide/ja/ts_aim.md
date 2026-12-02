# 自分のノードで, 一番近い敵に砲塔を向ける

## やること

自分のノード `aim_node` を書く。`aim_node` は、自分の位置 (`/tank/pose`) と敵の位置 (`/tank/enemies`) を受け取り、一番近い敵の向きを `/tank/turret` に送り続ける。

盤には、ゆっくり歩く的が 2 つある。砲塔が一番近い的を向いている時間が、合わせて 2 秒になれば済む。この盤では撃てない (向けるだけ)。

## 半自動とは

ここからは、走るのはキー (W A S D)、砲塔と撃つのは自分のノードに任せる。人は戦車を走らせ、狙うのはノードが行う。

```
自分のノード aim_node                        戦車ゲーム
  /tank/pose    を受ける  ◀──────────────── 自分の位置
  /tank/enemies を受ける  ◀──────────────── 敵の位置
  向きを計算して
  /tank/turret  に送る    ────────────────▶ 砲塔が回る
```

この課題では、走らなくても済む。

## 説明

### ノードの形

ROS 2 のノードは、C++ の「クラス」という形で書く。クラスは、変数と関数をひとまとめにしたもの。C の構造体に、関数も入れられるようにしたものと考えてよい。次は、1 秒に 1 回「hello」と出すだけのノード (課題とは別の例)。

```cpp
#include <chrono>

#include <rclcpp/rclcpp.hpp>

using namespace std::chrono_literals;

class HelloNode : public rclcpp::Node
{
public:
  HelloNode()
  : Node("hello_node")
  {
    timer_ = create_wall_timer(1s, [this] {on_timer();});
  }

private:
  void on_timer()
  {
    RCLCPP_INFO(get_logger(), "hello");
  }

  rclcpp::TimerBase::SharedPtr timer_;
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<HelloNode>());
  rclcpp::shutdown();
  return 0;
}
```

| 部分 | 意味 |
|---|---|
| `class HelloNode : public rclcpp::Node` | `HelloNode` というクラスを作る。`rclcpp::Node` の機能 (topic を送る・受けるなど) をそのまま使える |
| `HelloNode() : Node("hello_node") {...}` | コンストラクタ。ノードを作るときに 1 回だけ呼ばれる関数。`"hello_node"` がノードの名前。Publisher・Subscriber・タイマーはここで作る |
| `void on_timer()` | クラスの中の関数 (メンバ関数)。ここではタイマーが 1 秒ごとに呼ぶ |
| `timer_` | クラスの中の変数 (メンバ変数)。クラスの中のどの関数からも読み書きできる。名前の最後に `_` を付けて、メンバ変数だと分かるようにする |
| `public:` `private:` | `public:` の下はクラスの外から使える。`private:` の下はクラスの中だけで使う |
| `[this] {on_timer();}` | その場で作る小さな関数 (ラムダ式)。タイマーが呼ぶと `on_timer()` を呼ぶ |
| `main` | プログラムの入口。ノードを作って `rclcpp::spin` に渡すと、Ctrl+C を押すまでタイマーや受け取りの関数を呼び続ける |

### 受け取ったメッセージをしまっておく

受け取る関数 (Subscriber に渡す関数) の中では、届いたメッセージをメンバ変数にしまうだけにする。計算はタイマーの関数でまとめて行う。次の例は、`/tank/pose` を受けて `pose_` にしまう。

```cpp
pose_sub_ = create_subscription<geometry_msgs::msg::Pose>(
  "/tank/pose", 10, [this](const geometry_msgs::msg::Pose & m) {pose_ = m; got_pose_ = true;});
```

`got_pose_` は、1 回でも届いたかを覚えておく `bool` のメンバ変数。届く前のメンバ変数は 0 のままなので、届いてから使う。

### PoseArray を順に見る

`geometry_msgs/msg/PoseArray` は、`Pose` を並べたもの。並びは `poses` で、C の配列と同じように `[番号]` で 1 つずつ取り出せる。数は `poses.size()`。次の例は、飛んでいる弾 (`/tank/bullets`) の中で、一番右 (x が一番大きい) の弾の x を出す (課題とは別の例)。

```cpp
double right = -1.0;
for (size_t i = 0; i < bullets_.poses.size(); i++) {
  if (bullets_.poses[i].position.x > right) {
    right = bullets_.poses[i].position.x;
  }
}
RCLCPP_INFO(get_logger(), "%zu 発, 一番右 x = %.2f", bullets_.poses.size(), right);
```

### 向きと距離の計算

`#include <cmath>` で、次の 2 つが使える。

| 書き方 | 意味 |
|---|---|
| `std::atan2(dy, dx)` | (dx, dy) の向き [rad]。右が 0、左回りが正で、-π〜π を返す |
| `std::hypot(dx, dy)` | (dx, dy) の長さ。2 点の距離になる |

自分 (px, py) から敵 (ex, ey) を見たときは、dx = ex - px、dy = ey - py。

## 手順

1. `~/src26_ws/src/tutorial_nodes/src/aim_node.cpp` を作る。上の「ノードの形」を写し、クラス名を `AimNode`、ノードの名前を `aim_node` にする。タイマーは 50 ms (`50ms`) にする。
2. Subscriber を 2 つ作る: `/tank/pose` (`geometry_msgs::msg::Pose`) と `/tank/enemies` (`geometry_msgs::msg::PoseArray`)。受け取ったらメンバ変数にしまう。
3. Publisher を作る: `/tank/turret` に `std_msgs::msg::Float64` を送る。
4. タイマーの関数で、一番近い敵を探し、その向きを `data` に入れて送る。位置がまだ届いていないときと、敵がいないときは何もしない。
5. package.xml に、次の 2 行が無ければ足す。

```xml
  <depend>geometry_msgs</depend>
  <depend>std_msgs</depend>
```

6. CMakeLists.txt に 1 行足す。

```cmake
ament_auto_add_executable(aim_node src/aim_node.cpp)
```

7. ビルドして起動する。

```bash
cd ~/src26_ws
colcon build --symlink-install --merge-install --packages-select tutorial_nodes
ros2 run tutorial_nodes aim_node
```

8. 砲塔が近い方の的を追いかけて回れば、2 秒で済む。

## 使うもの

| 書き方 | 意味 |
|---|---|
| `#include <geometry_msgs/msg/pose.hpp>` `#include <geometry_msgs/msg/pose_array.hpp>` `#include <std_msgs/msg/float64.hpp>` | 3 つの型を使うための include |
| `create_subscription<型>("topic 名", 10, 関数)` | その topic を受け取る Subscriber を作る。届くたびに 3 つ目の関数が呼ばれる |
| `create_publisher<型>("topic 名", 10)` | その topic に送る Publisher を作る |
| `rclcpp::Subscription<型>::SharedPtr` `rclcpp::Publisher<型>::SharedPtr` | Subscriber と Publisher をしまっておくメンバ変数の型 |
| `pub_->publish(メッセージ)` | 送る |
| `std_msgs::msg::Float64` | 小数 1 つ。中身は `data` |

## ヒント

<details><summary>ヒント 1: メンバ変数</summary>

受け取ったものをしまう変数が 3 つ (`Pose`、`PoseArray`、届いたかの `bool`)、Subscriber が 2 つ、Publisher が 1 つ、タイマーが 1 つ。

```cpp
geometry_msgs::msg::Pose pose_;
geometry_msgs::msg::PoseArray enemies_;
bool got_pose_ = false;
```

</details>

<details><summary>ヒント 2: 一番近い敵を探す</summary>

「一番右の弾」の例と同じ形で、x の代わりに距離を比べる。一番小さい距離と、そのときの向きを覚えておく。

```cpp
double best = 1e9;   // 一番小さい距離. 最初は大きな数にしておく
double angle = 0.0;  // そのときの向き
```

ループの中で、自分から `enemies_.poses[i].position` への dx, dy を出し、`std::hypot(dx, dy)` が `best` より小さければ、`best` と `angle` を書き換える。

</details>

<details><summary>ヒント 3: 向きを送る</summary>

```cpp
std_msgs::msg::Float64 out;
out.data = angle;
turret_pub_->publish(out);
```

</details>

ヒントを読んでも動かないときは、書いたコードを持って講師に聞く。

## うまくいかないとき

- **砲塔が回らない:** 別のターミナルで `ros2 topic echo /tank/turret` を見る。何も出なければ、自分のノードが送っていない (タイマーの関数の最初で戻っていないか確かめる)。数が出ているのに回らないなら、`ros2 topic echo /tank/enemies` で敵の位置が届いているかを見る。
- **砲塔が変な向きを向く:** `std::atan2(dy, dx)` の dy と dx を逆にしていないか確かめる。
- **済まない:** 右の札に、向いていた時間が出る。マウスや `ros2 topic pub` で砲塔を動かした盤は数えない。R で最初に戻す。
- **ビルドエラー `'atan2' is not a member of 'std'`:** `#include <cmath>` を足す。
