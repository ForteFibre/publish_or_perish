# 自分のノードで走り, 20 秒よけ続ける

## やること

ここからは、走るのも自分のノードに任せる。自分のノード `drive_node` を書き、`/tank/cmd_vel` に速さを送って戦車を走らせる。右の新兵が撃ってくる弾を、20 秒よけ続ければ済む。

この盤では撃てない (よけるだけ)。キーで走ると済まない。

## 説明

### Twist で戦車を走らせる

`/tank/cmd_vel` の型は `geometry_msgs/msg/Twist`。戦車ゲームが使うのは 2 つだけ。

| 中身 | 意味 |
|---|---|
| `linear.x` | 前に進む速さ [m/s]。負なら後ろに進む。±0.9 まで |
| `angular.z` | 回る速さ [rad/s]。正が左回り。±3.0 まで |

両方を入れると、進みながら回る (円を描く)。0.5 秒送らないと、戦車は止まる。なので、タイマーで送り続ける。

次の例は、2 秒前に進み、2 秒後ろに進むのを繰り返す (課題とは別の例)。始めてからの時間は、`now()` と始めた時刻の差で分かる。

```cpp
void on_timer()
{
  const double t = (now() - start_).seconds();
  geometry_msgs::msg::Twist cmd;
  if (static_cast<int>(t / 2.0) % 2 == 0) {
    cmd.linear.x = 0.6;
  } else {
    cmd.linear.x = -0.6;
  }
  cmd_pub_->publish(cmd);
}
```

`start_` は `rclcpp::Time` のメンバ変数で、コンストラクタで `start_ = now();` にしておく。

### 敵はどこを狙うか

新兵は、撃ったときに自分の戦車がいる所を狙う。弾は 1.0 m/s で、新兵から始めの位置まで約 5.6 m あるので、届くまで約 5.6 秒かかる。その間に、弾の通り道から 0.3 m 以上横に出ていれば当たらない。

上の例のように新兵に向かって前後に動くと、弾の通り道から出られない。弾の進む向きと直角 (この盤では奥と手前) に動く。

### 車体の向きを知る

`/tank/pose` の `orientation` はクォータニオン。戦車は床の上で回るだけなので、向き [rad] は次で出る。

```cpp
const double yaw = 2.0 * std::atan2(pose_.orientation.z, pose_.orientation.w);
```

## 手順

1. `~/src26_ws/src/tutorial_nodes/src/drive_node.cpp` を作る。`aim_node` をコピーして、クラス名を `DriveNode`、ノードの名前を `drive_node` にする。撃つ部分と砲塔の部分は消す。
2. Publisher を作る: `/tank/cmd_vel` に `geometry_msgs::msg::Twist` を送る。
3. タイマーの関数で、奥と手前に動き続ける速さを送る。
4. CMakeLists.txt に 1 行足して、ビルドして起動する。

```cmake
ament_auto_add_executable(drive_node src/drive_node.cpp)
```

```bash
cd ~/src26_ws
colcon build --symlink-install --merge-install --packages-select tutorial_nodes
ros2 run tutorial_nodes drive_node
```

5. 右の札に、生き残った時間が出る。20 秒で済む。やられたら同じ盤を最初からやり直すので、`drive_node` も Ctrl+C で止めて起動し直す (時間で動きを決めているときは、起動し直さないと続きから動く)。

## 使うもの

| 書き方 | 意味 |
|---|---|
| `#include <geometry_msgs/msg/twist.hpp>` | Twist を使うための include |
| `geometry_msgs::msg::Twist cmd;` | 中身は全部 0 で作られる。使う所だけ入れる |
| `now()` `rclcpp::Time` | 今の時刻と、時刻をしまう型 |

## ヒント

<details><summary>ヒント 1: 動き方の考え方</summary>

始めは右 (新兵の方) を向いている。まず 90° 左に回って奥を向き、そこから前と後ろに動けば、新兵から見て横に動ける。

- 3.0 rad/s で 90° (1.5708 rad) 回るには、約 0.52 秒かかる。
- 盤の奥行きは、外周の石垣を除くと y = 0.4〜5.2 m。始めの位置は y = 3.0 m。壁に当たると止まるので、壁の手前で向きを変える。

</details>

<details><summary>ヒント 2: 位置を見て折り返す</summary>

時間で動きを決めると、壁に当たって止まることがある。`/tank/pose` を受け、y が 4.2 m を超えたら後ろへ、1.4 m を下回ったら前へ、と位置で折り返す。速さは 0.9 m/s (一番速い) にする。

この作り方で 3 回試すと、20 秒生き残るまでにやられた回数は 0 回・1 回・3 回だった。折り返した所に弾が届くと当たる。やられても同じ盤が始まるだけなので、そのまま続ければ、いつかは済む。もっと当たりにくくするなら、ヒント 3 の作り方にする。

</details>

<details><summary>ヒント 3: 弾を見てよける</summary>

`/tank/bullets` (`geometry_msgs/msg/PoseArray`) に、飛んでいる弾の位置と進む向きが出ている。向きは `orientation` から、車体と同じ式で出る。自分に向かってくる弾があるときだけ、その弾の向きと直角に動く、という作り方もできる。

</details>

ヒントを読んでも動かないときは、書いたコードを持って講師に聞く。

## うまくいかないとき

- **動かない:** `ros2 topic echo /tank/cmd_vel` で、自分のノードが送っているかを見る。届いているのに動かないなら、盤の題が出ている間 (始めの 2 秒) かもしれない。
- **すぐ止まる:** 1 回だけ送って終わっている。タイマーで送り続ける。
- **済まない:** キーで走った盤は数えない。右の札に理由が出る。R で最初に戻す。
