# Publish or Perish

ROS 2 を学ぶための農場ゲーム。農場のロボットを topic と service で動かし、種まき・水やり・収穫で農場を大きくする。
課題は講習の回に対応していて、CLI で手で動かすところから、自分の C++ ノードで 2 台のロボットを無人で回すところまで進む。

![農場](docs/images/farm.png)

| パッケージ | 中身 |
|---|---|
| `publish_or_perish` | 農場のノード (C++) と、ブラウザで見る 3D 画面 (`web/`) |
| `publish_or_perish_answers` | 課題の解答例 (講師用) |

## 入れ方

ROS 2 Jazzy (Ubuntu 24.04) が入っている PC なら、ソースからビルドしなくても .deb で入れられる。

1. [リリースのページ](https://github.com/ForteFibre/publish_or_perish/releases) の最新の版から、2 つの .deb を落とす (PC の CPU に合わせて `amd64` か `arm64`)
   - `ros-jazzy-publish-or-perish_<版>-0noble_<CPU>.deb` (ゲーム)
   - `ros-jazzy-publish-or-perish-answers_<版>-0noble_<CPU>.deb` (お手本で動かす解答例)
2. 落とした場所で入れる。足りない ROS のパッケージ (rosbridge など) も一緒に入る

   ```bash
   sudo apt install ./ros-jazzy-publish-or-perish*.deb
   ```

3. 起動する

   ```bash
   source /opt/ros/jazzy/setup.bash
   ros2 launch publish_or_perish pop.launch.xml
   ```

4. ブラウザで開く。画面の「ほかのモード」から行き来できる
   - 農場: http://localhost:8765
   - 戦車ゲーム: http://localhost:8765/tank.html

新しい版に替えるときは、新しい .deb を落として同じように `sudo apt install ./ros-jazzy-publish-or-perish*.deb` をする。
消すときは `sudo apt remove ros-jazzy-publish-or-perish ros-jazzy-publish-or-perish-answers`。
進み具合は `~/.publish_or_perish/` にあるので、入れ直しても消えない。

## 遊び方 (ソースから)

```bash
cd ~/src26_ws
colcon build --symlink-install --merge-install --packages-select publish_or_perish
ros2 launch publish_or_perish farm.launch.xml
```

ブラウザで http://localhost:8765 を開く (WSL の場合も Windows 側のブラウザで開ける見込み。未確認)。
画面 (`publish_or_perish/web/dist`) がまだなければ, colcon build の前に作る (下の「画面を作る」)。
進み具合は `~/.publish_or_perish/save.txt` に保存される。最初からにするときは `reset:=true`、別の保存先は `save_path:=<path>` を付ける。

途中のステージから試すときは、画面の課題パネルの「ステージを選んで試す」が手軽 (下の「画面の機能」の「試し」)。
起動のときに決めるなら `start_stage:=<番号>` を付ける (前のステージは済みになる。番号はステージの番号で, 0 から)。今の記録を残すため、保存先も分ける。
ステージ 3 を、もう遊んだワークスペースで試し直す例 (別の名前のパッケージを使うので、遊んだ `tutorial_nodes` は変わらない):

```bash
cd ~/src26_ws/src && ros2 pkg create try_nodes
ros2 launch publish_or_perish farm.launch.xml start_stage:=3 package:=try_nodes save_path:=$HOME/.publish_or_perish/try.txt
```

rosbridge が入っていなければ `sudo apt install ros-jazzy-rosbridge-server` で入れる。

### VSCode の中で遊ぶ

`vscode/` に VSCode 拡張がある。VSCode の拡張機能のフォルダにリンクを張って入れ、VSCode のコマンドパレットで「Developer: Reload Window」(ウィンドウの再読み込み) をする。リンクなので、`vscode/` を直すと再読み込みだけで反映される。

```bash
ln -s ~/src26_ws/src/publish_or_perish/vscode ~/.vscode/extensions/fortefibre.publish-or-perish-0.1.0
```

ほかの PC に配るときは `python3 vscode/pack.py` で `vscode/publish-or-perish.vsix` を作り、`code --install-extension publish-or-perish.vsix` で入れる。

- **畑を小窓で開く** (Ctrl+Alt+H、またはステータスバーの課題をクリック): 畑を VSCode の浮動ウィンドウに出し、常に手前に置く。窓を小さくする (幅 560 px 未満か高さ 420 px 未満) と、上に今の課題を 1 行で出し、畑全体が収まる表示になる。最初は 1024×768 で開くので、角をつまんで縮める
- **畑を開く** (コマンドパレットの「Publish or Perish: 畑を開く」): エディタのタブとして開く
- **ステータスバー**: 今のステージ、課題、進み具合、配線の警告を出す。カーソルを乗せると課題の説明とヒントが出る
- **今の課題の説明を開く** (Ctrl+Alt+G、ステータスバーのツールチップ、または畑の「説明を読む」): 課題の説明をエディタの横に Markdown のプレビューで開く

## 戦車ゲーム

上から見た盤の上で戦車を動かし、敵の戦車を全部倒すと次の面に進む。当たり判定は 2D で自前に計算する。

モードは 2 つ。画面の上の帯で切り替える。

- 練習: 12 の課題を順に済ませる。段階は 手動 (キーとマウス) → CLI → 半自動 (走るのはキー、砲塔と撃つのは自分のノード) → 自動 (全部自分のノード)。課題ごとに専用の盤 (`PRACTICE`) があり、敵は弱い。残機は減らない。進み具合は `~/.publish_or_perish/tank_course.json`。説明は `web/public/guide/ja/tank_intro.md` と `t*_*.md`。半自動と自動の課題には、お手本 (`publish_or_perish_answers` の `tank_semi`・`tank_auto`) がある
- 自由に遊ぶ: 5 面、残機 3

```bash
ros2 launch publish_or_perish tank.launch.xml
```

ブラウザで http://localhost:8765/tank.html を開く。農場と同じポートを使うので、同時に起動するときは `web_port:=8775 rosbridge_port:=9095` のように変える。

- キー: W S で前後、A D で回る。マウスで砲塔を向け、クリックで撃つ。Space で地雷を置く。R でこの面をやり直す
- 弾は壁で跳ね返り、跳ね返った自分の弾にも当たる。弾同士は当たると両方消える。地雷は 10 秒たつか相手の戦車が 0.45 m まで近づくと爆発し、半径 0.6 m の戦車・弾・干し草を壊す
- 敵は 5 種類 (砲台・巡回・跳弾・地雷・速射)。種類ごとの速さと弾は `scripts/tank_sim.py` の `ENEMY`、面の配置は `STAGES`

自分のノードから使うもの (座標は盤の左下の角が原点, x 右, y 奥 [m]。向きは x 軸から左回り [rad])

| 名前 | 型 | 自分のノードから | 内容 |
|---|---|---|---|
| `/tank/cmd_vel` | `geometry_msgs/msg/Twist` | 送る | `linear.x` 前後の速さ (±0.9 m/s)、`angular.z` 回る速さ (±3.0 rad/s)。0.5 秒途切れると止まる |
| `/tank/turret` | `std_msgs/msg/Float64` | 送る | 砲塔を向ける向き (盤の角度)。4 rad/s で近づく |
| `/tank/fire` `/tank/mine` | `std_srvs/srv/Trigger` | 呼ぶ | 撃つ (出ている弾は 5 発まで)・地雷を置く (2 個まで) |
| `/tank/pose` | `geometry_msgs/msg/Pose` | 受ける | 自分の戦車の位置と車体の向き |
| `/tank/turret_now` | `std_msgs/msg/Float64` | 受ける | 今の砲塔の向き |
| `/tank/enemies` `/tank/bullets` | `geometry_msgs/msg/PoseArray` | 受ける | 残っている敵の位置と向き・飛んでいる弾の位置と進む向き |
| `/tank/status` | `std_msgs/msg/String` | 受ける | モード・課題・面・残機・段階・残りの敵 (JSON) |
| `/tank/goal` | `geometry_msgs/msg/Point` | 受ける | 旗の位置 (旗のある練習の盤だけ) |

キーの操作は画面から `/tank/ui` で届く。topic と service は ROS のグラフで送り手を調べ、画面の「この面で動かしたもの」にキー・CLI・自分のノードを分けて出す。練習の課題は、決めた送り手で動かしたときだけ済む。

## ステージ

| ステージ | 内容 | 講習 |
|---|---|---|
| 0 キーで動かしてみよう | 画面のキー (W A S D で移動, Z 種まき, X 水やり, C 収穫) で遊び方を覚える | なし |
| 1 手で動かしてみよう | `ros2 topic pub` / `ros2 topic echo` / `ros2 service call` | 入門 第8・9回 |
| 2 ワークスペースを作ろう | `mkdir -p ~/src26_ws/src`、`ros2 pkg create`、`colcon build`、`~/.bashrc` | 実践 第1回 |
| 3 最初のノードを動かそう | `hello_node` を書き、package.xml と CMakeLists.txt を ament_cmake_auto にし、ビルドして `ros2 run` | 実践 第2・3・4回 |
| 4 ノードで topic と service を使おう | 畑の横の看板を相手に、Publisher・Subscriber・受けて送る・service の client を 1 つずつ書く (畑とロボットは使わない) | 実践 第2・5・6・7回・入門 第9回 |
| 5 自分のノードでロボットを動かそう | ステージ 4 と同じ書き方で `/bot1/cmd_vel` を送り、畑を巡回する | 実践 第6回 |
| 6 畑を見て判断しよう | Subscriber と service の client。移動はキーで作業は自分のノード (半自動) から始め, 最後に移動も自分のノードにする (無人農場) | 実践 第7回 |
| 7 パラメータで作物を選ぼう | `ros2 param set /farm bot1.seed tomato` | 入門 第10回・実践 第12回 |
| 8 ロボットを 2 台にしよう | namespace と launch で同じノードを 2 つ動かす | 実践 第11回 |

ステージ 2・3 は農場がファイルを見て判定する。調べるのは `~/src26_ws` の `tutorial_nodes` (変えるときは `workspace:=<path>` と `package:=<名前>`。課題文のパスとコマンドもその値になる)。

## 画面の機能

- **キーで動かす** (左上の一覧): W A S D で移動, Q E で回る, Shift で速く, Z 種まき, X 水やり, C 収穫, Tab で操作するロボットを替える。キーの操作は `/farm/ui` で農場に届き, 課題では CLI や自分のノードと分けて数える (ステージ 0 はキー, ステージ 1 は CLI だけ, 半自動の課題は作業が自分のノード)
- **説明** (課題の「説明を読む」): その課題でやること、使う関数やコマンドの意味、うまくいかないときの見方を出す。ステージ 4 は課題とは別の例 (`/chatter` の talker と listener、受けて送る `/counter`、service の client など) で書き方を説明し、ステージ 5〜8 は完成したコードを載せず、考え方と要の数行を畳んだヒント (`<details><summary>題</summary>` 〜 `</details>`) にしている (解答例は講師用の `publish_or_perish_answers`)。ステージ 3 は決まった形なので全文を載せる。講習の資料を開かなくても進められるようにするためのもの。中身は `publish_or_perish/web/public/guide/ja/<課題の id>.md` で、文中の `~/src26_ws` と `tutorial_nodes` は起動引数の `workspace:=` と `package:=` の値に置き換えて出す。ターミナルに出る文は `{{msg:キー|名前=値}}` と書くと、英語の原文と訳になる (下の「ターミナルの文と訳」)。すべての課題に付けている。ステージ 0〜2 は操作やコマンドの意味と、うまくいかないとき (点検の欄の見方) を書いている
- **点検** (課題パネルの上、VSCode では「問題」パネル): ターミナルにはエラーが出ないか、出ても原因が分かりにくい間違いを、ファイル・`~/.bashrc`・動いているプロセスを外から見て見つける。ファイルは読むだけで書き換えない

  | 見つける間違い | 調べ方 |
  |---|---|
  | `src` やホームで `colcon build` した | その場の `build/COLCON_IGNORE`、`install/setup.bash` |
  | 最初のビルドで `--merge-install` を付け忘れた | `install/.colcon_install_layout` が `isolated` |
  | `--symlink-install` を付け忘れた | `install/share/<pkg>/package.xml` がリンクでない |
  | パッケージを `src` の外・パッケージの中に作った | `package.xml` の場所 |
  | ワークスペースの名前の打ち間違い | ホームにある、`src` を持つ似た名前 (編集距離 2 以内) のディレクトリ |
  | `~/.bashrc` の source の重複・打ち間違い・相対パス | `~/.bashrc` の各行と、source 先があるか |
  | .cpp を `CMakeLists.txt` に書いていない | `src/*.cpp` と `add_executable` の突き合わせ |
  | `CMakeLists.txt` に書いたファイルがない | 同上 |
  | `ament_auto_...` を使うのに package.xml が `ament_cmake` のまま | `<buildtool_depend>` |
  | include したパッケージが package.xml にない | `#include <pkg/...>` と `<depend>` の突き合わせ |
  | ビルドに失敗した | `log/latest_build` の最初のエラーを取り出し、よくあるものは日本語で意味を出す |
  | 直したあとビルドしていない | ソースと実行ファイルの更新時刻 |
  | ビルドし直したのに古いプロセスが動いている | `/proc/<pid>/exe` が `(deleted)`、または起動時刻より実行ファイルが新しい |
  | `ROS_DOMAIN_ID` が農場と違う | 動いているプロセスの環境変数 (`/proc/<pid>/environ`) |

- **配線図** (右下の「配線」): topic ごとに送り手・受け手・頻度・データ量を出す。受け手のいない topic、似た名前の打ち間違い、型や QoS の食い違いを警告する
- **ノードの小屋**: 自分のノードと CLI ごとに畑の奥へ小屋が建ち、メッセージ 1 つが光の粒 1 つになって飛ぶ。届かない粒は小屋の前に落ちる
- **時間の早送り** (右下の「時間」): 作物と水分の時間だけを 2 倍・4 倍にする。ロボットの動きは実時間のまま
- **お店**: 畑の拡張、新しい作物、タンク、2 台目のロボット
- **試し** (課題パネルの「ステージを選んで試す」): 選んだステージから、遊んだ記録とは別の保存 (`~/.publish_or_perish/trial.txt`) で始める。所持金は 1000 G。試しの間は課題の「済みにする」で次へ進める。「記録に戻る」で遊んだ記録 (`save.txt`) に戻る。農場を止めて起動し直すと記録から始まる
- **お手本** (課題の「お手本を見る」): その課題の解答例 (`publish_or_perish_answers`) を、ノード名 `demo_...` で農場から起動する。お手本がした動きと操作は課題に数えない。出力は `~/.publish_or_perish/demo.log`。お手本があるのはステージ 5〜8 の課題 (お店で買う `s5_buy` と、パラメータを変える `s4_tomato` を除く)。ステージ 6 の半自動の課題のお手本は作業だけをするので、移動はキーでする。農場を止めるとお手本も止まる

## 解答例 (講師用)

```bash
ros2 run publish_or_perish_answers stage4_patrol                          # ステージ 5 (名前は番号を 1 つ足す前のまま)
ros2 run publish_or_perish_answers stage5_farmer --ros-args -r __ns:=/bot1  # ステージ 6・7
ros2 run publish_or_perish_answers semi_farmer                            # ステージ 6 の半自動 (移動はキー)
ros2 launch publish_or_perish_answers stage7_two_bots.launch.xml           # ステージ 8
```

## ロボットとのやりとり

| 名前 | 型 | 向き | 内容 |
|---|---|---|---|
| `/bot1/cmd_vel` | `geometry_msgs/msg/Twist` | 送る | 速度 (機体座標, x 前 / y 左)。0.5 秒途切れると止まる |
| `/bot1/pose` | `geometry_msgs/msg/Pose` | 受ける | 位置 `position` [m] と向き `orientation` (z 軸まわりのクォータニオン。角度 [rad] は `2 * atan2(z, w)`)。1 マス = 1 m |
| `/bot1/tank` | `std_msgs/msg/Int32` | 受ける | 水タンクの残り。井戸 (マス (0, 0)) に立つと満タン |
| `/bot1/plant` `/bot1/water` `/bot1/harvest` | `std_srvs/srv/Trigger` | 呼ぶ | 足元のマスに種まき / 水やり / 収穫 |
| `/bot2/...` | 同上 | | 2 台目を買うと増える |
| `/field/moisture` | `nav_msgs/msg/OccupancyGrid` | 受ける | マスの水分 0〜100。`data[y * width + x]` |
| `/field/crops` | `nav_msgs/msg/OccupancyGrid` | 受ける | -1: なし, 0〜99: 生育中, 100: 実った, -2: 枯れた |
| `/money` | `std_msgs/msg/Int64` | 受ける | 所持金 |
| `/board/text` | `std_msgs/msg/String` | 送る | 看板に出す文字 (先頭の 40 文字) |
| `/board/number` | `std_msgs/msg/Int32` | 受ける | 看板が 2 秒ごとに出す 1〜50 の数 |
| `/board/answer` | `std_msgs/msg/Int32` | 送る | `/board/number` の 2 倍なら正解 (1 つの数に 1 回だけ数える) |
| `/board/bell` | `std_srvs/srv/Trigger` | 呼ぶ | 看板の鐘を鳴らす。response の message に何回目か |
| パラメータ `/farm` の `bot1.seed` | string | 設定 | 植える作物 (wheat / tomato / pumpkin, お店で解禁) |

## 課題の判定

農場は ROS のグラフを見て、誰が操作したかを判定する。

- `ros2 topic pub` などの CLI のノード (`_ros2cli_*`) と、自分で書いたノードを区別する
- CLI のノードがなく、自分のノードだけが動いているときは「無人運転中」になる
- `ros2 topic echo` や rqt_graph、RViz、`ros2 bag record` を使うと解ける隠し実績がある

## ターミナルの文と訳

ターミナルに出る文 (service の返事、`ros2 param set` で断った理由、起動のログ) は英語にしている。
ROS のエラーと同じく英語で読み、画面とガイドが訳を添える。
画面にだけ出る文 (課題、点検、お店、実績、通知) は、農場からキーと値で送り、画面が訳す。

文はすべて訳の表 `publish_or_perish/web/public/i18n/<言語>.json` にある。

| 表 | 中身 |
|---|---|
| `en.json` | ターミナルに出る文の元 (`srv` `param` `console` `crop` `tank`)。C++ はビルドのときにここから `messages_en.hpp` を作り (`cmake/gen_messages.py`)、`tank_sim.py` は起動時に読む |
| `ja.json` | すべての文の日本語。画面にだけ出る文はここが元 (英語の画面はまだないので、英語の表にない文は日本語で出す) |

- 文を足すときは、C++ では `Msg{"キー", {{"名前", 値}}}`、`tank_sim.py` では `msg('キー', 名前=値)` と書き、表に `{{名前}}` を使った文を足す。値には、それ自体を訳す文 (例: 作物の名前 `Msg{"crop.wheat"}`) も渡せる
- 表と使う側が合っているかは `pnpm test` (キーがあるか、埋め込みの名前が同じか) と、C++ の `test_messages` (英語の文が作れるか。`colcon test --merge-install --packages-select publish_or_perish`) で確かめる
- 画面の言語は `?lang=en` で変えられる (試すとき用)。VSCode の中では VSCode の表示言語になる
- VSCode 拡張そのものの文言は `vscode/package.nls*.json` と `vscode/l10n/` にある

## 画面を作る

画面のソースは `publish_or_perish/web/` にあり (React, three.js, TypeScript), ビルドした `web/dist/` を colcon build が share へ入れる。
`web/dist/` は git に入れない。ビルドは Docker の中で行うので, ROS の環境に Node は要らない。

```bash
cd ~/src26_ws/src/publish_or_perish/publish_or_perish
docker build -f web/Dockerfile --output type=local,dest=web/dist .   # テストも走る
cd ~/src26_ws && colcon build --symlink-install --merge-install --packages-select publish_or_perish
```

出力のファイル名は毎回同じなので, `--symlink-install` で入れたあとは, 画面を直して `docker build` し直すだけで反映される (ファイルが増えたときは colcon build し直す)。

画面を直すときは, 手元に Node (24 以上) と pnpm を入れて, 農場を起動したまま Vite の開発用サーバーを使うと, 保存するたびに画面が変わる。

```bash
cd publish_or_perish/web
pnpm install
pnpm dev          # http://localhost:5173 (/rosbridge を 9090 に中継する)
pnpm test         # ガイドの描画, 記録した /farm/state がスキーマに合うか, 訳の表と C++ / tank_sim.py / 画面が合っているか
pnpm typecheck
```

`/farm/state` の形を変えたら, `packages/ros/src/farm.ts` のスキーマを直し, `packages/ros/src/fixtures/` に記録し直した状態を置く (`ros2 topic echo --once --field data /farm/state --full-length` の出力)。

## .deb を作る

`tools/build_deb.sh` が 2 つの .deb を作る。ROS 2 Jazzy の入った Ubuntu 24.04 の中で root で動かす前提なので、手元では Docker で動かす。

```bash
docker run --rm -v "$PWD":/src:ro -v "$PWD/deb":/out -e HOST_UID="$(id -u)" ros:jazzy-ros-base \
  bash /src/tools/build_deb.sh /out
```

- スクリプトがするのは、画面 (`web/dist`) を作ることと、`bloom-generate rosdebian` → `fakeroot debian/rules binary` を呼ぶことだけ
- リリース: `package.xml` の `<version>` (2 つとも) を上げてから、同じ版のタグ `v<版>` を push する。`.github/workflows/release.yml` が amd64 と arm64 の .deb を作ってリリースに添付する

## 構成

- `publish_or_perish/src/world.cpp`: 農場の規則 (ROS に依存しない)
- `publish_or_perish/src/progress.cpp`: 課題・実績・レベル
- `publish_or_perish/src/farm_node.cpp`: ROS の topic / service、グラフの読み取り、保存、画面用の状態 (`/farm/state`)
- `publish_or_perish/web/`: 画面 (React, three.js, TypeScript)。画面を配るサーバー (`scripts/web_server.py`) の `/rosbridge` を通して rosbridge (9090) につなぎ、`/farm/state` を読み、`/farm/ui` にお店と早送りの操作を送る。作り方は「画面を作る」、設計は `docs/design/web-architecture.md`
- `vscode/`: VSCode 拡張 (畑を小窓で開く、ステータスバーに課題を出す)。colcon は読まない (`COLCON_IGNORE`)
