#!/usr/bin/env python3
"""戦車ゲームのシミュレーター. 上から見た盤の上で, 自分の戦車と敵の戦車が撃ち合う.

  ros2 run publish_or_perish tank_sim.py

盤: 横 20 x 縦 14 マス (1 マス 0.4 m, 8.0 x 5.6 m). 原点は左下の角, x 右, y 奥. 向きは x 軸から左回り [rad].
  石垣     壊れない. 弾は跳ね返る
  干し草   弾は跳ね返る. 地雷の爆発で壊れる
戦車は 1 発で壊れる. 弾は壁で跳ね返り (回数は戦車の種類で決まる), 跳ね返った自分の弾にも当たる. 弾同士は当たると両方消える.
地雷は 10 秒たつか, 相手の戦車が近づくと爆発する. 爆発は半径 0.6 m の戦車・弾・干し草・地雷を壊す.
敵を全部倒すとステージクリア. 5 面. 残機 3 (やられると同じ面を最初から).
自分がやられたのと同じ瞬間に最後の敵も倒れたら, クリアにする (残機は減らない).

モードは 2 つ. 画面の上の帯で切り替える.
  自由に遊ぶ  5 面を順に遊ぶ.
  練習        課題 (COURSE) を上から順に済ませる. 課題ごとに専用の盤 (PRACTICE) があり, 敵は弱い.
              残機は減らず, やられると同じ盤をやり直す. 進み具合は ~/.publish_or_perish/tank_course.json.
              段階は 手動 (キーとマウス) → CLI → 半自動 (走るのはキー, 砲塔と撃つのは自分のノード) → 自動 (全部自分のノード).

自分のノードから使うもの
  /tank/cmd_vel      geometry_msgs/msg/Twist      受ける  走る速さ linear.x [m/s] (前が正, ±0.9) と回る速さ angular.z [rad/s] (左回りが正, ±3.0). 0.5 秒途切れると止まる
  /tank/turret       std_msgs/msg/Float64         受ける  砲塔を向ける向き (盤の座標の角度 [rad]). 4 rad/s で近づく
  /tank/turret_now   std_msgs/msg/Float64         出す    今の砲塔の向き [rad]
  /tank/pose         geometry_msgs/msg/Pose       出す    自分の戦車の位置 [m] と車体の向き (z 軸まわりのクォータニオン)
  /tank/enemies      geometry_msgs/msg/PoseArray  出す    残っている敵の位置と車体の向き
  /tank/bullets      geometry_msgs/msg/PoseArray  出す    飛んでいる弾の位置と進む向き (自分の弾も入る)
  /tank/status       std_msgs/msg/String          出す    面・残機・段階のまとめ (JSON)
  /tank/goal         geometry_msgs/msg/Point      出す    旗の位置 [m] (旗のある練習の盤だけ)
  service (std_srvs/srv/Trigger. 結果は response の message に英語で返す. 文は訳の表 share/publish_or_perish/i18n/en.json)
    /tank/fire   砲塔の向きに弾を撃つ. 出ている弾は 5 発まで
    /tank/mine   今いる所に地雷を置く. 置けるのは 2 個まで

画面とのやりとり (自分のノードからは使わない)
  /tank/ui     std_msgs/msg/String  受ける  キーの操作 ("drive v w", "aim 角度", "fire", "mine", "reset", "stage 番号",
                                           "mode free|course", "trial 課題|off", "skip", "demo semi|auto|stop")
  /tank/state  std_msgs/msg/String  出す    盤・戦車・弾・地雷の状態 (JSON). 文言はキーと値 (訳の表の tank.*) で送り, 画面が訳す
キーの操作は /tank/ui で受けるので, 「キー」と「CLI (ros2 topic pub など)」と「自分のノード」を分けて数えられる.
"""
import json
import math
import os
import random
import signal
import subprocess
import time
from collections import deque

import rclpy
from ament_index_python.packages import PackageNotFoundError, get_package_prefix, get_package_share_directory
from geometry_msgs.msg import Point, Pose, PoseArray, Quaternion, Twist
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import Float64, String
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


CELL = 0.4               # 1 マス [m]
COLS, ROWS = 20, 14
DT = 1.0 / 60.0          # 1 ステップ [s]
TANK_R = 0.17            # 戦車の当たりの半径 [m]
BULLET_R = 0.04
MUZZLE = 0.3             # 砲塔の中心から砲口まで [m]
MINE_FUSE = 10.0         # 地雷が自然に爆発するまで [s]
MINE_TRIGGER = 0.45      # 相手の戦車がこの距離に来ると爆発する [m]
MINE_DELAY = 0.4         # 近づかれてから爆発するまで [s]
BLAST_R = 0.6            # 爆発の半径 [m]
SAFE_AFTER_FIRE = 0.12   # 撃った直後, 自分の弾に当たらない時間 [s]
CMD_TIMEOUT = 0.5        # /tank/cmd_vel が途切れたら止める [s]
UI_TIMEOUT = 0.3         # キーの走行指令が途切れたら止める [s]
TURRET_RATE = 4.0        # 自分の砲塔が回る速さ [rad/s]
LIVES = 3
INTRO_SEC, CLEAR_SEC, DEAD_SEC = 2.0, 2.5, 2.0

PLAYER = {'speed': 0.9, 'turn': 3.0, 'bullet': 2.0, 'bounces': 1, 'max_bullets': 5, 'cooldown': 0.15, 'max_mines': 2}
# 敵の種類. 名前と説明は訳の表の tank.kind.<種類>. 画面の色は tank/main.ts の KIND_COLOR
#   speed 走る速さ [m/s] (0 は動かない) / rate 砲塔の回る速さ [rad/s] / bullet 弾の速さ [m/s] / bounces 跳ね返る回数
#   max_bullets 同時に出せる弾 / cooldown 次に撃てるまで [s] / mine_every 地雷を置く間隔 [s] (0 は置かない)
#   error 狙いのずれの最大 [rad] (撃つたびに選び直す. 遠いほど外れやすい)
ENEMY = {
    'turret': {'speed': 0.0, 'rate': 1.2, 'bullet': 1.6, 'bounces': 1, 'max_bullets': 1, 'cooldown': 2.0, 'mine_every': 0, 'error': 0.12},
    'patrol': {'speed': 0.45, 'rate': 1.6, 'bullet': 1.6, 'bounces': 1, 'max_bullets': 1, 'cooldown': 1.6, 'mine_every': 0, 'error': 0.10},
    'ricochet': {'speed': 0.35, 'rate': 1.4, 'bullet': 1.7, 'bounces': 2, 'max_bullets': 1, 'cooldown': 2.0, 'mine_every': 0, 'error': 0.05},
    'miner': {'speed': 0.75, 'rate': 2.0, 'bullet': 1.6, 'bounces': 1, 'max_bullets': 1, 'cooldown': 2.5, 'mine_every': 5.0, 'error': 0.12},
    'fast': {'speed': 0.55, 'rate': 2.2, 'bullet': 3.2, 'bounces': 0, 'max_bullets': 2, 'cooldown': 1.2, 'mine_every': 0, 'error': 0.04},
    # 練習用の弱い敵. passive は砲塔を動かさず撃たない
    'dummy': {'speed': 0.0, 'rate': 0.0, 'bullet': 0.0, 'bounces': 0, 'max_bullets': 0, 'cooldown': 99.0, 'mine_every': 0, 'error': 0.0,
              'passive': True},
    'walker': {'speed': 0.35, 'rate': 0.0, 'bullet': 0.0, 'bounces': 0, 'max_bullets': 0, 'cooldown': 99.0, 'mine_every': 0, 'error': 0.0,
               'passive': True},
    'rookie': {'speed': 0.0, 'rate': 0.8, 'bullet': 1.0, 'bounces': 0, 'max_bullets': 1, 'cooldown': 3.0, 'mine_every': 0, 'error': 0.12},
    'scout': {'speed': 0.3, 'rate': 0.8, 'bullet': 1.0, 'bounces': 0, 'max_bullets': 1, 'cooldown': 3.5, 'mine_every': 0, 'error': 0.15},
}
KIND_OF = {'A': 'turret', 'B': 'patrol', 'C': 'ricochet', 'D': 'miner', 'E': 'fast',
           'T': 'dummy', 'W': 'walker', 'R': 'rookie', 'S': 'scout'}

# ステージ. 上の行が奥 (y が大きい). # 石垣 / h 干し草 / P 自分 / A〜E 敵 (KIND_OF). 題は訳の表の tank.stage.<番号>
STAGES = [
    [
        '####################',
        '#..................#',
        '#..................#',
        '#.......##.........#',
        '#.......##.........#',
        '#..................#',
        '#.P.........h....A.#',
        '#...........h......#',
        '#..................#',
        '#.......##.........#',
        '#.......##.........#',
        '#..................#',
        '#..................#',
        '####################',
    ],
    [
        '####################',
        '#..................#',
        '#.....hhh....B.....#',
        '#..................#',
        '#...####....####...#',
        '#..................#',
        '#.P......##.....A..#',
        '#........##........#',
        '#..................#',
        '#...####....####...#',
        '#..................#',
        '#.....hhh....B.....#',
        '#..................#',
        '####################',
    ],
    [
        '####################',
        '#.........#........#',
        '#.........#....C...#',
        '#..####...#........#',
        '#.........#..###...#',
        '#.........h........#',
        '#.P.......h.....A..#',
        '#.........h........#',
        '#.........#..###...#',
        '#..####...#........#',
        '#.........#....C...#',
        '#.........#........#',
        '#..................#',
        '####################',
    ],
    [
        '####################',
        '#..................#',
        '#..hh..hh..hh..hh..#',
        '#..hh..hh..hh..hh.D#',
        '#..................#',
        '#.hhhh.######.hhhh.#',
        '#.P.............B..#',
        '#.hhhh.######.hhhh.#',
        '#..................#',
        '#..hh..hh..hh..hh.D#',
        '#..hh..hh..hh..hh..#',
        '#..................#',
        '#..................#',
        '####################',
    ],
    [
        '####################',
        '#.....#......#.....#',
        '#.....#..E...#..A..#',
        '#..h..#......#..h..#',
        '#..h.....##.....h..#',
        '#........##........#',
        '#.P..hh..C...hh..D.#',
        '#........##........#',
        '#..h.....##.....h..#',
        '#..h..#......#..h..#',
        '#.....#..E...#.....#',
        '#.....#......#.....#',
        '#..................#',
        '####################',
    ],
]
for _i, _s in enumerate(STAGES):
    assert len(_s) == ROWS and all(len(r) == COLS for r in _s), f'stage {_i + 1}'

# 練習の課題. 段階ごとに順番に済ませる. 説明は web/public/guide/<言語>/<id>.md,
# 段階の名前は訳の表の tank.level.<段階>, 課題の題は tank.task.<id>
COURSE = [
    ('manual', ['tm_move', 'tm_shoot', 'tm_bounce']),
    ('cli', ['tc_pose', 'tc_turret', 'tc_fire']),
    ('semi', ['ts_aim', 'ts_fire', 'ts_battle']),
    ('auto', ['ta_dodge', 'ta_goal', 'ta_clear']),
]
LEVEL_OF = {t: lv for lv, tasks in COURSE for t in tasks}
# 練習の盤 (課題ごと). 記号は STAGES と同じに, G (旗) を足した. 敵は T 的 / W 歩く的 / R 新兵 / S 斥候 (KIND_OF)
# no_fire: この盤では撃てない (向けるだけ・よけるだけの課題)
_EMPTY = ['#' * COLS] + ['#' + '.' * (COLS - 2) + '#' for _ in range(ROWS - 2)] + ['#' * COLS]


def _put(rows, marks):
    rows = [list(r) for r in rows]
    for ch, c, r in marks:
        rows[r][c] = ch
    return [''.join(r) for r in rows]


PRACTICE = {
    'tm_move': {'map': _put(_EMPTY, [('P', 3, 6)])},
    'tm_shoot': {'map': _put(_EMPTY, [('P', 3, 6), ('T', 12, 6)])},
    'tm_bounce': {'map': _put(_EMPTY, [('P', 3, 6), ('T', 15, 6)] + [('#', 10, r) for r in range(3, 11)])},
    'tc_pose': {'map': _put(_EMPTY, [('P', 3, 6)])},
    'tc_turret': {'map': _put(_EMPTY, [('P', 9, 10), ('T', 9, 3)])},
    'tc_fire': {'map': _put(_EMPTY, [('P', 2, 10), ('T', 13, 4)])},
    'ts_aim': {'map': _put(_EMPTY, [('P', 3, 6), ('W', 15, 3), ('W', 16, 10)]), 'no_fire': True},
    'ts_fire': {'map': _put(_EMPTY, [('P', 3, 6), ('T', 14, 3), ('T', 15, 10)])},
    'ts_battle': {'map': _put(_EMPTY, [('P', 3, 6), ('R', 16, 6), ('S', 14, 2), ('h', 9, 9), ('h', 9, 10)])},
    'ta_dodge': {'map': _put(_EMPTY, [('P', 3, 6), ('R', 17, 6)]), 'no_fire': True},
    'ta_goal': {'map': _put(_EMPTY, [('P', 3, 10), ('G', 15, 2)])},
    'ta_clear': {'map': _put(_EMPTY, [('P', 3, 6), ('R', 16, 3), ('S', 15, 10)])},
}
assert set(PRACTICE) == set(LEVEL_OF)
MOVE_NEED = 2.0          # tm_move: キーで走る距離 [m]
TRACK_NEED = 2.0         # ts_aim: 一番近い敵を向いている時間 [s]
TRACK_TOL = 0.1          # ts_aim: 向いているとみなすずれ [rad]
TURRET_TOL = 0.03        # tc_turret: 的を向いているとみなすずれ [rad]
SURVIVE_NEED = 20.0      # ta_dodge: 生き残る時間 [s]
GOAL_R = 0.3             # ta_goal: 旗に着いたとみなす距離 [m]
COURSE_PATH = os.path.expanduser('~/.publish_or_perish/tank_course.json')
# お手本: 種類 -> 解答例の実行ファイル
DEMOS = {'semi': 'tank_semi', 'auto': 'tank_auto'}
DEMO_LOG = os.path.expanduser('~/.publish_or_perish/demo.log')

# 判定で「自分のノード」に数えないノード (画面の中継, ツール, このシミュレーター). demo_ はお手本 (画面から起動した解答例)
TOOL_PREFIXES = ('tank_sim', 'rosbridge', 'rosapi', 'rviz', 'rqt', 'rosbag2', 'launch_ros_', 'transform_listener_impl', '_ros2cli_daemon',
                 'demo_')
SOURCES = ('keyboard', 'cli', 'player')   # 送り手の名前は訳の表の tank.src.<送り手>


def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def approach(cur, target, step):
    d = wrap(target - cur)
    return wrap(cur + max(-step, min(step, d)))


def cell_center(c, r):
    return ((c + 0.5) * CELL, (ROWS - 1 - r + 0.5) * CELL)


def cell_of(x, y):
    return int(x // CELL), ROWS - 1 - int(y // CELL)


class Tank:
    def __init__(self, tid, kind, x, y, yaw):
        self.id, self.kind = tid, kind
        self.x, self.y, self.yaw, self.turret = x, y, yaw, yaw
        self.alive = True
        self.spec = PLAYER if kind == 'player' else ENEMY[kind]
        # 敵は面が始まってすぐには撃たない (1.5〜3 秒は弾を込めている)
        self.cool = 0.0 if kind == 'player' else random.uniform(1.5, 3.0)
        self.turret_target = yaw
        # 敵の動き
        self.path = deque()
        self.wait = random.uniform(0.3, 1.2)
        self.mine_t = random.uniform(1.0, 3.0)
        self.scan_dir = random.choice((-1, 1))
        self.search_t = 0.0
        self.locked = False
        self.err = 0.0           # 今の狙いのずれ [rad]


class TankSim(Node):
    def __init__(self):
        super().__init__('tank_sim')
        self.rng = random.Random(1)
        self.stage = 0
        self.lives = LIVES
        self.kills = 0
        self.phase = 'intro'      # intro (題を出す) / play / cleared / dead / gameover / complete
        self.phase_t = 0.0
        self.t = 0.0
        self.message = None
        self.cmd = (0.0, 0.0)
        self.cmd_time = -1e9
        self.ui_cmd = (0.0, 0.0)
        self.ui_time = -1e9
        self.src_cache = {}
        self.run = {'drive': set(), 'turret': set(), 'fire': set()}
        self.last_action, self.last_ok = None, True
        self.mode = 'free'        # free (自由に遊ぶ) / course (練習)
        self.task = None          # 練習で今の盤の課題
        self.course = self.load_json(COURSE_PATH)   # 済んだ課題の id -> 済んだ日時
        self.trial = False        # 試し (課題を選んで始めた. 進み具合を保存しない)
        self.demo = None          # 動かしているお手本 (subprocess.Popen)
        self.demo_kind = ''
        self.course_note = None   # 今の課題が済まない理由か, 進み具合 (msg の形)
        self.cli_echo_t = 0.0     # /tank/pose の受け手を最後に調べた時刻
        self.load_stage(0)

        self.create_subscription(Twist, '/tank/cmd_vel', self.on_cmd, 10)
        self.create_subscription(Float64, '/tank/turret', self.on_turret, 10)
        self.create_subscription(String, '/tank/ui', self.on_ui, 50)
        self.create_service(Trigger, '/tank/fire', self.service('/tank/fire', self.fire))
        self.create_service(Trigger, '/tank/mine', self.service('/tank/mine', self.mine))
        self.pose_pub = self.create_publisher(Pose, '/tank/pose', 10)
        self.turret_pub = self.create_publisher(Float64, '/tank/turret_now', 10)
        self.enemies_pub = self.create_publisher(PoseArray, '/tank/enemies', 10)
        self.bullets_pub = self.create_publisher(PoseArray, '/tank/bullets', 10)
        self.status_pub = self.create_publisher(String, '/tank/status', 10)
        self.goal_pub = self.create_publisher(Point, '/tank/goal', 10)
        self.state_pub = self.create_publisher(String, '/tank/state', 10)
        self.wall_t = time.monotonic()
        self.create_timer(DT, self.tick)
        self.create_timer(1.0 / 30.0, self.publish)
        self.get_logger().info(render_en(msg('tank.loaded', stages=len(STAGES))))

    # ------------------------------------------------------------ 盤
    def load_stage(self, n):
        """自由に遊ぶの n 面 (0 から)."""
        self.stage = n
        self.task = None
        self.load_map(STAGES[n])

    def load_practice(self, task):
        """練習の課題 task の盤."""
        self.task = task
        self.load_map(PRACTICE[task]['map'])

    def load_map(self, rows):
        self.grid = [list(r) for r in rows]
        self.tanks = []
        self.goal = None
        for r, row in enumerate(self.grid):
            for c, ch in enumerate(row):
                if ch == 'P' or ch in KIND_OF:
                    x, y = cell_center(c, r)
                    kind = 'player' if ch == 'P' else KIND_OF[ch]
                    # 自分は右 (敵の方), 敵は左を向いて始める
                    self.tanks.append(Tank(len(self.tanks), kind, x, y, 0.0 if ch == 'P' else math.pi))
                    self.grid[r][c] = '.'
                elif ch == 'G':
                    self.goal = cell_center(c, r)
                    self.grid[r][c] = '.'
        self.player = next(t for t in self.tanks if t.kind == 'player')
        self.had_enemies = len(self.tanks) > 1
        # この盤での記録 (練習の判定に使う)
        self.moved = 0.0          # 走った距離 [m]
        self.track_t = 0.0        # 一番近い敵を向いていた時間 [s]
        self.play_t = 0.0         # 遊んでいる (play の) 時間 [s]
        self.kill_log = []        # 自分が倒した敵: {'kind', 'src' (撃った送り手), 'bounced' (跳ね返った弾か)}
        self.cli_echo = False     # CLI が /tank/pose を受けた
        self.run_demo = self.demo is not None   # この盤でお手本を動かした (数えない)
        self.bullets = []      # dict: x y vx vy bounces owner age
        self.mines = []        # dict: x y owner t trig
        self.blasts = []       # [x, y, 経過]
        self.map_v = getattr(self, 'map_v', 0) + 1
        self.round = getattr(self, 'round', 0) + 1   # 面を読み込んだ回数 (画面が戦車を作り直す目印)
        self.phase, self.phase_t = 'intro', 0.0
        self.run = {'drive': set(), 'turret': set(), 'fire': set()}
        self.last_action, self.last_ok = None, True

    def solid(self, c, r):
        if c < 0 or r < 0 or c >= COLS or r >= ROWS:
            return True
        return self.grid[r][c] in '#h'

    def solid_at(self, x, y):
        return self.solid(*cell_of(x, y))

    def trace(self, x, y, dx, dy, max_d):
        """(x, y) から (dx, dy) の向きに max_d 進む間に, 最初に当たる壁までの距離と面の法線. 当たらなければ None."""
        c, r = cell_of(x, y)
        gy = y  # 行は y が大きいほど小さい
        step_c = 1 if dx > 0 else -1
        step_r = -1 if dy > 0 else 1
        inf = float('inf')
        next_x = (c + (1 if dx > 0 else 0)) * CELL
        row_bottom = (ROWS - 1 - r) * CELL
        next_y = row_bottom + (CELL if dy > 0 else 0)
        t_max_x = (next_x - x) / dx if abs(dx) > 1e-12 else inf
        t_max_y = (next_y - gy) / dy if abs(dy) > 1e-12 else inf
        t_dx = CELL / abs(dx) if abs(dx) > 1e-12 else inf
        t_dy = CELL / abs(dy) if abs(dy) > 1e-12 else inf
        while True:
            if t_max_x < t_max_y:
                t = t_max_x
                if t > max_d:
                    return None
                c += step_c
                t_max_x += t_dx
                if self.solid(c, r):
                    return t, (-step_c, 0)
            else:
                t = t_max_y
                if t > max_d:
                    return None
                r += step_r
                t_max_y += t_dy
                if self.solid(c, r):
                    return t, (0, 1 if step_r > 0 else -1)

    def path_of(self, x, y, ang, bounces, length=12.0):
        """弾の通り道 (折れ線の点の列). 跳ね返りを bounces 回まで."""
        pts = [(x, y)]
        dx, dy = math.cos(ang), math.sin(ang)
        left = length
        for _ in range(bounces + 1):
            hit = self.trace(x, y, dx, dy, left)
            if hit is None:
                pts.append((x + dx * left, y + dy * left))
                break
            d, (nx, ny) = hit
            x, y = x + dx * d, y + dy * d
            pts.append((x, y))
            left -= d
            if nx:
                dx = -dx
            if ny:
                dy = -dy
            x, y = x + dx * 1e-6, y + dy * 1e-6
        return pts

    # ------------------------------------------------------------ 誰が動かしたか (大会モードと同じ考え)
    def classify(self, names):
        cli = any(n.startswith('_ros2cli_') and not n.startswith('_ros2cli_daemon') for n in names)
        player = any(not n.startswith('_ros2cli_') and not n.startswith(TOOL_PREFIXES) for n in names)
        return 'player' if player and not cli else 'cli' if cli and not player else 'mixed' if cli and player else ''

    def topic_source(self, topic):
        now = time.monotonic()
        hit = self.src_cache.get(topic)
        if hit and now - hit[0] < 0.5:
            return hit[1]
        src = self.classify([e.node_name for e in self.get_publishers_info_by_topic(topic)])
        self.src_cache[topic] = (now, src)
        return src

    def service_source(self, service):
        names = []
        for name, ns in self.get_node_names_and_namespaces():
            try:
                if any(s == service for s, _ in self.get_client_names_and_types_by_node(name, ns)):
                    names.append(name)
            except Exception:
                continue
        return self.classify(names)

    def used(self, kind, src):
        for s_ in ('cli', 'player') if src == 'mixed' else (src,):
            if s_:
                self.run[kind].add(s_)

    # ------------------------------------------------------------ 受ける
    def on_cmd(self, twist):
        s = PLAYER
        self.cmd = (max(-s['speed'], min(s['speed'], twist.linear.x)), max(-s['turn'], min(s['turn'], twist.angular.z)))
        self.cmd_time = time.monotonic()
        if any(abs(v) > 1e-3 for v in self.cmd):
            self.used('drive', self.topic_source('/tank/cmd_vel'))

    def on_turret(self, m):
        if math.isfinite(m.data):
            self.player.turret_target = wrap(m.data)
            self.used('turret', self.topic_source('/tank/turret'))

    def on_ui(self, ui):
        w = ui.data.split()
        try:
            self.handle_ui(w)
        except (ValueError, IndexError):
            self.get_logger().warning(render_en(msg('tank.ui_bad', text=ui.data)))

    def handle_ui(self, w):
        if not w:
            return
        if w[0] == 'drive' and len(w) == 3:
            s = PLAYER
            self.ui_cmd = (max(-s['speed'], min(s['speed'], float(w[1]))), max(-s['turn'], min(s['turn'], float(w[2]))))
            self.ui_time = time.monotonic()
            if any(abs(v) > 1e-3 for v in self.ui_cmd):
                self.used('drive', 'keyboard')
        elif w[0] == 'aim' and len(w) == 2:
            a = float(w[1])
            if math.isfinite(a) and abs(wrap(a - self.player.turret_target)) > 1e-3:
                self.player.turret_target = wrap(a)
                self.used('turret', 'keyboard')
        elif w[0] == 'fire':
            self.do_action('/tank/fire', self.fire, 'keyboard')
        elif w[0] == 'mine':
            self.do_action('/tank/mine', self.mine, 'keyboard')
        elif w[0] == 'reset':
            if self.mode == 'course':
                self.load_practice(self.task)
            elif self.phase in ('gameover', 'complete'):
                self.lives, self.kills = LIVES, 0
                self.load_stage(0)
            else:
                self.load_stage(self.stage)
        elif w[0] == 'stage' and len(w) == 2 and self.mode == 'free':
            n = int(w[1]) - 1
            if 0 <= n < len(STAGES):
                self.lives, self.kills = LIVES, 0
                self.load_stage(n)
        elif w[0] == 'mode' and len(w) == 2 and w[1] in ('free', 'course'):
            self.set_mode(w[1])
        elif w[0] == 'trial' and len(w) == 2:
            self.end_trial() if w[1] == 'off' else self.start_trial(w[1])
        elif w[0] == 'skip':
            self.skip_task()
        elif w[0] == 'demo' and len(w) == 2:
            if w[1] == 'stop':
                self.stop_demo()
                if self.mode == 'course':
                    self.load_practice(self.task)
            elif w[1] in DEMOS:
                self.start_demo(w[1])

    def service(self, name, fn):
        def handle(_req, res):
            res.success, m = self.do_action(name, fn, self.service_source(name))
            res.message = render_en(m)
            return res
        return handle

    def do_action(self, name, fn, src):
        ok, m = fn(self.player)
        if ok and name == '/tank/fire':
            self.used('fire', src)
            self.bullets[-1]['src'] = src   # fire は最後に弾を足す
        if ok and name == '/tank/mine':
            self.mines[-1]['src'] = src
        if src in SOURCES:
            m = msg('tank.by', text=m, src=msg(f'tank.src.{src}'))
        self.last_action, self.last_ok = m, ok
        return ok, m

    # ------------------------------------------------------------ 練習の課題
    def set_mode(self, mode):
        self.stop_demo(quiet=True)
        if mode == 'free':
            if self.trial:
                self.trial = False
                self.course = self.load_json(COURSE_PATH)
            self.mode = 'free'
            self.lives, self.kills = LIVES, 0
            self.load_stage(0)
        else:
            self.mode = 'course'
            self.load_practice(self.current_task() or COURSE[-1][1][-1])

    def course_tasks(self):
        return [t for _, tasks in COURSE for t in tasks]

    def current_task(self):
        return next((t for t in self.course_tasks() if t not in self.course), None)

    def sources_note(self, allowed, need=()):
        """この盤の操作が allowed の送り手だけか. kind ごとの allowed (set). need の kind は 1 回は使っていること.
        ダメなら理由 (msg の形), よければ None."""
        for kind, ok in allowed.items():
            other = self.run[kind] - ok
            if other:
                who = msg(f'tank.src.{sorted(other)[0]}')
                want = msg(f'tank.src.{sorted(ok)[0]}') if ok else msg('tank.src.none')
                return msg('tank.note.wrong_src', what=msg(f'tank.hud.run_{kind}'), want=want, who=who)
        for kind in need:
            if not self.run[kind]:
                return msg('tank.note.not_yet', what=msg(f'tank.hud.run_{kind}'),
                           want=msg(f'tank.src.{sorted(allowed[kind])[0]}'))
        return None

    def nearest_enemy(self):
        p = self.player
        live = [t for t in self.tanks if t.alive and t.kind != 'player']
        return min(live, key=lambda t: math.hypot(t.x - p.x, t.y - p.y)) if live else None

    def check_course(self):
        task = self.task
        if task is None or task in self.course:
            return
        p = self.player
        keys, cli, node = {'keyboard'}, {'cli'}, {'player'}
        dummies_down = all(not t.alive for t in self.tanks if t.kind != 'player')
        need, note = False, None
        if task == 'tm_move':
            note = self.sources_note({'drive': keys}, ['drive'])
            need = note is None and self.moved >= MOVE_NEED
            if note is None and not need:
                note = msg('tank.note.moved', d=f'{self.moved:.1f}', need=MOVE_NEED)
        elif task == 'tm_shoot':
            need = any(k['src'] == 'keyboard' for k in self.kill_log)
            if not need and self.kill_log:
                note = msg('tank.note.wrong_src', what=msg('tank.hud.run_fire'), want=msg('tank.src.keyboard'),
                           who=msg(f'tank.src.{self.kill_log[0]["src"] or "none"}'))
        elif task == 'tm_bounce':
            need = any(k['src'] == 'keyboard' and k['bounced'] for k in self.kill_log)
            if not need and self.kill_log:
                note = msg('tank.note.no_bounce')
        elif task == 'tc_pose':
            now = time.monotonic()
            if now - self.cli_echo_t > 0.5:
                self.cli_echo_t = now
                names = [e.node_name for e in self.get_subscriptions_info_by_topic('/tank/pose')]
                self.cli_echo = any(n.startswith('_ros2cli_') and not n.startswith('_ros2cli_daemon') for n in names)
            need = self.cli_echo
        elif task == 'tc_turret':
            target = next((t for t in self.tanks if t.kind == 'dummy'), None)
            note = self.sources_note({'turret': cli}, ['turret'])
            if note is None and target is not None:
                err = abs(wrap(math.atan2(target.y - p.y, target.x - p.x) - p.turret))
                need = err < TURRET_TOL
                if not need:
                    note = msg('tank.note.aim_err', err=f'{err:.2f}')
        elif task == 'tc_fire':
            note = self.sources_note({'turret': cli, 'fire': cli})
            need = note is None and any(k['src'] == 'cli' for k in self.kill_log)
        elif task == 'ts_aim':
            note = self.sources_note({'turret': node}, ['turret'])
            e = self.nearest_enemy()
            if note is None and e is not None and p.alive:
                if abs(wrap(math.atan2(e.y - p.y, e.x - p.x) - p.turret)) < TRACK_TOL:
                    self.track_t += DT
                need = self.track_t >= TRACK_NEED
                if not need:
                    note = msg('tank.note.track', t=f'{self.track_t:.1f}', need=TRACK_NEED)
        elif task == 'ts_fire':
            note = self.sources_note({'turret': node, 'fire': node}, ['fire'])
            need = note is None and dummies_down and len(self.kill_log) == 2 and all(k['src'] == 'player' for k in self.kill_log)
        elif task == 'ts_battle':
            note = self.sources_note({'turret': node, 'fire': node}, ['fire'])
            need = note is None and dummies_down and all(k['src'] == 'player' for k in self.kill_log)
        elif task == 'ta_dodge':
            note = self.sources_note({'drive': node, 'turret': node}, ['drive'])
            if note is None and p.alive:
                need = self.play_t >= SURVIVE_NEED
                if not need:
                    note = msg('tank.note.survive', t=f'{self.play_t:.0f}', need=f'{SURVIVE_NEED:.0f}')
        elif task == 'ta_goal':
            note = self.sources_note({'drive': node, 'turret': node}, ['drive'])
            d = math.hypot(self.goal[0] - p.x, self.goal[1] - p.y)
            need = note is None and d < GOAL_R
            if note is None and not need:
                note = msg('tank.note.goal', d=f'{d:.2f}')
        elif task == 'ta_clear':
            note = self.sources_note({'drive': node, 'turret': node, 'fire': node}, ['fire'])
            need = note is None and dummies_down and all(k['src'] == 'player' for k in self.kill_log)
        if self.run_demo:
            need, note = False, msg('tank.note.demo')
        self.course_note = note
        if need:
            self.course[task] = time.strftime('%Y-%m-%d %H:%M')
            if not self.trial:
                self.save_json(COURSE_PATH, self.course)
            nxt = self.current_task()
            self.message = msg('tank.notice.task_done', task=msg(f'tank.task.{task}')) if nxt else msg('tank.notice.all_done')
            self.get_logger().info(render_en(self.message))
            self.course_note = None
            self.phase, self.phase_t = 'done', 0.0
            self.bullets = []

    def start_trial(self, task):
        """練習の課題 task から始める. それより前の課題は済みにし, 進み具合は保存しない."""
        ids = self.course_tasks()
        if task not in ids:
            return
        self.stop_demo(quiet=True)
        self.trial = True
        self.course = {t: 'trial' for t in ids[:ids.index(task)]}
        self.mode = 'course'
        self.load_practice(task)
        self.message = msg('tank.notice.trial', task=msg(f'tank.task.{task}'))

    def end_trial(self):
        self.stop_demo(quiet=True)
        self.trial = False
        self.course = self.load_json(COURSE_PATH)
        self.load_practice(self.current_task() or COURSE[-1][1][-1])
        self.message = msg('tank.notice.trial_end')

    def skip_task(self):
        task = self.current_task()
        if not self.trial:
            self.message = msg('tank.notice.skip_trial_only')
        elif task:
            self.course[task] = 'skip'
            self.message = msg('tank.notice.task_done', task=msg(f'tank.task.{task}'))
            self.load_practice(self.current_task() or task)

    def start_demo(self, kind):
        """お手本を動かす. 解答例は盤の最初から動く前提なので, 先に盤を読み直す. お手本の回は数えない."""
        self.stop_demo(quiet=True)
        try:
            get_package_prefix('publish_or_perish_answers')
        except PackageNotFoundError:
            self.message = msg('tank.notice.demo_missing')
            return
        exe = DEMOS[kind]
        cmd = ['ros2', 'run', 'publish_or_perish_answers', exe, '--ros-args', '-r', f'__node:=demo_{exe}']
        os.makedirs(os.path.dirname(DEMO_LOG), exist_ok=True)
        with open(DEMO_LOG, 'a') as out:
            # 自分のプロセスグループにして, ros2 run の子までまとめて止められるようにする
            self.demo = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        self.demo_kind = kind
        if self.mode == 'course':
            self.load_practice(self.task)
        else:
            self.load_stage(self.stage)
        self.message = msg('tank.notice.demo_start', cmd=' '.join(cmd))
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
            self.message = msg('tank.notice.demo_stop')

    def course_status(self):
        levels = [{'id': lv, 'tasks': [{'id': t, 'done': t in self.course} for t in tasks]} for lv, tasks in COURSE]
        return {'levels': levels, 'current': self.current_task(), 'task': self.task, 'level': LEVEL_OF.get(self.task),
                'note': self.course_note, 'trial': self.trial, 'no_fire': self.no_fire()}

    def load_json(self, path):
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_json(self, path, data):
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
        except OSError as e:
            self.get_logger().warning(f'{path}: {e}')

    # ------------------------------------------------------------ 撃つ・置く
    def no_fire(self):
        return self.mode == 'course' and PRACTICE[self.task].get('no_fire', False)

    def fire(self, tank):
        if self.phase != 'play' or not tank.alive:
            return False, msg('tank.not_now')
        if tank.kind == 'player' and self.no_fire():
            return False, msg('tank.fire_off')
        s = tank.spec
        mine = [b for b in self.bullets if b['owner'] == tank.id]
        if len(mine) >= s['max_bullets']:
            return False, msg('tank.fire_full', max=s['max_bullets'])
        if tank.cool > 0:
            return False, msg('tank.fire_cool')
        dx, dy = math.cos(tank.turret), math.sin(tank.turret)
        # 砲口が壁の中なら撃てない (壁に押し付けて撃ち抜くのを防ぐ)
        if self.trace(tank.x, tank.y, dx, dy, MUZZLE) is not None:
            return False, msg('tank.fire_blocked')
        self.bullets.append({'x': tank.x + dx * MUZZLE, 'y': tank.y + dy * MUZZLE, 'vx': dx * s['bullet'], 'vy': dy * s['bullet'],
                             'bounces': s['bounces'], 'owner': tank.id, 'age': 0.0})
        tank.cool = s['cooldown']
        return True, msg('tank.fired', left=s['max_bullets'] - len(mine) - 1)

    def mine(self, tank):
        if self.phase != 'play' or not tank.alive:
            return False, msg('tank.not_now')
        if tank.kind == 'player' and self.no_fire():
            return False, msg('tank.mine_off')
        limit = PLAYER['max_mines'] if tank.kind == 'player' else 1
        if sum(1 for m in self.mines if m['owner'] == tank.id) >= limit:
            return False, msg('tank.mine_full', max=limit)
        self.mines.append({'x': tank.x, 'y': tank.y, 'owner': tank.id, 't': 0.0, 'trig': None, 'team': tank.kind == 'player'})
        return True, msg('tank.mined')

    # ------------------------------------------------------------ 進める
    def tick(self):
        # 実時間に合わせて進める (遅れたら最大 4 ステップまとめて)
        now = time.monotonic()
        n = min(4, int((now - self.wall_t) / DT))
        if n <= 0:
            return
        self.wall_t += n * DT
        if now - self.wall_t > 0.2:
            self.wall_t = now
        for _ in range(n):
            self.step()

    def step(self):
        self.t += DT
        self.phase_t += DT
        for b in self.blasts:
            b[2] += DT
        self.blasts = [b for b in self.blasts if b[2] < 0.6]
        course = self.mode == 'course'
        if self.phase == 'intro':
            if self.phase_t >= INTRO_SEC:
                self.phase, self.phase_t = 'play', 0.0
            return
        if self.phase == 'done':
            # 練習の課題が済んだ. 次の課題の盤へ (全部済んだら同じ盤のまま)
            if self.phase_t >= CLEAR_SEC:
                self.load_practice(self.current_task() or self.task)
            return
        if self.phase == 'cleared':
            if self.phase_t >= CLEAR_SEC:
                if course:
                    self.load_practice(self.task)   # 課題が済まないまま敵がいなくなった. やり直す
                elif self.stage + 1 < len(STAGES):
                    self.load_stage(self.stage + 1)
                else:
                    self.phase, self.phase_t = 'complete', 0.0
            return
        if self.phase == 'dead':
            self.step_world(control=False)
            if self.phase_t >= DEAD_SEC:
                if course:
                    self.load_practice(self.task)   # 練習は残機が減らない
                elif self.lives > 0:
                    self.load_stage(self.stage)
                else:
                    self.phase, self.phase_t = 'gameover', 0.0
            return
        if self.phase != 'play':
            return
        self.play_t += DT
        self.step_world(control=True)
        if course:
            self.check_course()
        if self.phase == 'play':
            enemies_down = self.had_enemies and all(not t.alive for t in self.tanks if t.kind != 'player')
            if enemies_down:
                # 自分がやられたのと同じ瞬間に最後の敵も倒れたら, クリアにする
                self.phase, self.phase_t = 'cleared', 0.0
                self.bullets = []
            elif not self.player.alive:
                if not course:
                    self.lives -= 1
                self.phase, self.phase_t = 'dead', 0.0

    def step_world(self, control):
        p = self.player
        for t in self.tanks:
            t.cool = max(0.0, t.cool - DT)
        if control and p.alive:
            now = time.monotonic()
            v, w = self.ui_cmd if now - self.ui_time < UI_TIMEOUT else self.cmd if now - self.cmd_time < CMD_TIMEOUT else (0.0, 0.0)
            p.yaw = wrap(p.yaw + w * DT)
            x0, y0 = p.x, p.y
            p.x += v * math.cos(p.yaw) * DT
            p.y += v * math.sin(p.yaw) * DT
            self.moved += math.hypot(p.x - x0, p.y - y0)
            p.turret = approach(p.turret, p.turret_target, TURRET_RATE * DT)
        if control:
            for t in self.tanks:
                if t.alive and t.kind != 'player':
                    self.enemy_step(t)
        self.collide_tanks()
        self.step_bullets()
        self.step_mines()

    def collide_tanks(self):
        alive = [t for t in self.tanks if t.alive]
        for i, a in enumerate(alive):
            for b in alive[i + 1:]:
                dx, dy = b.x - a.x, b.y - a.y
                d = math.hypot(dx, dy)
                if 1e-9 < d < 2 * TANK_R:
                    push = 2 * TANK_R - d
                    ux, uy = dx / d, dy / d
                    wa = 0.0 if a.spec['speed'] == 0 else 1.0
                    wb = 0.0 if b.spec['speed'] == 0 else 1.0
                    s = wa + wb or 1.0
                    a.x -= ux * push * wa / s
                    a.y -= uy * push * wa / s
                    b.x += ux * push * wb / s
                    b.y += uy * push * wb / s
        for t in alive:
            self.push_out(t)

    def push_out(self, t):
        c0, r0 = cell_of(t.x, t.y)
        for r in range(r0 - 1, r0 + 2):
            for c in range(c0 - 1, c0 + 2):
                if not self.solid(c, r):
                    continue
                x0, y0 = c * CELL, (ROWS - 1 - r) * CELL
                qx, qy = min(max(t.x, x0), x0 + CELL), min(max(t.y, y0), y0 + CELL)
                dx, dy = t.x - qx, t.y - qy
                d = math.hypot(dx, dy)
                if d < TANK_R:
                    if d < 1e-9:   # 中心が壁の中: 近い面へ出す
                        cx, cy = x0 + CELL / 2, y0 + CELL / 2
                        dx, dy, d = t.x - cx, t.y - cy, math.hypot(t.x - cx, t.y - cy) or 1.0
                    t.x += dx / d * (TANK_R - d)
                    t.y += dy / d * (TANK_R - d)

    def step_bullets(self):
        tanks = [t for t in self.tanks if t.alive]
        for b in self.bullets:
            b['age'] += DT
            sp = math.hypot(b['vx'], b['vy'])
            left = sp * DT
            dx, dy = b['vx'] / sp, b['vy'] / sp
            while left > 0 and not b.get('dead'):
                hit = self.trace(b['x'], b['y'], dx, dy, left)
                if hit is None:
                    b['x'] += dx * left
                    b['y'] += dy * left
                    break
                d, (nx, ny) = hit
                b['x'] += dx * d
                b['y'] += dy * d
                left -= d
                b['bounces'] -= 1
                if b['bounces'] < 0:
                    b['dead'] = True
                    break
                b['bounced'] = True
                if nx:
                    dx = -dx
                if ny:
                    dy = -dy
                b['x'] += dx * 1e-6
                b['y'] += dy * 1e-6
            b['vx'], b['vy'] = dx * sp, dy * sp
            if b.get('dead'):
                continue
            for t in tanks:
                if t.alive and math.hypot(t.x - b['x'], t.y - b['y']) < TANK_R + BULLET_R:
                    if t.id == b['owner'] and b['age'] < SAFE_AFTER_FIRE:
                        continue
                    self.destroy(t, b)
                    b['dead'] = True
                    break
            for m in self.mines:
                if not b.get('dead') and math.hypot(m['x'] - b['x'], m['y'] - b['y']) < 0.12 and m['trig'] is None:
                    m['trig'] = MINE_DELAY - 0.01   # すぐ爆発させる
                    b['dead'] = True
        live = [b for b in self.bullets if not b.get('dead')]
        for i, a in enumerate(live):
            for b in live[i + 1:]:
                if not a.get('dead') and not b.get('dead') and math.hypot(a['x'] - b['x'], a['y'] - b['y']) < 2 * BULLET_R + 0.02:
                    a['dead'] = b['dead'] = True
        self.bullets = [b for b in self.bullets if not b.get('dead')]

    def step_mines(self):
        for m in self.mines:
            m['t'] += DT
            if m['trig'] is None:
                if m['t'] >= MINE_FUSE:
                    m['trig'] = MINE_DELAY
                for t in self.tanks:
                    if t.alive and (t.kind == 'player') != m['team'] and math.hypot(t.x - m['x'], t.y - m['y']) < MINE_TRIGGER:
                        m['trig'] = 0.0
                        break
            else:
                m['trig'] += DT
        boom = [m for m in self.mines if m['trig'] is not None and m['trig'] >= MINE_DELAY]
        while boom:
            m = boom.pop()
            if m not in self.mines:
                continue
            self.mines.remove(m)
            self.explode(m['x'], m['y'], m)
            for o in self.mines:   # 近くの地雷も続けて爆発する
                if math.hypot(o['x'] - m['x'], o['y'] - m['y']) < BLAST_R and o not in boom:
                    boom.append(o)

    def explode(self, x, y, mine=None):
        self.blasts.append([x, y, 0.0])
        for t in self.tanks:
            if t.alive and math.hypot(t.x - x, t.y - y) < BLAST_R + TANK_R * 0.5:
                self.destroy(t, mine)
        for b in self.bullets:
            if math.hypot(b['x'] - x, b['y'] - y) < BLAST_R:
                b['dead'] = True
        self.bullets = [b for b in self.bullets if not b.get('dead')]
        changed = False
        for r in range(ROWS):
            for c in range(COLS):
                if self.grid[r][c] == 'h':
                    cx, cy = cell_center(c, r)
                    if math.hypot(cx - x, cy - y) < BLAST_R + CELL * 0.35:
                        self.grid[r][c] = '.'
                        changed = True
        if changed:
            self.map_v += 1

    def destroy(self, t, by=None):
        """t を壊す. by は当たった弾か爆発した地雷 (dict). 自分の弾・地雷で敵を倒したら kill_log に残す."""
        if not t.alive:
            return
        t.alive = False
        self.blasts.append([t.x, t.y, 0.0])
        if t.kind != 'player':
            self.kills += 1
            if by is not None and by.get('owner') == self.player.id:
                self.kill_log.append({'kind': t.kind, 'src': by.get('src', ''), 'bounced': by.get('bounced', False)})

    # ------------------------------------------------------------ 敵
    def clear_line(self, ax, ay, bx, by):
        d = math.hypot(bx - ax, by - ay)
        return d < 1e-6 or self.trace(ax, ay, (bx - ax) / d, (by - ay) / d, d) is None

    def path_hits(self, pts, target, others, slack=0.0):
        """折れ線が target に当たるか. 先に others (味方) に当たる線は使わない. slack は進んだ距離 1 m あたりに広げる当たりの幅 [m]."""
        run = 0.0
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            seg = math.hypot(bx - ax, by - ay)
            if seg < 1e-9:
                continue
            ux, uy = (bx - ax) / seg, (by - ay) / seg
            best = None
            for t, mark in [(target, 'hit')] + [(o, 'ally') for o in others]:
                s = (t.x - ax) * ux + (t.y - ay) * uy
                width = TANK_R + BULLET_R + (slack * (run + s) if mark == 'hit' else 0.0)
                if 0 < s < seg and abs((t.x - ax) * uy - (t.y - ay) * ux) < width:
                    if best is None or s < best[0]:
                        best = (s, mark)
            if best:
                return best[1] == 'hit'
            run += seg
        return False

    def enemy_step(self, t):
        s = t.spec
        p = self.player
        if s.get('passive'):
            # 練習の的: 撃たない. 歩く的は動きだけ (下の「動き」)
            if s['speed'] > 0:
                self.enemy_move(t)
            return
        allies = [o for o in self.tanks if o.alive and o is not t and o.kind != 'player']
        # 砲塔: 見えていれば狙う. 見えなければ跳ね返りで届く向きを探す. それも無ければ首を振る
        t.search_t -= DT
        if p.alive and self.clear_line(t.x, t.y, p.x, p.y):
            t.turret_target = wrap(math.atan2(p.y - t.y, p.x - t.x) + t.err)
            t.locked = True
        elif t.search_t <= 0:
            t.search_t = 0.35
            t.locked = False
            if p.alive and s['bounces'] > 0:
                found = []
                for k in range(72):
                    a = k * math.pi / 36
                    if self.path_hits(self.path_of(t.x, t.y, a, s['bounces']), p, allies):
                        found.append(a)
                if found:
                    t.turret_target = wrap(min(found, key=lambda a: abs(wrap(a - t.turret))) + t.err)
                    t.locked = True
            if not t.locked:
                t.turret_target = wrap(t.turret + t.scan_dir * 1.2)
        t.turret = approach(t.turret, t.turret_target, s['rate'] * DT)
        if p.alive and t.cool <= 0 and abs(wrap(t.turret - t.turret_target)) < 0.05:
            if self.path_hits(self.path_of(t.x, t.y, t.turret, s['bounces']), p, allies, math.tan(s['error'])):
                if self.fire(t)[0]:
                    t.err = self.rng.uniform(-s['error'], s['error'])
        # 地雷
        if s['mine_every']:
            t.mine_t -= DT
            if t.mine_t <= 0:
                t.mine_t = s['mine_every']
                if self.mine(t)[0]:
                    t.path.clear()
                    t.wait = 0.0
        if s['speed'] == 0:
            return
        self.enemy_move(t)

    def enemy_move(self, t):
        s = t.spec
        # 動き: 弾が来ていれば横へよける. そうでなければ近くのマスへ順に歩く
        dodge = self.incoming(t)
        if dodge is not None:
            tx, ty = t.x + dodge[0], t.y + dodge[1]
            t.path.clear()
        else:
            if not t.path:
                t.wait -= DT
                if t.wait > 0:
                    return
                t.wait = self.rng.uniform(0.2, 0.9)
                self.plan(t)
                if not t.path:
                    return
            tx, ty = t.path[0]
            if math.hypot(tx - t.x, ty - t.y) < 0.05:
                t.path.popleft()
                return
        want = math.atan2(ty - t.y, tx - t.x)
        t.yaw = approach(t.yaw, want, 5.0 * DT)
        if abs(wrap(want - t.yaw)) < 0.5:
            v = s['speed'] * (1.4 if dodge is not None else 1.0)
            step = min(v * DT, math.hypot(tx - t.x, ty - t.y))
            t.x += math.cos(t.yaw) * step
            t.y += math.sin(t.yaw) * step

    def incoming(self, t):
        """0.7 秒以内に近くを通る弾があれば, よける向き (単位ベクトル x 0.3 m)."""
        for b in self.bullets:
            sp = math.hypot(b['vx'], b['vy'])
            ux, uy = b['vx'] / sp, b['vy'] / sp
            s = (t.x - b['x']) * ux + (t.y - b['y']) * uy
            if 0 < s < sp * 0.7:
                side = (t.x - b['x']) * uy - (t.y - b['y']) * ux
                if abs(side) < TANK_R + 0.15:
                    nx, ny = (uy, -ux) if side >= 0 else (-uy, ux)
                    if not self.solid_at(t.x + nx * 0.3, t.y + ny * 0.3):
                        return nx * 0.3, ny * 0.3
                    if not self.solid_at(t.x - nx * 0.3, t.y - ny * 0.3):
                        return -nx * 0.3, -ny * 0.3
        return None

    def plan(self, t):
        """2〜5 マス先の空いたマスまでの道を幅優先で探す. 地雷の近くは通らない."""
        start = cell_of(t.x, t.y)
        mines = [(m['x'], m['y']) for m in self.mines]

        def free(c, r):
            if self.solid(c, r):
                return False
            x, y = cell_center(c, r)
            return all(math.hypot(x - mx, y - my) > BLAST_R for mx, my in mines)
        prev = {start: None}
        q = deque([(start, 0)])
        cand = []
        while q:
            (c, r), d = q.popleft()
            if 2 <= d <= 5:
                cand.append((c, r))
            if d >= 5:
                continue
            for dc, dr in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n = (c + dc, r + dr)
                if n not in prev and free(*n):
                    prev[n] = (c, r)
                    q.append((n, d + 1))
        if not cand:
            return
        goal = self.rng.choice(cand)
        cells = []
        while goal is not None and goal != start:
            cells.append(goal)
            goal = prev[goal]
        t.path = deque(cell_center(c, r) for c, r in reversed(cells))

    # ------------------------------------------------------------ 出す
    def publish(self):
        p = self.player

        def pose(x, y, yaw):
            return Pose(position=Point(x=float(x), y=float(y), z=0.0),
                        orientation=Quaternion(w=math.cos(yaw / 2), x=0.0, y=0.0, z=math.sin(yaw / 2)))
        self.pose_pub.publish(pose(p.x, p.y, p.yaw))
        self.turret_pub.publish(Float64(data=float(p.turret)))
        stamp = self.get_clock().now().to_msg()
        ea = PoseArray()
        ea.header.stamp, ea.header.frame_id = stamp, 'arena'
        ea.poses = [pose(t.x, t.y, t.yaw) for t in self.tanks if t.alive and t.kind != 'player']
        self.enemies_pub.publish(ea)
        ba = PoseArray()
        ba.header.stamp, ba.header.frame_id = stamp, 'arena'
        ba.poses = [pose(b['x'], b['y'], math.atan2(b['vy'], b['vx'])) for b in self.bullets]
        self.bullets_pub.publish(ba)
        enemies_left = sum(1 for t in self.tanks if t.alive and t.kind != 'player')
        status = {'mode': self.mode, 'task': self.task,
                  'stage': self.stage + 1, 'stages': len(STAGES), 'phase': self.phase, 'lives': self.lives, 'kills': self.kills,
                  'enemies_left': enemies_left,
                  'bullets_out': sum(1 for b in self.bullets if b['owner'] == p.id), 'mines_out': sum(1 for m in self.mines if m['owner'] == p.id)}
        self.status_pub.publish(String(data=json.dumps(status)))
        if self.goal is not None:
            self.goal_pub.publish(Point(x=float(self.goal[0]), y=float(self.goal[1]), z=0.0))
        r3 = lambda v: round(float(v), 3)
        state = {
            't': r3(self.t), **status, 'phase_t': r3(self.phase_t),
            'map_v': self.map_v, 'round': self.round, 'map': [''.join(r) for r in self.grid], 'cell': CELL,
            'tanks': [{'id': t.id, 'kind': t.kind, 'x': r3(t.x), 'y': r3(t.y), 'yaw': r3(t.yaw), 'turret': r3(t.turret), 'alive': t.alive}
                      for t in self.tanks],
            'bullets': [[r3(b['x']), r3(b['y']), r3(math.atan2(b['vy'], b['vx'])), b['owner']] for b in self.bullets],
            'mines': [[r3(m['x']), r3(m['y']), r3(m['t']), m['trig'] is not None, m['team']] for m in self.mines],
            'blasts': [[r3(x), r3(y), r3(a)] for x, y, a in self.blasts],
            'run': {k: sorted(v) for k, v in self.run.items()},
            'action': self.last_action, 'action_ok': self.last_ok,
            'limits': {'bullets': PLAYER['max_bullets'], 'mines': PLAYER['max_mines']},
            'goal': [r3(v) for v in self.goal] if self.goal else None,
            'course': self.course_status() if self.mode == 'course' else None,
            'message': self.message, 'demo': self.demo_kind if self.demo is not None else None,
        }
        self.state_pub.publish(String(data=json.dumps(state, separators=(',', ':'), ensure_ascii=False)))


def main():
    rclpy.init()
    node = TankSim()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    node.stop_demo(quiet=True)
    rclpy.try_shutdown()


if __name__ == '__main__':
    main()
