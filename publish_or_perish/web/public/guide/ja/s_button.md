# ボタン 1 で、自分のノードがハンドを構える

## やること

自分のノード `semi_node` を書く。画面で数字キーの **1** を押したら、`semi_node` がリフトを 0.05 m、アームを 0.15 m にする。ボトルを挟む前の構え (手動の「桜ボトルをつかむ」の手順 4 と同じ)。

## 半自動とは

ここからは、台車は今までどおりキーで走らせ、機構 (アーム・リフト・爪) は自分のノードに任せる。人は「今構えて」「今つかんで」の合図だけを出す。本物のロボコンの半自動の機体も、同じ分け方をよく使う。

```
人 (キー)                          自分のノード semi_node
  1 を押す ── /operator/button ──▶ 受け取って
                                   /robot/arm/lift に 0.05 を送る   ──▶ シミュレーター (リフトが動く)
                                   /robot/arm/extend に 0.15 を送る ──▶ シミュレーター (アームが伸びる)
```

画面の数字キー 1〜5 を押すと、シミュレーターが `/operator/button` にその数を送る。

## シミュレーターの topic と service

半自動と自動で使うものを全部並べる。この課題で使うのは太字の 3 つ。

| 名前 | 型 | 向き | 中身 |
|---|---|---|---|
| **`/operator/button`** | `std_msgs/msg/Int32` | 受ける | 画面で押した数字キー (1〜5) |
| **`/robot/arm/lift`** | `std_msgs/msg/Float64` | 送る | リフトの高さの目標 [m] (0〜0.35)。0.3 m/s で動く |
| **`/robot/arm/extend`** | `std_msgs/msg/Float64` | 送る | アームの伸びの目標 [m] (0〜0.46)。0.4 m/s で動く |
| `/robot/arm/lift_now` `/robot/arm/extend_now` | `std_msgs/msg/Float64` | 受ける | 今の高さ・伸び [m] |
| `/robot/hand/grip` | `std_msgs/msg/Float64MultiArray` | 送る | 6 か所の爪の目標 (0 開く〜1 閉じる)。キーの G H P と同じ |
| `/robot/hand/holding` `/robot/hand/in_range` | `std_msgs/msg/Int32MultiArray` | 受ける | 6 か所それぞれ、閉じた爪がボトルを挟んでいれば 1 / 挟める位置にボトルがあれば 1 |
| `/robot/signal` | `std_srvs/srv/Trigger` (service) | 呼ぶ | 合図 (満開宣言)。キーの Z と同じ |
| `/robot/cmd_vel` | `geometry_msgs/msg/Twist` | 送る | 台車の速度 (自動で使う)。回る速さが 0 の間は、そのときの向きを保つ |
| `/robot/pose` | `geometry_msgs/msg/Pose` | 受ける | 台車の位置と向き (自動で使う) |
| `/robot/dice_top` `/robot/carrying` | `std_msgs/msg/Int32` | 受ける | サイコロの上の目・持っている本数 |

`ros2 topic list` と `ros2 topic echo /operator/button` で、キーを押すと数が出ることを先に確かめておく。

## 説明

### Float64

`std_msgs/msg/Float64` は小数 1 つを入れるメッセージ。中身は `data` だけ。農場で使った `Int32` と同じ形で、型だけが `double` になる。

| コマンドでの型名 | C++ の型名 | include するファイル |
|---|---|---|
| `std_msgs/msg/Int32` | `std_msgs::msg::Int32` | `std_msgs/msg/int32.hpp` |
| `std_msgs/msg/Float64` | `std_msgs::msg::Float64` | `std_msgs/msg/float64.hpp` |

### 受け取ったら送る

ステージ 4 の「受けて送る」と同じ形。Subscriber の関数の中で、受け取った値を見て Publisher で送る。次の例は、`/number` で 3 を受け取ったら `/half` に 1.5 を送る (課題とは別の例)。

```cpp
sub_ = create_subscription<std_msgs::msg::Int32>(
  "/number", 10, [this](const std_msgs::msg::Int32 & m) {on_number(m);});
pub_ = create_publisher<std_msgs::msg::Float64>("/half", 10);
```

```cpp
void on_number(const std_msgs::msg::Int32 & m)
{
  if (m.data == 3) {
    std_msgs::msg::Float64 out;
    out.data = 1.5;
    pub_->publish(out);
  }
}
```

## 手順

1. `~/src26_ws/src/tutorial_nodes/src/semi_node.cpp` を作る。ステージ 4 の `board_node` などをコピーして始めるとよい。クラス名とノード名を `SemiNode` / `semi_node` にする。
2. Subscriber を作る: `/operator/button` を `std_msgs::msg::Int32` で受け取る。
3. Publisher を作る: `/robot/arm/lift` に `std_msgs::msg::Float64` を送る。
4. もう 1 つ Publisher を作る: `/robot/arm/extend` に `std_msgs::msg::Float64` を送る。
5. 受け取った関数の中で、`data` が 1 なら、lift に 0.05、extend に 0.15 を送る。
6. CMakeLists.txt に 1 行足す (package.xml の `std_msgs` は農場で足してある)。

```cmake
ament_auto_add_executable(semi_node src/semi_node.cpp)
```

7. ビルドして起動する。

```bash
cd ~/src26_ws
colcon build --symlink-install --merge-install --packages-select tutorial_nodes
ros2 run tutorial_nodes semi_node
```

8. 画面をクリックしてから 1 を押す。左上の「リフト」が 0.05 m、「アーム」が 0.15 m になれば済み。

## ヒント

<details><summary>ヒント 1: include</summary>

```cpp
#include <rclcpp/rclcpp.hpp>
#include <std_msgs/msg/float64.hpp>
#include <std_msgs/msg/int32.hpp>
```

</details>

<details><summary>ヒント 2: メンバ変数</summary>

```cpp
rclcpp::Subscription<std_msgs::msg::Int32>::SharedPtr button_sub_;
rclcpp::Publisher<std_msgs::msg::Float64>::SharedPtr lift_pub_;
rclcpp::Publisher<std_msgs::msg::Float64>::SharedPtr extend_pub_;
```

</details>

ヒントを読んでも動かないときは、書いたコードを持って講師に聞く。

## うまくいかないとき

- **1 を押してもリフトが動かない:** 別のターミナルで `ros2 topic echo /operator/button` を見る。何も出なければ、画面がキーを受け取っていない (画面をクリックする)。数が出るなら、`ros2 topic echo /robot/arm/lift` で自分のノードが送っているかを見る。
- **リフトは動いたのに済まない:** U J キーで動かすと数えない (右のパネルに「キーか CLI で動かした」と出る)。R で戻してから、1 で動かす。
- **`ros2 topic pub /robot/arm/lift ...` で試した:** CLI も数えない。試すのはよいが、課題は自分のノードで済ませる。
