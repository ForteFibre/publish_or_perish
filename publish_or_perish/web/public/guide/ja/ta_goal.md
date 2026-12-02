# 自分のノードで旗まで走る

## やること

盤の右奥に旗がある。自分のノード `goal_node` で戦車を旗まで走らせる。旗から 0.3 m 以内に入れば済む。この盤に敵はいない。

旗の位置は `/tank/goal` (`geometry_msgs/msg/Point`) に出ている。中身は `x` `y` `z` [m] で、`z` は 0。

## 説明

### 見ながら動かす

前の課題では、時間や位置で決めた動きを送った。この課題では、今の位置と向きを見て、毎回「旗の方を向くにはどれだけ回るか」を計算し直す。少しずれても、次の計算で直るので、最後に旗に着ける。

次の例は、車体の向きを 0 rad (右) に合わせる (課題とは別の例)。向きのずれに比例した速さで回ると、ずれが小さくなるほどゆっくり回り、行き過ぎにくい。

```cpp
void on_timer()
{
  if (!got_pose_) {
    return;
  }
  const double yaw = 2.0 * std::atan2(pose_.orientation.z, pose_.orientation.w);
  const double want = 0.0;
  const double err = std::atan2(std::sin(want - yaw), std::cos(want - yaw));   // ずれを -π〜π に直す
  geometry_msgs::msg::Twist cmd;
  cmd.angular.z = 3.0 * err;
  cmd_pub_->publish(cmd);
}
```

`3.0` は、ずれ 1 rad あたり何 rad/s で回るか。大きくすると速く向くが、大きすぎると行き過ぎて左右に揺れる。戦車ゲームは ±3.0 rad/s より速くは回らない。

### 旗の方へ進む

旗の方を向くには、`want` を、自分から旗への向き `std::atan2(旗の y - 自分の y, 旗の x - 自分の x)` にすればよい。向きのずれが大きいうちは回るだけにして、ずれが小さくなってから前へ進む。

## 手順

1. `~/src26_ws/src/tutorial_nodes/src/goal_node.cpp` を作る。`drive_node` をコピーして、クラス名を `GoalNode`、ノードの名前を `goal_node` にする。
2. Subscriber を 2 つ作る: `/tank/pose` と `/tank/goal`。受け取ったらメンバ変数にしまう。
3. タイマーの関数で、旗への向きと距離を計算し、回る速さと進む速さを送る。旗に着いたら止まる (速さ 0 を送る)。
4. CMakeLists.txt に 1 行足して、ビルドして起動する。

```cmake
ament_auto_add_executable(goal_node src/goal_node.cpp)
```

```bash
cd ~/src26_ws
colcon build --symlink-install --merge-install --packages-select tutorial_nodes
ros2 run tutorial_nodes goal_node
```

## 使うもの

| 書き方 | 意味 |
|---|---|
| `#include <geometry_msgs/msg/point.hpp>` | Point を使うための include |
| `geometry_msgs::msg::Point` | 位置 `x` `y` `z` [m] |
| `std::hypot(dx, dy)` | 2 点の距離 (`#include <cmath>`) |

## ヒント

<details><summary>ヒント 1: 進むかどうか</summary>

向きのずれ `err` の大きさが 0.4 rad (約 23°) より小さいときだけ前へ進む。大きいときは `linear.x` を 0 にして回るだけにする。

</details>

<details><summary>ヒント 2: 近づいたらゆっくり</summary>

旗までの距離 `d` が小さくなったら、進む速さも小さくする。たとえば `std::min(0.8, 1.5 * d)` にすると、遠いうちは 0.8 m/s、0.5 m より近くなると遅くなる。`std::min` は `#include <algorithm>`。

</details>

ヒントを読んでも動かないときは、書いたコードを持って講師に聞く。

## うまくいかないとき

- **その場で回り続ける:** 向きのずれを -π〜π に直していない。上の例の `err` の行と同じ式を使う。
- **旗と逆の方へ進む:** `atan2` の dy と dx の順番か、旗と自分の引き算の向きを確かめる (旗 - 自分)。
- **旗の周りを回る:** 近くで速く進みすぎている。ヒント 2 のように、近づいたら遅くする。
- **`/tank/goal` が届かない:** 旗のある盤だけで出ている。`ros2 topic echo /tank/goal` で確かめる。
