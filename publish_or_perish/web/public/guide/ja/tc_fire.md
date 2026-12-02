# 向きを計算し, ros2 service call で撃つ

## やること

的は斜めの方向にある。的と自分の位置をコマンドで読み、的への向きを計算して砲塔を向け、`ros2 service call` で撃つ。的に当たれば済む。

砲塔を向けるのも撃つのも、コマンドで行う。

## 説明

### 位置を読む

敵 (この盤では的) の位置は `/tank/enemies` に出ている。型は `geometry_msgs/msg/PoseArray` で、`Pose` が並んだもの。敵が 1 台なら、`poses` の中に 1 つだけ入っている。

```bash
ros2 topic echo --once /tank/enemies
ros2 topic echo --once /tank/pose
```

### 向きを計算する

点 A から点 B への向きは、`atan2(B の y - A の y, B の x - A の x)` で求まる。`atan2(dy, dx)` は、右から左回りの角度を -π〜π [rad] で返す関数。

例: A = (1.0, 1.0)、B = (3.0, 3.0) なら、dx = 2.0、dy = 2.0 で、向きは atan2(2.0, 2.0) = 0.7854 rad (45°)。

計算は python3 でできる (数は上の例)。

```bash
python3 -c "import math; print(math.atan2(3.0 - 1.0, 3.0 - 1.0))"
```

### service を呼ぶ

撃つのは service `/tank/fire`。型は `std_srvs/srv/Trigger` で、空の要求を送ると、`success` (できたか) と `message` (結果の文) が返ってくる。

```bash
ros2 service call /tank/fire std_srvs/srv/Trigger
```

topic は送るだけで返事がない。service は返事が返る。撃てたかどうかを知りたいので、撃つのは service になっている。

## 手順

1. `/tank/enemies` と `/tank/pose` を 1 回ずつ表示し、的の `x` `y` と自分の `x` `y` を書き留める。
2. python3 で、自分から的への向きを計算する。
3. 前の課題と同じ `ros2 topic pub --once /tank/turret ...` で、砲塔をその向きにする。
4. `ros2 service call /tank/fire std_srvs/srv/Trigger` で撃つ。

## うまくいかないとき

- **返事が `success=False` だった:** `message` に理由が出る。「{{msg:tank.not_now}}」なら、盤の題が出ている間か、やられた後。
- **弾が的の横を通った:** 計算に使った位置を見直す。dy と dx の順番 (`atan2(dy, dx)`) を逆にしていないか確かめる。
- **済まない:** 砲塔をマウスで動かした盤や、キーで撃った盤は数えない。R で最初に戻す。
