// 戦車ゲームの画面. tank_sim.py の /tank/state (JSON) を rosbridge で読んで盤を描き, キーとマウスの操作を /tank/ui に送る.
// キーと自分のノードの操作を, シミュレーターが分けて数えるため, キーは /tank/cmd_vel ではなく /tank/ui で送る.
// 盤の座標 (x 右, y 奥, 原点は左下の角) を, three.js の (x, 上, -y) に写し, 盤の中心を原点に置く.
// モードは 自由に遊ぶ (5 面) と 練習 (課題を順に). 練習の札・説明 (public/guide/<言語>/<id>.md) の出し方は大会モードと同じ.

import { esc, expandMessages, render as renderGuide } from '@pop/guide'
import { currentLang, initI18n, type Msg, tm, tr } from '@pop/i18n'
import { defaultUrl, RosLink } from '@pop/ros'
import * as THREE from 'three'

await initI18n()

const $ = (id: string) => document.getElementById(id) as HTMLElement
for (const e of document.querySelectorAll<HTMLElement>('[data-tr]')) e.textContent = tr(e.dataset.tr as string)
document.title = `Publish or Perish ${tr('tank.title')}`

type Kind = 'player' | 'turret' | 'patrol' | 'ricochet' | 'miner' | 'fast' | 'dummy' | 'walker' | 'rookie' | 'scout'
type TankState = { id: number; kind: Kind; x: number; y: number; yaw: number; turret: number; alive: boolean }
type Phase = 'intro' | 'play' | 'cleared' | 'dead' | 'gameover' | 'complete' | 'done'
type Level = 'manual' | 'cli' | 'semi' | 'auto'
/** 練習の課題 (tank_sim.py の course_status). 題は訳の表の tank.task.<id>, 段階は tank.level.<id> */
type Course = {
  levels: { id: Level; tasks: { id: string; done: boolean }[] }[]
  /** まだ済んでいない最初の課題 (全部済んだら null) */
  current: string | null
  /** 今の盤の課題 */
  task: string
  level: Level
  /** 済まない理由か, 進み具合 */
  note: Msg | null
  trial: boolean
  no_fire: boolean
}
type State = {
  mode: 'free' | 'course'
  task: string | null
  t: number
  stage: number
  stages: number
  phase: Phase
  phase_t: number
  lives: number
  kills: number
  enemies_left: number
  bullets_out: number
  mines_out: number
  map_v: number
  /** 面を読み込んだ回数 (変わったら戦車と焦げ跡を作り直す) */
  round: number
  map: string[]
  cell: number
  tanks: TankState[]
  /** [x, y, 進む向き, 撃った戦車の id] */
  bullets: [number, number, number, number][]
  /** [x, y, 置いてからの秒, 爆発しかけているか, 自分の地雷か] */
  mines: [number, number, number, boolean, boolean][]
  /** [x, y, 経過秒] */
  blasts: [number, number, number][]
  run: { drive: string[]; turret: string[]; fire: string[] }
  action: Msg | null
  action_ok: boolean
  limits: { bullets: number; mines: number }
  /** 旗の位置 (旗のある練習の盤だけ) */
  goal: [number, number] | null
  course: Course | null
  /** 知らせ (課題が済んだ・試し・お手本) */
  message: Msg | null
  /** 動かしているお手本の種類 */
  demo: string | null
}

/** 敵の色. 農場の配色から選んだ. 自分は農場のロボットと同じ白と橙 */
const KIND_COLOR: Record<Kind, string> = {
  player: '#f5f2ea',
  turret: '#6c5a8e',
  patrol: '#3d8f86',
  ricochet: '#c4567a',
  miner: '#3f5d7a',
  fast: '#b8322c',
  // 練習用の弱い敵は薄い色 (的は干し草の色)
  dummy: '#d9c27a',
  walker: '#c9b46a',
  rookie: '#a59bc0',
  scout: '#8fbfb8',
}
/** 動かない敵 (台座の形で描く) */
const STATIC_KINDS: Kind[] = ['turret', 'dummy', 'rookie']
const PLAYER_SPEED = 0.9
const PLAYER_TURN = 3.0

// ---------------------------------------------------------------- 横の札
/** 敵の種類の札. 今の盤にいる種類だけを出す */
let kindsKey = ''
function showKinds(s: State) {
  const present = [...new Set(s.tanks.map(t => t.kind))].sort((a, b) => (a === 'player' ? -1 : b === 'player' ? 1 : 0))
  const key = present.join()
  if (key === kindsKey) return
  kindsKey = key
  $('kinds').innerHTML = present
    .map(
      k =>
        `<div><i style="background:${KIND_COLOR[k]}"></i><span>${tr(`tank.kind.${k}.name`)}<small>${tr(`tank.kind.${k}.desc`)}</small></span></div>`,
    )
    .join('')
}
const stageButtons: HTMLButtonElement[] = []
for (let n = 1; n <= 5; n++) {
  const b = document.createElement('button')
  b.textContent = String(n)
  b.title = tr(`tank.stage.${n}`)
  b.onclick = () => {
    ui(`stage ${n}`)
    b.blur()
  }
  $('stages').appendChild(b)
  stageButtons.push(b)
}

// ---------------------------------------------------------------- rosbridge
let pubUi: ((m: { data: string }) => void) | null = null
const ui = (text: string) => pubUi?.({ data: text })
let state: State | null = null
$('conn').textContent = tr('tank.hud.conn_wait')
const link = new RosLink(defaultUrl(), ok => {
  $('conn').textContent = ok ? '' : tr('tank.hud.conn_ng')
})
link.subscribe<{ data: string }>('/tank/state', 'std_msgs/msg/String', m => onState(JSON.parse(m.data) as State), 30)
pubUi = link.publisher('/tank/ui', 'std_msgs/msg/String')

// ---------------------------------------------------------------- 3D
const renderer = new THREE.WebGLRenderer({ antialias: true })
renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
renderer.shadowMap.enabled = true
renderer.shadowMap.type = THREE.PCFSoftShadowMap
renderer.toneMapping = THREE.ACESFilmicToneMapping
renderer.toneMappingExposure = 0.95
$('scene').appendChild(renderer.domElement)

const scene = new THREE.Scene()
scene.background = new THREE.Color('#a8dcf5')
const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 100)
scene.add(new THREE.HemisphereLight('#e8f6ff', '#6f8f4a', 1.2))
const sun = new THREE.DirectionalLight('#fff4dc', 2.2)
sun.position.set(-3, 9, 4)
sun.castShadow = true
sun.shadow.mapSize.set(2048, 2048)
Object.assign(sun.shadow.camera, { left: -6, right: 6, top: 6, bottom: -6, near: 1, far: 30 })
sun.shadow.bias = -0.0005
scene.add(sun)

const mat = (color: THREE.ColorRepresentation, o: THREE.MeshStandardMaterialParameters = {}) =>
  new THREE.MeshStandardMaterial({ color, roughness: 0.9, flatShading: true, ...o })
const M = {
  dark: mat('#2b3236'),
  track: mat('#3a3f44'),
  orange: mat('#f08a24'),
  eye: new THREE.MeshBasicMaterial({ color: '#6ff3ff' }),
  hay: mat('#e2b84c'),
  hayEnd: mat('#c99a3a'),
  scorch: new THREE.MeshBasicMaterial({ color: '#3b3a2a', transparent: true, opacity: 0.45 }),
  bulletMine: mat('#fffbe8', { emissive: '#fff2b0', emissiveIntensity: 0.6 }),
  bulletEnemy: mat('#2b3236', { emissive: '#552222', emissiveIntensity: 0.4 }),
  mineBody: mat('#4a4f44'),
  blast: new THREE.MeshBasicMaterial({ color: '#ffb347', transparent: true, opacity: 0.7, depthWrite: false }),
}
const shadow = (o: THREE.Object3D) => {
  o.traverse(c => {
    c.castShadow = true
    c.receiveShadow = true
  })
  return o
}

let W = 8,
  H = 5.6,
  CELL = 0.4
/** 盤の座標 → three.js */
const at = (x: number, y: number, h = 0) => new THREE.Vector3(x - W / 2, h, -(y - H / 2))

const board = new THREE.Group()
scene.add(board)
let mapV = -1
const scorches = new THREE.Group()
scene.add(scorches)

/** 草の盤の模様 (マスの格子を少しだけ色違いにする) */
function grassTexture(cols: number, rows: number) {
  const c = document.createElement('canvas')
  c.width = cols * 16
  c.height = rows * 16
  const g = c.getContext('2d') as CanvasRenderingContext2D
  for (let r = 0; r < rows; r++)
    for (let k = 0; k < cols; k++) {
      g.fillStyle = (r + k) % 2 ? '#6cbf45' : '#66b741'
      g.fillRect(k * 16, r * 16, 16, 16)
    }
  for (let i = 0; i < cols * rows * 3; i++) {
    g.fillStyle = Math.random() < 0.5 ? '#79c94f' : '#5aa93a'
    g.fillRect(Math.random() * c.width, Math.random() * c.height, 1, 3)
  }
  const t = new THREE.CanvasTexture(c)
  t.colorSpace = THREE.SRGBColorSpace
  t.magFilter = THREE.NearestFilter
  return t
}

function buildBoard(map: string[]) {
  board.clear()
  const rows = map.length,
    cols = (map[0] as string).length
  const ground = new THREE.Mesh(
    new THREE.PlaneGeometry(W, H),
    new THREE.MeshStandardMaterial({ map: grassTexture(cols, rows), roughness: 1 }),
  )
  ground.rotation.x = -Math.PI / 2
  ground.receiveShadow = true
  board.add(ground)
  // 盤の外の土
  const soil = new THREE.Mesh(new THREE.PlaneGeometry(W + 6, H + 6), mat('#8a6a43'))
  soil.rotation.x = -Math.PI / 2
  soil.position.y = -0.01
  soil.receiveShadow = true
  board.add(soil)
  const stoneGeo = new THREE.BoxGeometry(CELL * 0.98, 0.3, CELL * 0.98)
  const capGeo = new THREE.BoxGeometry(CELL * 0.9, 0.05, CELL * 0.9)
  const hayGeo = new THREE.CylinderGeometry(CELL * 0.42, CELL * 0.42, CELL * 0.86, 14)
  const hayEndGeo = new THREE.CylinderGeometry(CELL * 0.3, CELL * 0.3, CELL * 0.88, 14)
  let seed = 7
  const rnd = () => {
    seed = (seed * 16807) % 2147483647
    return seed / 2147483647
  }
  map.forEach((row, r) => {
    ;[...row].forEach((ch, c) => {
      const p = at((c + 0.5) * CELL, (rows - 1 - r + 0.5) * CELL)
      if (ch === '#') {
        const shade = 0.88 + rnd() * 0.16
        const stone = new THREE.Mesh(stoneGeo, mat(new THREE.Color('#9c9a92').multiplyScalar(shade)))
        stone.position.set(p.x, 0.15, p.z)
        const cap = new THREE.Mesh(capGeo, mat(new THREE.Color('#b3b0a6').multiplyScalar(shade)))
        cap.position.set(p.x + (rnd() - 0.5) * 0.02, 0.32, p.z + (rnd() - 0.5) * 0.02)
        board.add(shadow(stone), shadow(cap))
      } else if (ch === 'h') {
        const g = new THREE.Group()
        const roll = new THREE.Mesh(hayGeo, M.hay)
        const end = new THREE.Mesh(hayEndGeo, M.hayEnd)
        g.add(roll, end)
        g.rotation.z = Math.PI / 2
        g.rotation.y = rnd() < 0.5 ? 0 : Math.PI / 2
        g.position.set(p.x, CELL * 0.42, p.z)
        board.add(shadow(g))
      }
    })
  })
}

// ---------------------------------------------------------------- 戦車
type TankView = { root: THREE.Group; turret: THREE.Group; alive: boolean }
const tanks = new Map<number, TankView>()
let round = -1

function makeTank(kind: Kind): TankView {
  const root = new THREE.Group()
  const color = KIND_COLOR[kind]
  const hullMat = mat(color)
  const topMat = mat(new THREE.Color(color).multiplyScalar(kind === 'player' ? 0.95 : 1.15))
  if (STATIC_KINDS.includes(kind)) {
    const base = new THREE.Mesh(new THREE.CylinderGeometry(0.17, 0.2, 0.1, 8), M.track)
    base.position.y = 0.05
    const hull = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.1, 0.3), hullMat)
    hull.position.y = 0.15
    root.add(base, hull)
  } else {
    const hull = new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.1, 0.26), hullMat)
    hull.position.y = 0.11
    root.add(hull)
    for (const s of [-1, 1]) {
      const tr_ = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.09, 0.07), M.track)
      tr_.position.set(0, 0.055, s * 0.14)
      root.add(tr_)
    }
    if (kind === 'player') {
      // 農場のロボットと同じ, 白い胴に橙の帯 (帯は側面だけ. 上面は白のまま)
      const stripe = new THREE.Mesh(new THREE.BoxGeometry(0.345, 0.03, 0.265), M.orange)
      stripe.position.y = 0.115
      root.add(stripe)
    }
    if (kind === 'miner') {
      // 後ろに積んだ地雷の箱
      const box = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.08, 0.16), mat('#c99a5b'))
      box.position.set(-0.13, 0.2, 0)
      root.add(box)
    }
  }
  const turret = new THREE.Group()
  turret.position.y = STATIC_KINDS.includes(kind) ? 0.2 : 0.16
  const dome = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.12, 0.09, 10), topMat)
  dome.position.y = 0.045
  const barrelLen = kind === 'fast' ? 0.28 : 0.22
  const barrel = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.03, barrelLen, 8), kind === 'player' ? M.dark : topMat)
  barrel.rotation.z = -Math.PI / 2
  barrel.position.set(0.08 + barrelLen / 2, 0.05, 0)
  turret.add(dome, barrel)
  if (kind === 'ricochet') {
    // 跳弾: 砲身の先が太い
    const tip = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, 0.05, 8), topMat)
    tip.rotation.z = -Math.PI / 2
    tip.position.set(0.08 + barrelLen, 0.05, 0)
    turret.add(tip)
  }
  if (kind === 'player') {
    const face = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.05, 0.12), M.dark)
    face.position.set(0.1, 0.05, 0)
    turret.add(face)
    for (const s of [-1, 1]) {
      const e = new THREE.Mesh(new THREE.BoxGeometry(0.01, 0.025, 0.025), M.eye)
      e.position.set(0.112, 0.055, s * 0.03)
      turret.add(e)
    }
  }
  root.add(turret)
  shadow(root)
  scene.add(root)
  return { root, turret, alive: true }
}

// ---------------------------------------------------------------- 弾・地雷・爆発 (数が変わるので使い回す)
function pool<T extends THREE.Object3D>(make: () => T) {
  const items: T[] = []
  return {
    use(n: number) {
      while (items.length < n) {
        const o = make()
        scene.add(o)
        items.push(o)
      }
      items.forEach((o, i) => {
        o.visible = i < n
      })
      return items
    },
  }
}
const bulletGeo = new THREE.CapsuleGeometry(0.035, 0.05, 4, 8)
bulletGeo.rotateZ(Math.PI / 2)
const bullets = pool(() => shadow(new THREE.Mesh(bulletGeo, M.bulletMine)))
const mines = pool(() => {
  const g = new THREE.Group()
  const body = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.1, 0.04, 12), M.mineBody)
  body.position.y = 0.02
  const lamp = new THREE.Mesh(new THREE.SphereGeometry(0.025, 8, 6), new THREE.MeshBasicMaterial({ color: '#e9bf45' }))
  lamp.name = 'lamp'
  lamp.position.y = 0.05
  g.add(body, lamp)
  return shadow(g)
})
const blasts = pool(() => new THREE.Mesh(new THREE.SphereGeometry(1, 16, 10), M.blast.clone()))

// ---------------------------------------------------------------- 照準
const reticle = new THREE.Mesh(
  new THREE.RingGeometry(0.1, 0.14, 24),
  new THREE.MeshBasicMaterial({ color: '#ffffff', transparent: true, opacity: 0.85, depthWrite: false }),
)
reticle.rotation.x = -Math.PI / 2
reticle.position.y = 0.02
scene.add(reticle)
const aimLine = new THREE.Line(
  new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3()]),
  new THREE.LineDashedMaterial({ color: '#ffffff', dashSize: 0.08, gapSize: 0.08, transparent: true, opacity: 0.6 }),
)
scene.add(aimLine)

// ---------------------------------------------------------------- 旗 (練習の「旗まで走る」)
const flag = new THREE.Group()
{
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.015, 0.015, 0.5, 6), M.dark)
  pole.position.y = 0.25
  const cloth = new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.12, 0.01), M.orange)
  cloth.position.set(0.1, 0.43, 0)
  const ring = new THREE.Mesh(
    new THREE.RingGeometry(0.26, 0.3, 32),
    new THREE.MeshBasicMaterial({ color: '#f08a24', transparent: true, opacity: 0.8, depthWrite: false }),
  )
  ring.rotation.x = -Math.PI / 2
  ring.position.y = 0.015
  flag.add(shadow(pole), shadow(cloth), ring)
  flag.visible = false
  scene.add(flag)
}

const mouse = new THREE.Vector2()
let mouseIn = false
const ray = new THREE.Raycaster()
const groundPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0)
/** マウスが指す盤の上の点 (盤の座標) */
function mouseOnBoard(): [number, number] | null {
  if (!mouseIn) return null
  ray.setFromCamera(mouse, camera)
  const p = new THREE.Vector3()
  if (!ray.ray.intersectPlane(groundPlane, p)) return null
  return [p.x + W / 2, -p.z + H / 2]
}

// ---------------------------------------------------------------- 入力
const keys = new Set<string>()
const typing = (e: KeyboardEvent) => e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement
/** 練習の手動より後の段階では, マウスで砲塔を動かさない (CLI と自分のノードの課題を, マウスが邪魔しないように) */
const mouseOff = () => state?.mode === 'course' && state.course?.level !== 'manual'
const guideOpen = () => $('guide').classList.contains('open')
addEventListener('keydown', e => {
  if (typing(e)) return
  if (e.code === 'Escape') {
    closeGuide()
    return
  }
  // 説明を読んでいる間は戦車を動かさない
  if (guideOpen()) return
  const k = e.key.toLowerCase()
  if (['w', 'a', 's', 'd'].includes(k)) keys.add(k)
  if (e.code === 'Space') {
    e.preventDefault()
    if (!e.repeat) ui('mine')
  }
  if (k === 'r' && !e.repeat) ui('reset')
})
addEventListener('keyup', e => keys.delete(e.key.toLowerCase()))
addEventListener('blur', () => keys.clear())
const canvas = renderer.domElement
canvas.addEventListener('pointermove', e => {
  mouse.set((e.clientX / innerWidth) * 2 - 1, -(e.clientY / innerHeight) * 2 + 1)
  mouseIn = true
})
canvas.addEventListener('pointerleave', () => {
  mouseIn = false
})
canvas.addEventListener('pointerdown', e => {
  if (e.button === 0 && !mouseOff()) ui('fire')
})
canvas.addEventListener('contextmenu', e => e.preventDefault())

// 走る指令と砲塔の向きを 20 Hz で送る. キーを離したら 1 回だけ 0 を送る
let lastDrive = '',
  lastAim = NaN
setInterval(() => {
  const v = ((keys.has('w') ? 1 : 0) - (keys.has('s') ? 1 : 0)) * PLAYER_SPEED
  const w = ((keys.has('a') ? 1 : 0) - (keys.has('d') ? 1 : 0)) * PLAYER_TURN
  const cmd = `drive ${v.toFixed(2)} ${w.toFixed(2)}`
  if (v !== 0 || w !== 0 || cmd !== lastDrive) ui(cmd)
  lastDrive = cmd
  const p = state?.tanks.find(t => t.kind === 'player')
  const m = mouseOff() ? null : mouseOnBoard()
  if (p?.alive && m) {
    const a = Math.atan2(m[1] - p.y, m[0] - p.x)
    if (!(Math.abs(a - lastAim) < 0.01)) {
      ui(`aim ${a.toFixed(3)}`)
      lastAim = a
    }
  }
}, 50)

// ---------------------------------------------------------------- 状態を描く
const RUN_KINDS = ['drive', 'turret', 'fire'] as const

function onState(s: State) {
  state = s
  CELL = s.cell
  W = (s.map[0] as string).length * CELL
  H = s.map.length * CELL
  if (s.map_v !== mapV) {
    mapV = s.map_v
    buildBoard(s.map)
  }
  if (s.round !== round) {
    round = s.round
    scorches.clear()
    for (const v of tanks.values()) scene.remove(v.root)
    tanks.clear()
  }
  for (const t of s.tanks) {
    let v = tanks.get(t.id)
    if (!v) {
      v = makeTank(t.kind)
      tanks.set(t.id, v)
    }
    v.root.position.copy(at(t.x, t.y))
    v.root.rotation.y = t.yaw
    v.turret.rotation.y = t.turret - t.yaw
    if (v.alive && !t.alive) {
      const mark = new THREE.Mesh(new THREE.CircleGeometry(0.22, 16), M.scorch)
      mark.rotation.x = -Math.PI / 2
      mark.position.copy(at(t.x, t.y, 0.005))
      scorches.add(mark)
    }
    v.alive = t.alive
    v.root.visible = t.alive
  }
  const player = s.tanks.find(t => t.kind === 'player')
  bullets.use(s.bullets.length).forEach((o, i) => {
    const b = s.bullets[i]
    if (!b) return
    o.position.copy(at(b[0], b[1], 0.2))
    o.rotation.y = b[2]
    ;(o as THREE.Mesh).material = player && b[3] === player.id ? M.bulletMine : M.bulletEnemy
  })
  mines.use(s.mines.length).forEach((o, i) => {
    const m = s.mines[i]
    if (!m) return
    o.position.copy(at(m[0], m[1]))
    const lamp = o.getObjectByName('lamp') as THREE.Mesh
    // 爆発しかけているか, 残り 3 秒を切ったら速く光る
    const fast = m[3] || m[2] > 7
    const on = Math.floor(performance.now() / (fast ? 90 : 400)) % 2 === 0
    ;(lamp.material as THREE.MeshBasicMaterial).color.set(on ? (m[4] ? '#6ff3ff' : '#e05244') : '#3a3f44')
  })
  blasts.use(s.blasts.length).forEach((o, i) => {
    const b = s.blasts[i]
    if (!b) return
    const k = b[2] / 0.6
    o.position.copy(at(b[0], b[1], 0.1))
    o.scale.setScalar(0.15 + 0.5 * Math.sqrt(k))
    ;((o as THREE.Mesh).material as THREE.MeshBasicMaterial).opacity = 0.75 * (1 - k)
  })
  flag.visible = !!s.goal
  if (s.goal) flag.position.copy(at(s.goal[0], s.goal[1]))
  showKinds(s)
  updateHud(s)
  showMode(s)
  showNotice(s)
}

// ---------------------------------------------------------------- モードと練習の札
function showMode(s: State) {
  document.body.dataset.mode = s.mode
  for (const b of document.querySelectorAll<HTMLElement>('#modes button[data-mode]')) b.classList.toggle('on', b.dataset.mode === s.mode)
  $('mouseoff').textContent = mouseOff() ? tr('tank.course.mouse_off') : ''
  if (s.mode === 'course' && s.course) showCourse(s.course, s.demo)
}

/** 札の中身は, 変わったときだけ描き直す (毎回描き直すと, 押している途中のボタンが入れ替わって押せない) */
function setCourse(html: string) {
  const el = $('course')
  if (el.dataset.html === html) return
  el.dataset.html = html
  el.innerHTML = html
}

function showCourse(c: Course, demo: string | null) {
  const cur = c.current
  // お手本: 半自動は tank_semi (走るのはキー), 自動は tank_auto. 手動と CLI はお手本がない
  const lv = c.levels.find(l => l.tasks.some(t => t.id === cur))?.id
  const kind = lv === 'semi' || lv === 'auto' ? lv : null
  let html = c.trial
    ? `<div class="trial">${esc(tr('tank.course.trial'))} <button class="link" data-ui="trial off">${esc(tr('tank.course.trial_back'))}</button></div>`
    : ''
  if (cur) {
    const demoBtn = demo
      ? `<button class="go2" data-ui="demo stop">${esc(tr('tank.course.demo_stop'))}</button>`
      : kind
        ? `<button class="go2" data-ui="demo ${kind}">${esc(tr('tank.course.demo'))}</button>`
        : ''
    const skip = c.trial ? `<button class="go2" data-ui="skip">${esc(tr('tank.course.skip'))}</button>` : ''
    const demoNote = demo ? `<div class="sub">${esc(tr(`tank.course.demo_${demo}`))}</div>` : ''
    // まだ行っていないことと進み具合 (距離・時間など) は青, 済まない理由は赤
    const progress =
      c.note &&
      ['tank.note.not_yet', 'tank.note.moved', 'tank.note.track', 'tank.note.survive', 'tank.note.goal', 'tank.note.aim_err'].includes(
        c.note.key,
      )
    html += `<div class="current"><div class="k">${esc(tr('tank.course.current'))}</div><div class="t">${esc(tr(`tank.task.${cur}`))}</div>
      <button class="go" data-guide="${esc(cur)}">${esc(tr('tank.course.read'))}</button> ${demoBtn} ${skip}${demoNote}
      ${c.note ? `<div class="note${progress ? ' progress' : ''}">${esc(tm(c.note))}</div>` : ''}</div>`
  } else {
    html += `<div class="current"><div class="t">${esc(tr('tank.course.all_done'))}</div></div>`
  }
  html += `<h3 style="margin-top:12px">${esc(tr('tank.course.list'))}</h3>`
  for (const l of c.levels) {
    const done = l.tasks.filter(t => t.done).length
    html += `<div class="level"><b>${esc(tr(`tank.level.${l.id}.name`))}</b> <span>${esc(tr(`tank.level.${l.id}.desc`))}</span> <em>${done} / ${l.tasks.length}</em></div>`
    for (const t of l.tasks) {
      const cls = t.done ? 'ok' : t.id === cur ? 'now' : 'wait'
      const mark = t.done ? '✓' : t.id === cur ? '▶' : ''
      const guide = t.done || t.id === cur ? ` <button class="link" data-guide="${esc(t.id)}">${esc(tr('tank.course.guide'))}</button>` : ''
      const tryIt = ` <button class="link" data-ui="trial ${esc(t.id)}" title="${esc(tr('tank.course.try_title'))}">${esc(tr('tank.course.try'))}</button>`
      html += `<div class="row ${cls}"><i>${mark}</i><span>${esc(tr(`tank.task.${t.id}`))}</span>${guide}${tryIt}</div>`
    }
  }
  setCourse(html)
}

// 知らせは変わってから 4 秒出す
let lastMessage = '',
  noticeUntil = 0
function showNotice(s: State) {
  const key = JSON.stringify(s.message)
  if (s.message && key !== lastMessage) {
    lastMessage = key
    noticeUntil = performance.now() + 4000
    $('notice').textContent = tm(s.message)
  }
  $('notice').classList.toggle('hide', !(s.message && performance.now() < noticeUntil))
}

// ---------------------------------------------------------------- 説明
const guides = new Map<string, Promise<string | null>>()
const fetchText = (path: string) =>
  fetch(path, { cache: 'no-cache' })
    .then(r => (r.ok ? r.text() : null))
    .catch(() => null)
function loadGuide(id: string): Promise<string | null> {
  const lang = currentLang()
  let p = guides.get(`${lang}/${id}`)
  if (!p) {
    p = fetchText(`guide/${lang}/${id}.md`).then(t => t ?? (lang === 'ja' ? null : fetchText(`guide/ja/${id}.md`)))
    guides.set(`${lang}/${id}`, p)
  }
  return p
}
async function openGuide(id: string) {
  const text = await loadGuide(id)
  const lang = currentLang()
  const label = tr('guide.translation')
  // ターミナルに出る文 ({{msg:...}}) は英語の原文と訳にしてから描く
  const md = text
    ? expandMessages(text, {
        original: (key, args) => tr(key, args, 'en'),
        translated: lang === 'en' ? null : (key, args) => tr(key, args, lang),
        label,
      })
    : null
  const body = $('guidebody')
  body.innerHTML = md ? renderGuide(md, { copy: tr('ui.copy'), translation: label }) : `<p>${esc(tr('tank.course.none_yet'))}</p>`
  for (const b of body.querySelectorAll<HTMLButtonElement>('.code button')) {
    b.onclick = () => {
      void navigator.clipboard?.writeText(b.nextElementSibling?.textContent ?? '')
      b.textContent = tr('ui.copied')
    }
  }
  $('guide').classList.add('open')
  body.scrollTop = 0
  keys.clear()
}
function closeGuide() {
  $('guide').classList.remove('open')
}
$('guideclose').onclick = closeGuide
for (const b of document.querySelectorAll<HTMLElement>('#modes button[data-mode]'))
  b.onclick = () => {
    ui(`mode ${b.dataset.mode}`)
    b.blur()
  }
document.addEventListener('click', e => {
  const g = (e.target as HTMLElement).closest<HTMLElement>('[data-guide]')
  if (g?.dataset.guide) void openGuide(g.dataset.guide)
  // 試し・お手本・済みにする のボタンは, 書いてある操作をそのまま送る
  const u = (e.target as HTMLElement).closest<HTMLElement>('[data-ui]')
  if (u?.dataset.ui) {
    ui(u.dataset.ui)
    u.blur()
  }
})

function updateHud(s: State) {
  const course = s.mode === 'course' && s.course
  $('stageNo').textContent = course
    ? tr('tank.course.level', { level: tr(`tank.level.${s.course?.level}.name`) })
    : tr('tank.hud.stage', { n: String(s.stage), total: String(s.stages) })
  $('stageName').textContent = course ? tr(`tank.task.${s.task}`) : tr(`tank.stage.${s.stage}`)
  $('lives').innerHTML = Array.from({ length: 3 }, (_, i) => `<span class="${i < s.lives ? '' : 'lost'}"></span>`).join('')
  $('enemies').textContent = tr('tank.hud.enemies', { n: String(s.enemies_left) })
  $('ammo').textContent = tr('tank.hud.ammo', {
    out: String(s.bullets_out),
    max: String(s.limits.bullets),
    mines: String(s.mines_out),
    mmax: String(s.limits.mines),
  })
  $('kills').textContent = tr('tank.hud.kills', { n: String(s.kills) })
  const act = $('action')
  act.textContent = s.action ? tm(s.action) : ''
  act.className = s.action_ok ? 'ok' : 'ng'
  $('run').innerHTML = RUN_KINDS.map(k => {
    const who = s.run[k]
    const text = who.length ? who.map(w => tr(`tank.src.${w}`)).join('・') : tr('tank.hud.none')
    return `<div><span>${tr(`tank.hud.run_${k}`)}</span><b class="${who.length ? 'on' : ''}">${text}</b></div>`
  }).join('')
  stageButtons.forEach((b, i) => b.classList.toggle('on', i + 1 === s.stage))
  const banner = $('banner')
  const show = (k: string, t: string, sub: string, ng = false) => {
    banner.classList.remove('hide')
    banner.classList.toggle('ng', ng)
    $('bannerK').textContent = k
    $('bannerT').textContent = t
    $('bannerS').textContent = sub
  }
  if (course) {
    const line = $('stageNo').textContent ?? ''
    if (s.phase === 'intro') show(line, tr(`tank.task.${s.task}`), '')
    else if (s.phase === 'done') show(line, tr('tank.phase.done'), tr(`tank.task.${s.task}`))
    else if (s.phase === 'cleared') show(line, tr('tank.phase.practice_cleared'), '', true)
    else if (s.phase === 'dead') show(line, tr('tank.phase.practice_dead'), '', true)
    else banner.classList.add('hide')
    return
  }
  const stageLine = tr('tank.hud.stage', { n: String(s.stage), total: String(s.stages) })
  if (s.phase === 'intro') show(stageLine, tr(`tank.stage.${s.stage}`), tr('tank.phase.intro', { n: String(s.enemies_left) }))
  else if (s.phase === 'cleared') show(stageLine, tr('tank.phase.cleared'), '')
  else if (s.phase === 'dead') show(stageLine, tr('tank.phase.dead', { lives: String(s.lives) }), '', true)
  else if (s.phase === 'gameover') show(stageLine, tr('tank.phase.gameover'), '', true)
  else if (s.phase === 'complete')
    show(stageLine, tr('tank.phase.cleared'), tr('tank.phase.complete', { total: String(s.stages), kills: String(s.kills) }))
  else banner.classList.add('hide')
}

// ---------------------------------------------------------------- 描く
/** 左右の札で隠れる幅 [px]. 盤はその間に収める (狭い画面では札が重なってもよい) */
function hudMargins(): [number, number] {
  if (innerWidth < 900) return [0, 0]
  const l = $('info').getBoundingClientRect(),
    r = $('side').getBoundingClientRect()
  return [l.right + 8, innerWidth - r.left + 8]
}

function resize() {
  renderer.setSize(innerWidth, innerHeight)
  const [ml, mr] = hudMargins()
  const freeW = Math.max(200, innerWidth - ml - mr)
  // 札の間の幅に盤 (横 W + 余白) が収まり, 高さにも収まる距離にする. 手前から 55 度見下ろす
  const fov = THREE.MathUtils.degToRad(camera.fov)
  const aspect = freeW / innerHeight
  const needW = (W + 1.6) / 2 / (Math.tan(fov / 2) * aspect)
  const needH = (H + 1.4) / 2 / Math.tan(fov / 2)
  const d = Math.max(needW, needH * 0.95)
  const tilt = THREE.MathUtils.degToRad(55)
  camera.aspect = innerWidth / innerHeight
  camera.position.set(0, d * Math.sin(tilt), d * Math.cos(tilt))
  camera.lookAt(0, 0, 0.15)
  // 絵の中心を札の間の中心へずらす
  camera.setViewOffset(innerWidth, innerHeight, -(ml - mr) / 2, 0, innerWidth, innerHeight)
  camera.updateProjectionMatrix()
}
addEventListener('resize', resize)
resize()

let lastW = W
function frame() {
  requestAnimationFrame(frame)
  if (W !== lastW) {
    lastW = W
    resize()
  }
  const m = mouseOff() ? null : mouseOnBoard()
  const p = state?.tanks.find(t => t.kind === 'player')
  reticle.visible = !!m
  aimLine.visible = !!(m && p?.alive)
  if (m) reticle.position.copy(at(m[0], m[1], 0.02))
  if (m && p?.alive) {
    aimLine.geometry.setFromPoints([at(p.x, p.y, 0.2), at(m[0], m[1], 0.02)])
    aimLine.computeLineDistances()
  }
  renderer.render(scene, camera)
}
frame()
