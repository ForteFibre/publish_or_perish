# ros2 topic echo で自分の位置を見る

## やること

ここからは、キーの代わりに ROS 2 のコマンドで戦車を扱う。最初は、戦車ゲームが出している自分の位置を見る。

ターミナルを開いて、次を実行する。

```bash
ros2 topic echo /tank/pose
```

位置と向きが流れ続ければ済む。止めるときは Ctrl+C を押す。

```text
position:
  x: 1.4
  y: 3.0
  z: 0.0
orientation:
  x: 0.0
  y: 0.0
  z: 0.0
  w: 1.0
---
```

## 説明

`ros2 topic echo` は、topic に届いたメッセージを表示するコマンド。戦車ゲームは `/tank/pose` に、自分の戦車の位置を 1 秒に 30 回送っている。型は `geometry_msgs/msg/Pose`。

| 中身 | 意味 |
|---|---|
| `position` の `x` `y` | 位置 [m]。盤の左下の角が (0, 0)。x は右、y は奥が正 |
| `position` の `z` | 高さ。戦車ゲームでは使わないので、いつも 0 |
| `orientation` | 車体の向き。クォータニオンという 4 つの数 (`x` `y` `z` `w`) で表す。右を向いているときは `z: 0.0` `w: 1.0`。回ると `z` と `w` が変わる |

クォータニオンから向き [rad] を出すには、`向き = 2 × atan2(z, w)` を計算する。戦車ゲームの戦車は床の上で回るだけなので、`x` と `y` はいつも 0 になる。

echo を出したまま、キーで戦車を走らせると、`x` と `y` が変わっていく。

### topic を調べるほかのコマンド

| コマンド | 分かること |
|---|---|
| `ros2 topic list` | 今ある topic の一覧。`/tank/` で始まるものが戦車ゲームの topic |
| `ros2 topic info /tank/pose` | 型と、送り手と受け手の数 |
| `ros2 topic hz /tank/pose` | 1 秒に何回届いているか |
| `ros2 topic echo --once /tank/pose` | 1 回だけ表示して終わる |

## うまくいかないとき

- **何も出ない:** 戦車ゲームが動いていないか、戦車ゲームと `ROS_DOMAIN_ID` が違う。`ros2 topic list` に `/tank/pose` が出るか確かめる。
- **`ros2: command not found`:** ROS 2 の環境を読み込んでいない。`source /opt/ros/jazzy/setup.bash` を実行してからもう一度。
