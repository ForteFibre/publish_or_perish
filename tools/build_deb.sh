#!/bin/bash
# publish_or_perish と publish_or_perish_answers の .deb (ROS 2 Jazzy, Ubuntu 24.04) を作る.
# ROS 2 Jazzy の入った Ubuntu 24.04 の中で, root で実行する. CI (.github/workflows/release.yml) と手元で同じものを使う.
#
#   手元 (Docker):
#     docker run --rm -v "$PWD":/src:ro -v "$PWD/deb":/out -e HOST_UID="$(id -u)" ros:jazzy-ros-base \
#       bash /src/tools/build_deb.sh /out
#   出来るもの: <出力先>/ros-jazzy-publish-or-perish_<版>-0noble_<CPU>.deb と
#               <出力先>/ros-jazzy-publish-or-perish-answers_<版>-0noble_<CPU>.deb
#
# 手順: ソースを写す → 画面 (web/dist) を作る → rosdep で依存を入れる → bloom-generate rosdebian → fakeroot debian/rules binary
# このスクリプトがするのは, 画面を作ることと bloom を呼ぶことだけ. あとは普通の bloom の .deb と同じ.
# mujoco の同梱は CMake の中 (publish_or_perish/cmake/vendor_mujoco.cmake) で PyPI から取る (ネットワークが要る).
# リポジトリの中には何も書かない (作業用の場所は終わったら消す).
#
# 環境変数:
#   NODE_MAJOR  画面を作る Node.js の版 (既定 24. web/Dockerfile と同じ)
#   HOST_UID    出来た .deb の持ち主にする利用者の番号 (Docker で手元に書き出すとき)
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:-$ROOT/deb}
NODE_MAJOR=${NODE_MAJOR:-24}
ROS_DISTRO=${ROS_DISTRO:-jazzy}
export DEBIAN_FRONTEND=noninteractive

WORK=$(mktemp -d /tmp/pop-deb.XXXXXX)
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT"

echo "== 道具を入れる"
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  python3-bloom python3-rosdep fakeroot debhelper dpkg-dev curl ca-certificates xz-utils >/dev/null

echo "== Node.js ${NODE_MAJOR} を入れる (画面のビルドだけに使う)"
NODE_DIST=https://nodejs.org/dist/latest-v${NODE_MAJOR}.x
case "$(uname -m)" in
  x86_64) NODE_ARCH=x64 ;;
  aarch64) NODE_ARCH=arm64 ;;
  *) echo "Node.js を用意していない CPU: $(uname -m)" >&2; exit 1 ;;
esac
curl -fsSL "$NODE_DIST/SHASUMS256.txt" -o "$WORK/SHASUMS256.txt"
NODE_TAR=$(awk -v a="linux-${NODE_ARCH}.tar.xz" '$2 ~ a"$" {print $2}' "$WORK/SHASUMS256.txt")
curl -fsSL "$NODE_DIST/$NODE_TAR" -o "$WORK/$NODE_TAR"
(cd "$WORK" && grep " $NODE_TAR\$" SHASUMS256.txt | sha256sum -c - >/dev/null)
tar -xJf "$WORK/$NODE_TAR" -C "$WORK"
NODE_BIN="$WORK/${NODE_TAR%.tar.xz}/bin"
export PATH="$NODE_BIN:$PATH"
export COREPACK_ENABLE_DOWNLOAD_PROMPT=0
corepack enable --install-directory "$NODE_BIN"

echo "== ソースを写す"
mkdir -p "$WORK/src"
cp -a "$ROOT/publish_or_perish" "$ROOT/publish_or_perish_answers" "$WORK/src/"
# 手元のビルドの残り (node_modules, web/dist) は使わない
rm -rf "$WORK/src/publish_or_perish/web/node_modules" "$WORK/src/publish_or_perish/web/dist"
find "$WORK/src/publish_or_perish/web/packages" -maxdepth 2 -name node_modules -type d -exec rm -rf {} +

echo "== 画面 (web/dist) を作る"
(cd "$WORK/src/publish_or_perish/web" && pnpm install --frozen-lockfile && pnpm test && pnpm build)
test -f "$WORK/src/publish_or_perish/web/dist/index.html"
rm -rf "$WORK/src/publish_or_perish/web/node_modules"

echo "== rosdep で依存を入れる"
# publish_or_perish は publish_or_perish_answers に依存するが, rosdistro には無いので手元の規則で引く
mkdir -p /etc/ros/rosdep/sources.list.d
printf 'publish_or_perish_answers:\n  ubuntu: [ros-%s-publish-or-perish-answers]\n' "$ROS_DISTRO" >"$WORK/pop-rosdep.yaml"
echo "yaml file://$WORK/pop-rosdep.yaml" >/etc/ros/rosdep/sources.list.d/50-publish-or-perish.list
[ -f /etc/ros/rosdep/sources.list.d/20-default.list ] || rosdep init >/dev/null
rosdep update --rosdistro "$ROS_DISTRO" >/dev/null
# 自分たちの 2 つは入れない (これから作る)
rosdep install --from-paths "$WORK/src" --ignore-src --rosdistro "$ROS_DISTRO" -y -q \
  --skip-keys publish_or_perish_answers >/dev/null

build_one() {
  local pkg=$1
  echo "== ${pkg} の .deb を作る"
  cd "$WORK/src/$pkg"
  bloom-generate rosdebian --ros-distro "$ROS_DISTRO" >/dev/null
  # テストは .deb を作るときに回さない (画面のテストは上で回した)
  DEB_BUILD_OPTIONS=nocheck fakeroot debian/rules binary >"$WORK/$pkg.build.log" 2>&1 || {
    tail -60 "$WORK/$pkg.build.log"
    return 1
  }
}
build_one publish_or_perish_answers
build_one publish_or_perish

cp "$WORK"/src/ros-"$ROS_DISTRO"-publish-or-perish*.deb "$OUT/"
if [ -n "${HOST_UID:-}" ]; then chown "$HOST_UID" "$OUT"/*.deb; fi
echo "== 出来た .deb"
for f in "$OUT"/*.deb; do
  echo "$(basename "$f")  $(du -h "$f" | cut -f1)"
  dpkg-deb -f "$f" Depends Installed-Size | sed 's/^/  /'
done
