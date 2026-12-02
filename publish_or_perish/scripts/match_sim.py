#!/usr/bin/env python3
"""大会モードのシミュレーター. MuJoCo でフィールド・オブジェクト・ロボットを動かし, 練習の課題と試合を判定する.

  ros2 run publish_or_perish match_sim.py --ros-args -p model:=<MJCF>

ロボット (赤コート): 台車 + マストを上下するリフト + 前へ伸びるアーム + ボトルの胴を爪で挟むハンド (横 3 x 奥 2 の 6 か所)
                   + 台車の上の投げる腕 (先の皿に除草剤ボトルを立てて載せ, 振り上げて後ろへ投げる).
ボトル・サイコロは機構で物理的に動く (爪で挟んで摩擦で持つ, 爪の先で押して転がす, 腕で振って投げる).
機構の形と寸法は tools/harurobo2027_field.py の先頭.

モード (画面で選ぶ)
  free    自由走行. 時間も課題もない
  course  練習. 手動 → 半自動 → 自動 の順に課題を済ませる. 進み具合は ~/.publish_or_perish/match_course.json
  match   試合. セッティング 60 秒 → 試合 180 秒. 得点を数える

自分のノードから使うもの
  /robot/cmd_vel        geometry_msgs/msg/Twist   受ける  台車の速度 (機体座標, x 前 / y 左 [m/s], z まわり [rad/s]). 0.5 秒途切れると止まる.
                                                          回る速さが 0 の間は, そのときの向きを保つ (ジャイロで向きを保つ台車と同じ)
  /robot/arm/extend     std_msgs/msg/Float64      受ける  アームの伸びの目標 [m] (0〜0.46). 0.4 m/s で近づく
  /robot/arm/lift       std_msgs/msg/Float64      受ける  リフトの高さの目標 [m] (0〜0.35). 0.3 m/s で近づく
  /robot/arm/extend_now std_msgs/msg/Float64      出す    今のアームの伸び [m]
  /robot/arm/lift_now   std_msgs/msg/Float64      出す    今のリフトの高さ [m]
  /robot/hand/grip      std_msgs/msg/Float64MultiArray 受ける 6 か所の爪の目標 (0 開く 〜 1 閉じる). 並びは 前の列の 左・中・右, 奥の列の 左・中・右
  /robot/hand/grip_now  std_msgs/msg/Float64MultiArray 出す   6 か所の爪の今の閉じ具合 (0〜1. 何かを挟むとそこで止まる)
  /robot/hand/holding   std_msgs/msg/Int32MultiArray   出す   6 か所それぞれ, 閉じた爪がボトルを挟んでいれば 1 (床に下ろしていても 1)
  /robot/hand/in_range  std_msgs/msg/Int32MultiArray   出す   6 か所それぞれ, 立っているボトルが爪の間の挟める位置にあれば 1
                                                          (爪の間の真ん中から 横 8 mm・前後 10 mm 以内で, リフトが 0.12 m 以下)
  /robot/thrower/angle  std_msgs/msg/Float64      受ける  投げる腕の角度の目標 [rad] (0〜1.3). 0 で前へ寝ていて, 増やすと振り上がる.
                                                          皿のボトルは腕が止まるときに後ろへ飛ぶ (0.8 rad で約 1.6 m, 1.0 rad で約 2.2 m)
  /robot/thrower/angle_now std_msgs/msg/Float64   出す    投げる腕の今の角度 [rad]
  /robot/pose           geometry_msgs/msg/Pose    出す    台車の位置 [m] と向き (z 軸まわりのクォータニオン). 原点はフィールドの中心, x 右 (赤 → 青), y 奥
  /robot/carrying       std_msgs/msg/Int32        出す    持っているボトルの本数 (ロボットに触れていて, 床と木枠に触れていない. 皿の上も数える)
  /robot/dice_top       std_msgs/msg/Int32        出す    自チームのサイコロの上の目 (サイコロゾーンの外なら 0)
  /operator/button      std_msgs/msg/Int32        出す    画面で数字キー (1〜5) を押したときにその数 (半自動で使う)
  /robot/status         std_msgs/msg/String       出す    上のまとめ (JSON)
  service (std_srvs/srv/Trigger. 結果は response の message に英語で返す. 文は訳の表 share/publish_or_perish/i18n/en.json)
    /robot/signal  合図 (満開宣言) の灯りを付ける / 消す
    /match/start   試合を始める (セッティング中に呼ぶと飛ばす) / /match/retry リトライ / /match/reset 最初の位置に戻す
  /match/status         std_msgs/msg/String       出す    モード・残り時間・得点の内訳・練習の課題 (JSON)

画面とのやりとり (自分のノードからは使わない)
  /match/ui     std_msgs/msg/String  受ける  キーの操作 ("drive vx vy wz", "arm extend 0.3", "grip all 1", "grip 2 0", "grip next 0",
                                             "thrower 1.0", "act signal", "button 1", "mode course" など)
                                             試し ("trial <課題の id>" / "trial off" / "skip"), お手本 ("demo auto" / "demo semi" / "demo stop")
  /match/state  std_msgs/msg/String  出す    動く物の位置と向き, 状態 (JSON). 文言はキーと値 (訳の表の match.*) で送り, 画面が訳す
キーの操作は /match/ui で受けるので, 判定では「キー」と「CLI (ros2 topic pub など)」と「自分のノード」を分けられる.

判定 (赤コートの 1 チームで遊ぶ. ルールブック ver.1.0.1 の 3.6〜3.8, 5)
  A エリア 2 に初めて進入 10 点 / B サイコロの目を初めて変える 20 点 / C 共通ゾーンに完全に接地した桜ボトル 1 本 30 点
  D 雑草ゾーンに完全に接地していない雑草ボトル 1 本 -15 点 / E 五分咲き 90 点 / F 満開 180 点
  桜ボトルは, 置いたときに 下の番号の共通ゾーンが全部埋まっている・自分の雑草ボトルが全部立っている・(12 番は) 五分咲き
  のときだけ数える. 満開の状態で合図をすると満開宣言. 相手のコートに入ると強制リトライ (試合では止まる).
  サイコロの目の数より多くボトルを持つと反則 (5.4). 試合では強制リトライ (止まる).

試し: 練習の課題を選ぶと, その課題から始める. 進み具合は保存しない (遊んだ記録は変わらない). 試しの間は課題を済みにできる.
お手本: 解答例 (publish_or_perish_answers の match_auto / match_semi) をノード名 demo_ で動かす. お手本を動かした回は,
  練習の課題にも自己ベストにも数えない (R で最初の位置に戻すまで).

物理は実時間に合わせて進める (重くて追いつかないときは遅れる). MuJoCo は Python 版 (pip の mujoco) を使う.
"""
import json
import math
import os
import signal
import subprocess
import time

try:
    import mujoco
except ImportError:
    # pip の mujoco が無ければ, CMake が同梱した mujoco (lib/publish_or_perish/vendor/python) を使う.
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vendor', 'python'))
    import mujoco
import numpy as np
import rclpy
from ament_index_python.packages import PackageNotFoundError, get_package_prefix, get_package_share_directory
from geometry_msgs.msg import Point, Pose, Quaternion, Twist
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import Float64, Float64MultiArray, Int32, Int32MultiArray, String
from std_srvs.srv import Trigger


def load_messages():
    """英語の訳の表を, . でつないだキー → 文 の辞書にする."""
    path = os.path.join(get_package_share_directory('publish_or_perish'), 'i18n', 'en.json')
    with open(path, encoding='utf-8') as f:
        tree = json.load(f)
    flat = {}

    def walk(prefix, node):
        for k, v in node.items():
            key = f'{prefix}.{k}' if prefix else k
            walk(key, v) if isinstance(v, dict) else flat.__setitem__(key, v)
    walk('', tree)
    return flat


EN = load_messages()


def msg(key, **args):
    """文言をキーと値で表す (画面に送る形). 値は文字列にしておく. msg の形の値は, それ自体を訳す文."""
    return {'key': key, 'args': {k: v if isinstance(v, dict) else str(v) for k, v in args.items()}}


def render_en(m):
    """英語の文にする. 表にないキーはキーのまま. {{名前}} を値で置き換える (i18next と同じ書き方)."""
    text = EN.get(m['key'], m['key'])
    for k, v in m['args'].items():
        text = text.replace('{{' + k + '}}', render_en(v) if isinstance(v, dict) else v)
    return text


MAX_LINEAR = 2.0         # [m/s]
MAX_ANGULAR = 3.0        # [rad/s]
CMD_TIMEOUT = 0.5        # [s]
START_YAW = math.pi / 2  # スタートゾーンで奥 (+y) を向く
EXTEND_MAX, LIFT_MAX = 0.46, 0.35
EXTEND_SPEED, LIFT_SPEED = 0.4, 0.3   # [m/s]
SETTING_SEC, MATCH_SEC = 60.0, 180.0  # 3.2.1, 1 試合 3 分
POINTS = {'A': 10, 'B': 20, 'C': 30, 'D': -15, 'E': 90, 'F': 180}   # 項目の名前は訳の表の match.item.<記号>
BEST_PATH = os.path.expanduser('~/.publish_or_perish/match_best.json')
COURSE_PATH = os.path.expanduser('~/.publish_or_perish/match_course.json')
UI_TIMEOUT = 0.3         # キーの走行指令が途切れたら止める [s]
# 回る指令が 0 の間は向きを保つ. 腕を伸ばしてボトルを持ったまま横に走り出すと, その反動で向きが 2° ほど回り,
# そのまま走ると横へ流れて木枠に当たった (キーで操作したとき). 保つ強さ [1/s] と, 保つために出す回る速さの上限 [rad/s]
YAW_HOLD_GAIN, YAW_HOLD_MAX = 4.0, 0.5
BUTTON_WINDOW = 6.0      # ボタンを押してから, この秒数の間の動きを「ボタンで動いた」とみなす

# 練習の課題. 段階ごとに順番に済ませる. 説明は web/public/guide/<言語>/<id>.md,
# 段階の名前は訳の表の match.level.<段階>, 課題の題は match.task.<id>
COURSE = [
    ('manual', ['m_exit', 'm_dice', 'm_grab', 'm_place', 'm_half', 'm_bloom']),
    ('semi', ['s_button', 's_grab', 's_place', 's_dice', 's_bloom']),
    ('auto', ['a_exit', 'a_dice', 'a_place', 'a_bloom']),
]
# 送り手の名前は訳の表の match.src.<送り手> (keyboard / cli / player)
SOURCES = ('keyboard', 'cli', 'player')
# 判定で「自分のノード」に数えないノード (画面の中継, ツール, このシミュレーター)
# demo_ はお手本 (画面から起動した解答例)
TOOL_PREFIXES = ('match_sim', 'farm', 'tank_sim', 'rosbridge', 'rosapi', 'rviz', 'rqt', 'rosbag2', 'launch_ros_', 'transform_listener_impl', '_ros2cli_daemon',
                 'demo_')
# お手本: 種類 -> 解答例の実行ファイル
DEMOS = {'auto': 'match_auto', 'semi': 'match_semi'}
DEMO_LOG = os.path.expanduser('~/.publish_or_perish/demo.log')

SLOTS = 6                # ハンドの爪の数 (挟む場所). 番号 1〜6 = 前の列の 左・中・右, 奥の列の 左・中・右
JAW_TRAVEL = 0.008       # 爪が閉じる向きに動ける距離 [m] (モデルの robot_jaw*l の range と同じ)
THROWER_MAX = 1.3        # 投げる腕の角度の上限 [rad] (モデルの robot_thrower の range と同じ)
KEY_THROW = 1.0          # キー (T) で投げるときの角度 [rad]. 約 2.2 m 後ろへ飛ぶ
# キー (P) で 1 か所開けるときの順 (真ん中から)
OPEN_ORDER = [2, 1, 3, 5, 4, 6]
# 挟める位置 (/robot/hand/in_range): 爪の間の真ん中からのずれ [m] と, 爪の下端のボトルの底からの高さの上限 [m].
# 横 8 mm・前後 10 mm はつかめることを確かめた範囲. 高さは リフト 0.12 m (爪の下端 0.16 m) までつかめて 0.14 m ではつかめなかった
IN_RANGE_SIDE, IN_RANGE_FRONT, IN_RANGE_HEIGHT = 0.008, 0.010, 0.16
JAW_BOTTOM = -0.18       # 爪の下端の, 挟む場所 (robot_slot<n>) からの高さ [m] (モデルの JAW_Z - 爪の高さの半分)
HOLD_SEC = 0.3           # 床から離れてロボットに触れている状態がこの秒数続いたら, 持っているとみなす
                         # (開いた爪にこすれて一瞬浮いたボトルを数えないため)
# サイコロの面の向き (サイコロの座標) と目. 生成スクリプト (tools/harurobo2027_field.py) の FACES と同じ
DICE_FACES = {1: (0, 0, 1), 6: (0, 0, -1), 2: (1, 0, 0), 5: (-1, 0, 0), 3: (0, 1, 0), 4: (0, -1, 0)}


def yaw_quat(yaw):
    return np.array([math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)])


class MatchSim(Node):
    def __init__(self):
        super().__init__('match_sim')
        default_model = os.path.join(get_package_share_directory('publish_or_perish'), 'models/harurobo2027/harurobo2027.xml')
        path = self.declare_parameter('model', default_model).value
        self.side = 'red'
        m = self.m = mujoco.MjModel.from_xml_path(path)
        self.d = mujoco.MjData(m)
        jadr = lambda n: m.jnt_qposadr[m.joint(n).id]
        self.yaw_adr, self.ext_adr, self.lift_adr = jadr('robot_yaw'), jadr('robot_extend'), jadr('robot_lift')
        self.act = {n: m.actuator(n).id for n in ('robot_vx', 'robot_vy', 'robot_wz', 'robot_lift', 'robot_extend', 'robot_thrower')}
        self.jaw_act = [m.actuator(f'robot_jaw{i}').id for i in range(1, SLOTS + 1)]
        self.jaw_adr = [jadr(f'robot_jaw{i}l') for i in range(1, SLOTS + 1)]
        self.thr_adr = jadr('robot_thrower')
        self.slot_body = [m.body(f'robot_slot{i}').id for i in range(1, SLOTS + 1)]
        self.robot_id = m.body('robot').id
        self.hand_site = m.site('hand_center').id
        # 当たり判定: ロボットの geom (爪は挟む場所ごと), フィールドの geom (床・木枠)
        self.robot_geoms = {g for g in range(m.ngeom) if m.body(m.geom_bodyid[g]).name.startswith('robot')}
        self.jaw_slot = {g: int(m.geom(g).name[9]) for g in self.robot_geoms if (m.geom(g).name or '').startswith('robot_jaw')}
        self.field_geoms = {g for g in range(m.ngeom) if m.body(m.geom_bodyid[g]).name == 'field'}
        self.cup_body = m.body('robot_thrower').id
        # 画面に送る物: ロボットの body と, freejoint を持つオブジェクト
        robot_bodies = {b for b in range(m.nbody) if m.body(b).name.startswith('robot')}
        self.free = {m.body(b).name: b for b in range(m.nbody)
                     if m.body_jntnum[b] > 0 and m.jnt_type[m.body_jntadr[b]] == mujoco.mjtJoint.mjJNT_FREE}
        self.moving = sorted(robot_bodies | set(self.free.values()))
        # ボトル (持っているかを数える物): 自チームの桜・除草剤ボトル
        self.bottles = [n for n in self.free if n.startswith(f'{self.side}_sakura') or n.startswith(f'{self.side}_herbicide')]
        self.bottle_of = {self.free[n]: n for n in self.bottles}
        zone = m.site(f'{self.side}_dice')
        self.dice_zone = (m.site_pos[zone.id][:2].copy(), m.site_size[zone.id][:2].copy())
        # ゾーンの長方形 (中心 xy, 半分の大きさ xy)
        self.rect = {m.site(i).name: (m.site_pos[i][:2].copy(), m.site_size[i][:2].copy()) for i in range(m.nsite)}
        self.sakura = [n for n in self.free if n.startswith(f'{self.side}_sakura')]
        self.weeds = [n for n in self.free if n.startswith(f'{self.side}_weed')]
        self.mode = 'free'        # free (自由走行) / course (練習) / match (試合)
        self.phase = 'ready'      # 試合の段階: ready (始める前) / setting / match / finished
        self.phase_t = 0.0
        self.best = self.load_json(BEST_PATH)
        self.course = self.load_json(COURSE_PATH)   # 済んだ課題の id -> 済んだ日時
        self.trial = False        # 試し (練習の課題を選んで始めた. 進み具合を保存しない)
        self.demo = None          # 動かしているお手本 (subprocess.Popen) と種類
        self.demo_kind = ''
        self.ui_cmd, self.ui_time = (0.0, 0.0, 0.0), -1.0
        self.yaw_hold = None      # 向きを保つときの向き [rad] (回る指令が 0 になったときの向き)
        self.reset()

        self.cmd = (0.0, 0.0, 0.0)
        self.cmd_time = -1.0
        self.create_subscription(Twist, '/robot/cmd_vel', self.on_cmd, 10)
        self.create_subscription(Float64, '/robot/arm/extend', lambda m: self.on_arm('extend', m.data), 10)
        self.create_subscription(Float64, '/robot/arm/lift', lambda m: self.on_arm('lift', m.data), 10)
        self.create_subscription(Float64MultiArray, '/robot/hand/grip', lambda m: self.on_grip(list(m.data)), 10)
        self.create_subscription(Float64, '/robot/thrower/angle', lambda m: self.on_thrower(m.data), 10)
        self.grip_now_pub = self.create_publisher(Float64MultiArray, '/robot/hand/grip_now', 10)
        self.holding_pub = self.create_publisher(Int32MultiArray, '/robot/hand/holding', 10)
        self.in_range_pub = self.create_publisher(Int32MultiArray, '/robot/hand/in_range', 10)
        self.thrower_now_pub = self.create_publisher(Float64, '/robot/thrower/angle_now', 10)
        self.create_subscription(String, '/match/ui', self.on_ui, 10)
        self.button_pub = self.create_publisher(Int32, '/operator/button', 10)
        self.now_pub = {k: self.create_publisher(Float64, f'/robot/arm/{k}_now', 10) for k in ('extend', 'lift')}
        self.carrying_pub = self.create_publisher(Int32, '/robot/carrying', 10)
        self.dice_pub = self.create_publisher(Int32, '/robot/dice_top', 10)
        self.src_cache = {}
        self.pose_pub = self.create_publisher(Pose, '/robot/pose', 10)
        self.status_pub = self.create_publisher(String, '/robot/status', 10)
        self.state_pub = self.create_publisher(String, '/match/state', 10)
        self.match_pub = self.create_publisher(String, '/match/status', 10)
        self.actions = {'signal': self.toggle_signal}
        for name, fn in [(f'/robot/{k}', f) for k, f in self.actions.items()] + [
                ('/match/reset', self.on_reset), ('/match/start', self.start), ('/match/retry', self.retry)]:
            self.create_service(Trigger, name, self.service(name, fn))
        self.create_timer(0.01, self.step)        # 物理を進める
        self.create_timer(1 / 30, self.publish)   # 画面・/robot/pose・/robot/status は 30 Hz
        self.get_logger().info(render_en(msg('match.loaded', path=path, bodies=m.nbody, geoms=m.ngeom)))

    # ------------------------------------------------------------ 状態
    def reset(self):
        mujoco.mj_resetData(self.m, self.d)
        self.d.qpos[self.yaw_adr] = START_YAW
        mujoco.mj_forward(self.m, self.d)
        self.yaw_hold = None
        self.target = {'extend': 0.0, 'lift': 0.0}
        self.ctrl = {'extend': 0.0, 'lift': 0.0}
        self.grip = [0.0] * SLOTS   # 爪の目標 (0 開く〜1 閉じる)
        self.thrower = 0.0          # 投げる腕の角度の目標 [rad]
        self.carried = []           # 持っているボトルの名前 (接触から出す. publish のたびに数え直す)
        self.holding = [0] * SLOTS  # 挟む場所ごとに, ボトルを持っているか
        self.in_cup = None          # 皿の上の除草剤ボトル
        self.last_src = {}          # 機構の操作ごとの最後の送り手 (grip / thrower / extend / lift)
        self.over_limit = False     # サイコロの目より多く持っている (5.4)
        self.touching_robot = set() # ロボットに触れているボトル (置いたかの判定で, 触れている間は数えない)
        self.gripped = set()        # 閉じた爪が挟んでいるボトル (床に下ろしていても含む)
        self.up_since = {}          # ボトル -> 床から離れてロボットに触れ始めた時刻
        self.signal = False
        self.last_action = None   # 最後の操作の結果 (msg の形). 画面が訳す
        self.last_ok = True       # その操作がうまくいったか
        self.t0 = time.monotonic()
        # 判定
        self.got = {'A': False, 'B': False, 'E': False, 'F': False}
        self.dice0 = self.dice_top()
        self.dice_prev = self.dice0   # 目が変わったかを見る
        self.placed = {}          # 桜ボトルの名前 -> (共通ゾーンの番号, 数えるか)
        self.stopped = None       # 強制リトライで止めている理由 (msg の形)
        self.message = None       # 画面に大きく出す知らせ (msg の形)
        self.result = None
        self.declared = False     # 満開宣言をした (練習で使う)
        # この回 (最後に最初の位置に戻してから) の操作. 練習の自動・半自動の判定に使う
        # demo: この回にお手本を動かしたか (動かしている間に R で戻しても, お手本は動き続けるので数えない)
        self.run = {'drive': set(), 'mech': set(), 't0': self.d.time, 'demo': getattr(self, 'demo', None) is not None}
        self.events = []          # (時刻, 種類, 送り手, 中身)
        self.course_note = None   # いまの課題が済まない理由 (msg の形)

    def set_target(self, key, value):
        if self.frozen():
            return
        hi = EXTEND_MAX if key == 'extend' else LIFT_MAX
        self.target[key] = max(0.0, min(hi, float(value)))

    def robot_yaw(self):
        y = self.d.qpos[self.yaw_adr]
        return math.atan2(math.sin(y), math.cos(y))

    def dice_top(self):
        """自チームのサイコロの上の目. サイコロゾーンに完全に接地していなければ 0 (2 本目以降を持てない)."""
        b = self.free[f'{self.side}_dice']
        p = self.d.xpos[b]
        R = self.d.xmat[b].reshape(3, 3)
        (cx, cy), (hx, hy) = self.dice_zone
        corners = [R @ np.array([sx, sy, 0]) * 0.075 + p for sx in (-1, 1) for sy in (-1, 1)]
        inside = all(abs(c[0] - cx) <= hx and abs(c[1] - cy) <= hy for c in corners)
        top = max(DICE_FACES, key=lambda n: (R @ np.array(DICE_FACES[n]))[2])
        grounded = p[2] < 0.08 and (R @ np.array(DICE_FACES[top]))[2] > 0.97
        return top if inside and grounded else 0

    def free_adr(self, name):
        j = self.m.body_jntadr[self.free[name]]
        return self.m.jnt_qposadr[j], self.m.jnt_dofadr[j]

    def contacts(self):
        """持っているボトルを接触から数える. ロボットに触れていて, 床と木枠に触れていない状態が HOLD_SEC 続いたボトルを持っているとみなす.
        返すのは (持っているボトルの名前, 挟む場所ごとの挟んでいるか, 皿の上のボトル, ロボットに触れているボトル, 閉じた爪が挟んでいるボトル).
        挟んでいるか は, 閉じた爪にボトルが触れていること (床に下ろしていても数える. 置くときに, どの爪を開けるかに使う)."""
        touch_robot, touch_field, slot_of, on_cup = set(), set(), {}, set()
        bodyid = self.m.geom_bodyid
        for c in self.d.contact[:self.d.ncon]:
            for g, o in ((c.geom1, c.geom2), (c.geom2, c.geom1)):
                name = self.bottle_of.get(bodyid[g])
                if name is None:
                    continue
                if o in self.robot_geoms:
                    touch_robot.add(name)
                    if o in self.jaw_slot:
                        slot_of[name] = self.jaw_slot[o]
                    if bodyid[o] == self.cup_body:
                        on_cup.add(name)
                elif o in self.field_geoms:
                    touch_field.add(name)
        up = touch_robot - touch_field
        self.up_since = {n: self.up_since.get(n, self.d.time) for n in up}
        carried = sorted(n for n in up if self.d.time - self.up_since[n] >= HOLD_SEC)
        holding = [0] * SLOTS
        gripped = set()
        for name, slot in slot_of.items():
            if self.grip[slot - 1] > 0.5:
                holding[slot - 1] = 1
                gripped.add(name)
        cup = next((n for n in carried if n in on_cup and n not in slot_of), None)
        return carried, holding, cup, touch_robot, gripped

    def in_range(self):
        """挟む場所ごとに, 立っているボトルが爪の間の挟める位置にあるか (1 / 0). 持っているボトルは数えない."""
        y = self.robot_yaw()
        fwd, side = np.array([math.cos(y), math.sin(y)]), np.array([-math.sin(y), math.cos(y)])
        out = [0] * SLOTS
        for i, b in enumerate(self.slot_body):
            sp = self.d.xpos[b]
            for name in self.bottles:
                if name in self.carried or name in self.gripped:
                    continue
                bb = self.free[name]
                p = self.d.xpos[bb]
                if self.d.xmat[bb].reshape(3, 3)[2, 2] < 0.9:
                    continue   # 倒れている
                rel = p[:2] - sp[:2]
                h = sp[2] + JAW_BOTTOM - p[2]
                if abs(rel @ side) <= IN_RANGE_SIDE and abs(rel @ fwd) <= IN_RANGE_FRONT and h <= IN_RANGE_HEIGHT:
                    out[i] = 1
                    break
        return out

    def update_contacts(self):
        """持っているボトルを数え直し, 持ち上げた・投げた・サイコロの目が変わった・持ちすぎ (5.4) を見る."""
        before, cup_before = set(self.carried), self.in_cup
        self.carried, self.holding, self.in_cup, self.touching_robot, self.gripped = self.contacts()
        new = [n for n in self.carried if n not in before and n != self.in_cup]
        if new:
            self.events.append((self.d.time, 'grab', self.last_src.get('grip', ''), True))
            self.last_action, self.last_ok = msg('match.held', names=', '.join(new), held=len(self.carried)), True
        # 皿の上のボトルが, 腕を振ったあとに何にも触れずに離れた
        if cup_before and cup_before not in self.touching_robot and self.thrower > 0.3:
            self.events.append((self.d.time, 'throw', self.last_src.get('thrower', ''), True))
            self.last_action, self.last_ok = msg('match.thrown', name=cup_before, angle=f'{self.thrower:.2f}'), True
        top = self.dice_top()
        if top and self.dice_prev and top != self.dice_prev:
            src = max(('extend', 'lift'), key=lambda k: next((t for t, kk, _, _ in reversed(self.events) if kk == k), -1))
            self.events.append((self.d.time, 'dice', self.last_src.get(src, ''), True))
            self.last_action, self.last_ok = msg('match.dice_rolled', before=self.dice_prev, after=top), True
        if top or self.dice_prev == 0:
            self.dice_prev = top
        # サイコロの目より多く持つと反則 (5.4). 目が 0 (サイコロゾーンの外) なら 1 本も持てない
        over = len(self.carried) > top
        if over and not self.over_limit:
            if self.mode == 'match' and self.phase == 'match':
                self.stopped = msg('match.notice.over_limit_stop', held=len(self.carried), limit=top)
                self.message = self.stopped
            elif not (self.mode == 'match' and self.phase in ('setting', 'finished')):
                self.message = msg('match.notice.over_limit', held=len(self.carried), limit=top)
        self.over_limit = over

    # ------------------------------------------------------------ 誰が動かしたか
    def classify(self, names):
        cli = any(n.startswith('_ros2cli_') and not n.startswith('_ros2cli_daemon') for n in names)
        player = any(not n.startswith('_ros2cli_') and not n.startswith(TOOL_PREFIXES) for n in names)
        return 'player' if player and not cli else 'cli' if cli and not player else 'mixed' if cli and player else ''

    def topic_source(self, topic):
        """topic を publish しているノードが CLI か自分のノードか. 0.5 秒ごとに調べ直す."""
        now = time.monotonic()
        hit = self.src_cache.get(topic)
        if hit and now - hit[0] < 0.5:
            return hit[1]
        src = self.classify([e.node_name for e in self.get_publishers_info_by_topic(topic)])
        self.src_cache[topic] = (now, src)
        return src

    def service_source(self, service):
        """service の client を持っているノードが CLI か自分のノードか (server には呼んだノードが分からないので, グラフから探す)."""
        names = []
        for name, ns in self.get_node_names_and_namespaces():
            try:
                if any(s == service for s, _ in self.get_client_names_and_types_by_node(name, ns)):
                    names.append(name)
            except Exception:
                continue   # 調べている間にノードが終わった
        return self.classify(names)

    def used(self, kind, src):
        """この回に使った操作を覚える. kind は drive (走る) か mech (機構)."""
        for s_ in ('cli', 'player') if src == 'mixed' else (src,):
            if s_:
                self.run[kind].add(s_)

    # ------------------------------------------------------------ topic
    def on_cmd(self, twist):
        clamp = lambda v, lim: max(-lim, min(lim, v))
        self.cmd = (clamp(twist.linear.x, MAX_LINEAR), clamp(twist.linear.y, MAX_LINEAR), clamp(twist.angular.z, MAX_ANGULAR))
        self.cmd_time = time.monotonic()
        if any(abs(v) > 1e-3 for v in self.cmd):
            self.used('drive', self.topic_source('/robot/cmd_vel'))

    def on_arm(self, key, value, src=None):
        src = src or self.topic_source(f'/robot/arm/{key}')
        if self.frozen():
            return
        before = self.target[key]
        self.set_target(key, value)
        if abs(self.target[key] - before) > 1e-4:
            self.mech_used(key, src, self.target[key])

    def mech_used(self, key, src, value):
        """機構の操作を覚える (練習の判定に使う)."""
        self.used('mech', src)
        self.last_src[key] = src
        self.events.append((self.d.time, key, src, value))

    def on_grip(self, values, src=None):
        """爪の目標. values は 6 つ (0 開く〜1 閉じる). 数が違うと無視する."""
        src = src or self.topic_source('/robot/hand/grip')
        if self.frozen():
            return
        if len(values) != SLOTS:
            self.get_logger().warning(render_en(msg('match.grip.bad', n=len(values), want=SLOTS)))
            return
        new = [max(0.0, min(1.0, float(v))) for v in values]
        if any(abs(a - b) > 1e-3 for a, b in zip(new, self.grip)):
            closing = any(b > a + 1e-3 for a, b in zip(self.grip, new))
            self.grip = new
            self.mech_used('grip', src, 'close' if closing else 'open')

    def on_thrower(self, value, src=None):
        src = src or self.topic_source('/robot/thrower/angle')
        if self.frozen():
            return
        new = max(0.0, min(THROWER_MAX, float(value)))
        if abs(new - self.thrower) > 1e-3:
            self.thrower = new
            self.mech_used('thrower', src, new)

    def ui_grip(self, w):
        """キーの爪の操作: grip all <v> / grip <番号> <v> / grip next 0 (持っている場所を 1 つ開ける)."""
        values = list(self.grip)
        if w[1] == 'all':
            values = [float(w[2])] * SLOTS
        elif w[1] == 'next':
            slot = next((i for i in OPEN_ORDER if self.holding[i - 1] and self.grip[i - 1] > 0.5), None)
            if slot is None:
                self.last_action, self.last_ok = msg('match.grip.none_held'), False
                return
            values[slot - 1] = float(w[2])
        else:
            values[int(w[1]) - 1] = float(w[2])
        self.on_grip(values, 'keyboard')
        closed = [str(i + 1) for i, v in enumerate(self.grip) if v > 0.5]
        self.last_action, self.last_ok = msg('match.grip.state', closed=' '.join(closed) or '-'), True

    def on_ui(self, ui):
        """画面のキーの操作."""
        w = ui.data.split()
        try:
            self.handle_ui(w)
        except (ValueError, IndexError):
            self.get_logger().warning(render_en(msg('match.ui_bad', text=ui.data)))

    def handle_ui(self, w):
        if not w:
            return
        if w[0] == 'drive' and len(w) == 4:
            self.ui_cmd = tuple(max(-MAX_LINEAR, min(MAX_LINEAR, float(v))) for v in w[1:])
            self.ui_time = time.monotonic()
            if any(abs(v) > 1e-3 for v in self.ui_cmd):
                self.used('drive', 'keyboard')
        elif w[0] == 'arm' and len(w) == 3:
            self.on_arm(w[1], float(w[2]), 'keyboard')
        elif w[0] == 'grip' and len(w) == 3:
            self.ui_grip(w)
        elif w[0] == 'thrower' and len(w) == 2:
            self.on_thrower(float(w[1]), 'keyboard')
        elif w[0] == 'act' and len(w) == 2 and w[1] in self.actions:
            self.do_action(f'/robot/{w[1]}', self.actions[w[1]], 'keyboard')
        elif w[0] == 'button' and len(w) == 2:
            self.events.append((self.d.time, 'button', 'keyboard', int(w[1])))
            self.button_pub.publish(Int32(data=int(w[1])))
        elif w[0] == 'mode' and len(w) == 2 and w[1] in ('free', 'course', 'match'):
            self.mode, self.phase = w[1], 'ready'
            self.reset()
        elif w[0] == 'trial' and len(w) == 2:
            self.end_trial() if w[1] == 'off' else self.start_trial(w[1])
        elif w[0] == 'skip':
            self.skip_task()
        elif w[0] == 'demo' and len(w) == 2:
            if w[1] == 'stop':
                self.stop_demo()
            elif w[1] in DEMOS:
                self.start_demo(w[1])
        elif w[0] in ('reset', 'retry', 'start'):
            ok, m = {'reset': self.on_reset, 'retry': self.retry, 'start': self.start}[w[0]]()
            self.last_action, self.last_ok = m, ok

    def step(self):
        vx, vy, wz = self.cmd if time.monotonic() - self.cmd_time < CMD_TIMEOUT else (0.0, 0.0, 0.0)
        if time.monotonic() - self.ui_time < UI_TIMEOUT:
            vx, vy, wz = self.ui_cmd
        if self.frozen():
            vx, vy, wz = 0.0, 0.0, 0.0
        # 機体座標の速度をワールドの向きにする (アクチュエーターはワールドの x, y の速度を受ける)
        yaw = self.d.qpos[self.yaw_adr]
        # 回る指令が 0 の間は, 0 になったときの向きを保つ
        if abs(wz) < 1e-6:
            if self.yaw_hold is None:
                self.yaw_hold = yaw
            err = math.atan2(math.sin(self.yaw_hold - yaw), math.cos(self.yaw_hold - yaw))
            wz = max(-YAW_HOLD_MAX, min(YAW_HOLD_MAX, YAW_HOLD_GAIN * err))
        else:
            self.yaw_hold = None
        c, s = math.cos(yaw), math.sin(yaw)
        self.d.ctrl[self.act['robot_vx']] = c * vx - s * vy
        self.d.ctrl[self.act['robot_vy']] = s * vx + c * vy
        self.d.ctrl[self.act['robot_wz']] = wz
        # 実時間に追いつくまで進める. 1 回に進めるのは 0.05 秒分まで (それより重いときは遅れを受け入れる)
        behind = (time.monotonic() - self.t0) - self.d.time
        self.advance(min(int(behind / self.m.opt.timestep), 25))
        if behind > 0.5:
            self.t0 += behind - 0.05
        self.update_phase()

    def advance(self, n):
        dt = self.m.opt.timestep
        for _ in range(n):
            # リフトとアームの目標は決まった速さで近づける
            for key, speed in (('extend', EXTEND_SPEED), ('lift', LIFT_SPEED)):
                diff = self.target[key] - self.ctrl[key]
                self.ctrl[key] += max(-speed * dt, min(speed * dt, diff))
                self.d.ctrl[self.act[f'robot_{key}']] = self.ctrl[key]
            # 爪と投げる腕は目標をそのまま渡す (爪は挟む力の上限まで押す. 腕はトルクの上限で振る)
            for i in range(SLOTS):
                self.d.ctrl[self.jaw_act[i]] = self.grip[i] * JAW_TRAVEL
            self.d.ctrl[self.act['robot_thrower']] = self.thrower
            mujoco.mj_step(self.m, self.d)

    # ------------------------------------------------------------ service
    def service(self, name, fn):
        def handle(_req, res):
            src = self.service_source(name) if name.startswith('/robot/') else ''
            res.success, m = self.do_action(name, fn, src)
            res.message = render_en(m)
            return res
        return handle

    def do_action(self, name, fn, src):
        if self.frozen() and name.startswith('/robot/'):
            return False, self.frozen()
        ok, m = fn()
        if name.startswith('/robot/'):
            self.used('mech', src)
            self.events.append((self.d.time, name.split('/')[-1], src, ok))
            if src in SOURCES:
                m = msg('match.by', text=m, src=msg(f'match.src.{src}'))
        self.last_action, self.last_ok = m, ok
        self.get_logger().info(f'{name}: {render_en(m)}')
        return ok, m

    def on_reset(self):
        if self.mode == 'match':
            self.phase = 'ready'
        self.reset()
        return True, msg('match.reset')

    # ------------------------------------------------------------ 試合の進行
    def frozen(self):
        """ロボットを動かせないときはその理由 (msg の形). 動かせるときは None."""
        if self.mode == 'match' and self.phase == 'setting':
            return msg('match.frozen.setting')
        if self.mode == 'match' and self.phase == 'finished':
            return msg('match.frozen.finished')
        return self.stopped

    def start(self):
        self.mode = 'match'
        if self.phase == 'setting':
            self.phase, self.phase_t = 'match', self.d.time
            self.message = msg('match.notice.start')
            return True, msg('match.start.skip')
        self.reset()
        self.phase, self.phase_t = 'setting', self.d.time
        self.message = msg('match.notice.setting', sec=f'{SETTING_SEC:.0f}')
        return True, msg('match.start.setting', sec=f'{SETTING_SEC:.0f}')

    def update_phase(self):
        if self.mode != 'match':
            return
        t = self.d.time - self.phase_t
        if self.phase == 'setting' and t >= SETTING_SEC:
            self.phase, self.phase_t = 'match', self.d.time
            self.message = msg('match.notice.start')
        elif self.phase == 'match' and t >= MATCH_SEC:
            self.finish(False)

    def remaining(self):
        if self.phase == 'setting':
            return max(0.0, SETTING_SEC - (self.d.time - self.phase_t))
        if self.phase == 'match':
            return max(0.0, MATCH_SEC - (self.d.time - self.phase_t))
        return None

    def retry(self):
        if self.mode == 'match' and self.phase not in ('match', 'ready'):
            return False, msg('match.retry.not_now')
        # ロボットをスタートゾーンへ (4.2). 持っていたボトル (皿の上も) は最初の位置へ (4.6)
        for name in self.contacts()[3]:   # ロボットに触れているボトル
            qa, va = self.free_adr(name)
            self.d.qpos[qa:qa + 7] = self.m.qpos0[qa:qa + 7]
            self.d.qvel[va:va + 6] = 0
        for jid in range(self.m.njnt):
            name = self.m.joint(jid).name
            if name.startswith('robot'):
                self.d.qpos[self.m.jnt_qposadr[jid]] = START_YAW if name == 'robot_yaw' else 0.0
                self.d.qvel[self.m.jnt_dofadr[jid]] = 0.0
        self.target = {'extend': 0.0, 'lift': 0.0}
        self.ctrl = {'extend': 0.0, 'lift': 0.0}
        self.grip = [0.0] * SLOTS
        self.thrower = 0.0
        self.yaw_hold = None
        self.over_limit = False
        self.signal = False
        self.stopped = None
        mujoco.mj_forward(self.m, self.d)
        return True, msg('match.retry.done')

    def finish(self, declared):
        self.phase = 'finished'
        score, _ = self.score()
        t = self.d.time - self.phase_t
        self.result = {'score': score, 'declared': declared, 'time': round(t, 1)}
        best = self.best
        # お手本を動かした回と試しの間は, 自己ベストにしない
        better = not self.run['demo'] and not self.trial and (
            (declared and (not best.get('declared') or t < best.get('time', 1e9))) or
            (not best.get('declared') and score > best.get('score', -1e9)))
        if better:
            self.best = dict(self.result)
            self.save_json(BEST_PATH, self.best)
        key = 'match.notice.declared' if declared else 'match.notice.time_up'
        self.message = msg(key + ('_best' if better else ''), time=f'{t:.1f}', score=score)

    def load_json(self, path):
        try:
            with open(path) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def save_json(self, path, data):
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w') as f:
                json.dump(data, f, ensure_ascii=False)
        except OSError:
            pass

    # ------------------------------------------------------------ 判定
    def in_rect(self, zone, p, margin=0.0):
        (cx, cy), (hx, hy) = self.rect[zone]
        return abs(p[0] - cx) <= hx - margin and abs(p[1] - cy) <= hy - margin

    def grounded_in(self, name, zone, radius):
        """ボトルが zone の中に完全に接地しているか (立っていて, 底の円が全部 zone の中で, 持たれていない)."""
        if name in self.touching_robot:
            return False
        b = self.free[name]
        p = self.d.xpos[b]
        up = self.d.xmat[b].reshape(3, 3)[2, 2]
        return up > 0.98 and p[2] < 0.005 and self.in_rect(zone, p, radius)

    def robot_points(self):
        """ロボットの正射影の点 (台車の角と辺の中点, ハンドの角, 腕の中ほど)."""
        c = self.d.xpos[self.robot_id]
        y = self.robot_yaw()
        ux, uy = np.array([math.cos(y), math.sin(y)]), np.array([-math.sin(y), math.cos(y)])
        pts = [c[:2] + ux * a + uy * b for a in (-0.225, 0, 0.225) for b in (-0.225, 0, 0.225)]
        h = self.d.site_xpos[self.hand_site][:2]
        pts += [h + ux * a + uy * b for a in (-0.065, 0.065) for b in (-0.135, 0.135)]
        pts.append((c[:2] + ux * 0.225 + h) / 2)
        return pts

    def in_opponent_court(self, p):
        # 赤と青の境 (x = 0) より右で, 共通ゾーン (梯子の内側とレール) の外
        if p[0] <= 0.019:
            return False
        return not (p[0] <= 0.188 and -2.576 <= p[1] <= 3.462)

    def referee(self):
        if self.mode == 'match' and self.phase in ('setting', 'finished'):
            return
        pts = self.robot_points()
        if not self.got['A'] and any(self.in_rect(f'{self.side}_area2', p) for p in pts):
            self.got['A'] = True
        if not self.got['B']:
            top = self.dice_top()
            if top and top != self.dice0:
                self.got['B'] = True
        weeds_ok = all(self.grounded_in(w, f'{self.side}_weed', 0.041) for w in self.weeds)
        for name in self.sakura:
            zone = next((n for n in range(1, 13) if self.grounded_in(name, f'common_{n}', 0.034)), None)
            prev = self.placed.get(name)
            if zone is None:
                self.placed.pop(name, None)
                continue
            if prev and prev[0] == zone:
                continue
            # 置いたときに数えるかを決める (共通ゾーンの定義, 雑草ボトル, 満開の定義)
            valid_zones = {z for z, ok in self.placed.values() if ok}
            reason = None
            if not all(k in valid_zones for k in range(1, zone)):
                reason = msg('match.reason.order', below=zone - 1)
            elif not weeds_ok:
                reason = msg('match.reason.weed')
            elif zone == 12 and len(valid_zones) < 5:
                reason = msg('match.reason.early')
            self.placed[name] = (zone, reason is None)
            self.events.append((self.d.time, 'place', self.last_src.get('grip', ''), True))
            self.message = msg('match.notice.placed_skip', zone=zone, reason=reason) if reason else msg('match.notice.placed', zone=zone)
        zones = {z for z, ok in self.placed.values() if ok}
        if len(zones) >= 5:
            self.got['E'] = True
        if 12 in zones and self.got['E']:
            self.got['F'] = True
        if self.signal and 12 in zones and not self.declared:
            self.declared = True
            if self.mode == 'match' and self.phase == 'match':
                self.finish(True)
            else:
                self.message = msg('match.notice.declared_free', time=f'{self.d.time - self.run["t0"]:.1f}')
        if not self.stopped and any(self.in_opponent_court(p) for p in pts):
            if self.mode == 'match' and self.phase == 'match':
                self.stopped = msg('match.notice.opponent_stop')
                self.message = self.stopped
            elif self.mode == 'course':
                self.message = msg('match.notice.opponent')
        if self.mode == 'course':
            self.check_course()

    # ------------------------------------------------------------ 練習の課題
    def course_tasks(self):
        return [(lv, t) for lv, tasks in COURSE for t in tasks]

    def current_task(self):
        return next((t for _, t in self.course_tasks() if t not in self.course), None)

    def after_button(self, n, kind, src='player', ok=True):
        """ボタン n を押してから BUTTON_WINDOW 秒の間に, src が kind をしたか."""
        presses = [t for t, k, s_, v in self.events if k == 'button' and v == n]
        return any(k == kind and s_ == src and (v is ok if isinstance(ok, bool) else v >= ok) and
                   any(0 <= t - tp <= BUTTON_WINDOW for tp in presses)
                   for t, k, s_, v in self.events)

    def only_player(self, kinds):
        """kinds (drive / mech) の操作が, この回は全部自分のノードだったか. ダメなら理由 (msg の形), よければ None."""
        for kind in (k for k in kinds if k in ('drive', 'mech')):
            other = self.run[kind] - {'player'}
            if other:
                who = msg(f'match.src.{other.pop()}') if len(other) == 1 else msg('match.src.both')
                return msg(f'match.note.other_{kind}', who=who)
            if not self.run[kind]:
                return msg(f'match.note.none_{kind}')
        if 'auto' in kinds and any(k == 'button' for _, k, _, _ in self.events):
            return msg('match.note.button')
        return None

    def check_course(self):
        task = self.current_task()
        if task is None:
            return
        if self.run['demo']:
            self.course_note = msg('match.note.demo')
            return
        zones = {z for z, ok in self.placed.values() if ok}
        carrying = any(n.startswith(f'{self.side}_sakura') for n in self.carried)
        need, note = False, None
        if task.startswith('m_') and 'player' in self.run['drive'] | self.run['mech']:
            # 手動の課題はキー (と CLI) で済ませる. 自分のノードで動かした回は数えない
            self.course_note = msg('match.note.manual_node')
            return
        if task == 'm_exit':
            need = self.got['A']
        elif task == 'm_dice':
            need = self.dice_top() == 5
        elif task == 'm_grab':
            need = carrying
        elif task == 'm_place':
            need = 1 in zones
        elif task == 'm_half':
            need = self.got['E']
        elif task == 'm_bloom':
            need = self.declared
        elif task == 's_button':
            need = self.after_button(1, 'lift', ok=0.03)
            if not need and any(k == 'lift' and s_ != 'player' for _, k, s_, _ in self.events):
                note = msg('match.note.lift_other')
        elif task == 's_grab':
            need = carrying and self.after_button(2, 'grab')
        elif task == 's_place':
            need = bool(zones) and self.after_button(3, 'place')
        elif task == 's_dice':
            need = self.after_button(4, 'dice')
        elif task == 's_bloom':
            need = self.declared
            note = self.only_player(['mech']) if need else None
            need = need and not note
        elif task in ('a_exit', 'a_dice', 'a_place', 'a_bloom'):
            need = {'a_exit': self.got['A'], 'a_dice': self.dice_top() == 5, 'a_place': 1 in zones,
                    'a_bloom': self.declared and self.d.time - self.run['t0'] <= MATCH_SEC}[task]
            kinds = ['drive', 'mech', 'auto'] if task != 'a_exit' else ['drive', 'auto']
            note = self.only_player(kinds) if need else None
            need = need and not note
        self.course_note = note
        if need:
            self.course[task] = time.strftime('%Y-%m-%d %H:%M')
            if not self.trial:
                self.save_json(COURSE_PATH, self.course)
            self.message = msg('match.notice.task_done', task=msg(f'match.task.{task}'))
            self.get_logger().info(render_en(self.message))

    # ------------------------------------------------------------ 試しとお手本
    def start_trial(self, task):
        """練習の課題 task から始める. それより前の課題は済みにし, 進み具合は保存しない."""
        ids = [t for _, t in self.course_tasks()]
        if task not in ids:
            return
        self.trial = True
        self.course = {t: 'trial' for t in ids[:ids.index(task)]}
        self.mode, self.phase = 'course', 'ready'
        self.reset()
        self.message = msg('match.notice.trial', task=msg(f'match.task.{task}'))

    def end_trial(self):
        self.trial = False
        self.course = self.load_json(COURSE_PATH)
        self.reset()
        self.message = msg('match.notice.trial_end')

    def skip_task(self):
        task = self.current_task()
        if not self.trial:
            self.message = msg('match.notice.skip_trial_only')
        elif task:
            self.course[task] = 'skip'
            self.message = msg('match.notice.task_done', task=msg(f'match.task.{task}'))

    def start_demo(self, kind):
        """お手本を動かす. 解答例は最初の位置から動く前提なので, 先に最初の位置に戻す."""
        self.stop_demo(quiet=True)
        try:
            get_package_prefix('publish_or_perish_answers')
        except PackageNotFoundError:
            self.message = msg('match.notice.demo_missing')
            return
        if self.mode == 'match':
            self.phase = 'ready'
        self.reset()
        exe = DEMOS[kind]
        cmd = ['ros2', 'run', 'publish_or_perish_answers', exe, '--ros-args', '-r', f'__node:=demo_{exe}']
        os.makedirs(os.path.dirname(DEMO_LOG), exist_ok=True)
        with open(DEMO_LOG, 'a') as out:
            # 自分のプロセスグループにして, ros2 run の子までまとめて止められるようにする
            self.demo = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        self.demo_kind = kind
        self.run['demo'] = True
        self.message = msg('match.notice.demo_start', cmd=' '.join(cmd))
        self.get_logger().info(render_en(self.message))

    def stop_demo(self, quiet=False):
        if self.demo is None:
            return
        p, self.demo = self.demo, None
        try:
            os.killpg(p.pid, signal.SIGINT)
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
        except ProcessLookupError:
            pass
        if not quiet:
            self.message = msg('match.notice.demo_stop')

    def course_status(self):
        cur = self.current_task()
        levels = [{'id': lv, 'tasks': [{'id': t, 'done': t in self.course} for t in tasks]} for lv, tasks in COURSE]
        # run は, この回に台車と機構を動かした送り手 (keyboard / cli / player)
        return {'levels': levels, 'current': cur, 'note': self.course_note, 'trial': self.trial,
                'run': {k: sorted(self.run[k]) for k in ('drive', 'mech')},
                'elapsed': round(self.d.time - self.run['t0'], 1)}

    def score(self):
        valid = sum(1 for _, ok in self.placed.values() if ok)
        down = sum(1 for w in self.weeds if not self.grounded_in(w, f'{self.side}_weed', 0.041))
        items = {'A': POINTS['A'] * self.got['A'], 'B': POINTS['B'] * self.got['B'], 'C': POINTS['C'] * valid,
                 'D': POINTS['D'] * down, 'E': POINTS['E'] * self.got['E'], 'F': POINTS['F'] * self.got['F']}
        detail = {k: {'points': v} for k, v in items.items()}
        detail['C']['count'] = valid
        detail['D']['count'] = down
        return sum(items.values()), detail

    def toggle_signal(self):
        self.signal = not self.signal
        return True, msg('match.signal.on' if self.signal else 'match.signal.off')

    # ------------------------------------------------------------ 出力
    def publish(self):
        if self.demo is not None and self.demo.poll() is not None:
            self.demo = None   # お手本が自分で終わった (match_auto は全部やると終わる)
            self.message = msg('match.notice.demo_end')
        # スライドの qpos は body の初期位置からのずれなので, 位置は xpos から取る
        rp = self.d.xpos[self.robot_id]
        w, _, _, z = yaw_quat(self.robot_yaw())
        self.pose_pub.publish(Pose(position=Point(x=float(rp[0]), y=float(rp[1])), orientation=Quaternion(z=float(z), w=float(w))))
        self.update_contacts()
        grip_now = [round(float(self.d.qpos[a]) / JAW_TRAVEL, 3) for a in self.jaw_adr]
        in_range = self.in_range()
        thr_now = float(self.d.qpos[self.thr_adr])
        status = {'extend': round(float(self.d.qpos[self.ext_adr]), 3), 'lift': round(float(self.d.qpos[self.lift_adr]), 3),
                  'grip': [round(v, 2) for v in self.grip], 'grip_now': grip_now, 'holding': self.holding, 'in_range': in_range,
                  'thrower': round(self.thrower, 3), 'thrower_now': round(thr_now, 3), 'in_cup': self.in_cup,
                  'carried': self.carried, 'dice': self.dice_top(), 'signal': self.signal,
                  # last_action は英語の文 (ros2 topic echo で読む人向け). 画面は action (キーと値) を訳す
                  'last_action': render_en(self.last_action) if self.last_action else '', 'action': self.last_action,
                  'action_ok': self.last_ok}
        self.status_pub.publish(String(data=json.dumps(status, ensure_ascii=False)))
        self.now_pub['extend'].publish(Float64(data=float(self.d.qpos[self.ext_adr])))
        self.now_pub['lift'].publish(Float64(data=float(self.d.qpos[self.lift_adr])))
        self.carrying_pub.publish(Int32(data=len(self.carried)))
        self.grip_now_pub.publish(Float64MultiArray(data=[float(v) for v in grip_now]))
        self.holding_pub.publish(Int32MultiArray(data=self.holding))
        self.in_range_pub.publish(Int32MultiArray(data=in_range))
        self.thrower_now_pub.publish(Float64(data=thr_now))
        self.dice_pub.publish(Int32(data=int(status['dice'])))
        self.referee()
        total, items = self.score()
        rem = self.remaining()
        match = {'mode': self.mode, 'phase': self.phase, 'remaining': None if rem is None else round(rem, 1), 'score': total, 'items': items,
                 'stopped': self.stopped, 'message': self.message, 'result': self.result, 'best': self.best,
                 'placed': {n: {'zone': z, 'counted': ok} for n, (z, ok) in self.placed.items()},
                 'course': self.course_status() if self.mode == 'course' else None,
                 'demo': self.demo_kind if self.demo is not None else None, 'demo_run': self.run['demo'], 'trial': self.trial}
        self.match_pub.publish(String(data=json.dumps(match, ensure_ascii=False)))
        bodies = {self.m.body(b).name: [round(float(v), 4) for v in (*self.d.xpos[b], *self.d.xquat[b])] for b in self.moving}
        self.state_pub.publish(String(data=json.dumps({'t': round(self.d.time, 3), 'bodies': bodies, 'robot': status, 'match': match},
                                                      separators=(',', ':'), ensure_ascii=False)))


def main():
    rclpy.init()
    node = MatchSim()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass   # Ctrl+C (launch を止めたとき). rclpy が先に終わっているので, ノードは消さずに抜ける
    finally:
        node.stop_demo(quiet=True)   # お手本のプロセスを残さない
    rclpy.try_shutdown()


if __name__ == '__main__':
    main()
