#!/bin/bash
# build_mac_app.sh — 在 Apple Silicon Mac 上一键构建 YuE2 Mac Manager 的 .app 与 .dmg（默认未签名自用版）。
#
# 用法：
#   bash build_mac_app.sh
#   ./build_mac_app.sh
#   sh build_mac_app.sh
#
# 兼容性：仅使用 bash 3.2（macOS 自带 /bin/bash）支持的语法；
# 不使用 ${BASH_SOURCE[0]}、数组关联、${var^^}、mapfile 等新特性，
# 因此在 sh / zsh 下调用也不会出现 bad substitution。
#
# 可选环境变量：
#   PYTHON_BIN                指定带 tkinter 的原生 arm64 python3（默认 python3）
#   PIP_INDEX_URL             构建期 PyInstaller 的 pip 源（默认清华 PyPI 镜像）
#   BUILD_FALLBACK_TO_OFFICIAL=0  关闭 pip 镜像失败后回退官方 PyPI（默认 1，开启）
set -euo pipefail

# 定位脚本所在目录：优先 $0，回退到 BASH_SOURCE，最后回退到当前目录。
# 不使用 ${BASH_SOURCE[0]}，以兼容 bash 3.2 与 sh/zsh 调用。
SCRIPT_SOURCE="$0"
if [ -n "${BASH_SOURCE+x}" ]; then
  SCRIPT_SOURCE="${BASH_SOURCE}"
fi
ROOT="$(cd "$(dirname "$SCRIPT_SOURCE")" 2>/dev/null && pwd || pwd)"
if [ ! -f "$ROOT/yue2_mac_manager.py" ]; then
  ROOT="$(pwd)"
fi
APP_NAME="YuE2 Mac Manager"
DIST_DIR="$ROOT/dist"
BUILD_ROOT="$ROOT/build"
PYI_WORK="$BUILD_ROOT/pyinstaller"
STAGE_DIR="$BUILD_ROOT/dmg-stage"
VENV_DIR="$ROOT/.build-venv"
APP_PATH="$DIST_DIR/$APP_NAME.app"
DMG_PATH="$DIST_DIR/$APP_NAME.dmg"
SOURCE="$ROOT/yue2_mac_manager.py"
BRIDGE="$ROOT/mlx_yue_http_server.py"
APP_ICON="$ROOT/AppIcon.icns"
PNG_ICON="$ROOT/AppIcon_1024.png"
REQ="$ROOT/requirements-dev.txt"
PYTHON_BIN="${PYTHON_BIN:-python3}"
PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"
BUILD_FALLBACK_TO_OFFICIAL="${BUILD_FALLBACK_TO_OFFICIAL:-1}"

step() { printf '\n==> %s\n' "$*"; }
fail() { printf '\n[构建失败] %s\n' "$*" >&2; exit 1; }

# 取第 N 个命令行参数（bash 3.2 没有 ${var^^} 等写法，这里显式实现）。
lower() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]'; }

step "检查宿主机与源码"
if [ "$(uname -s)" != "Darwin" ]; then
  fail "本脚本只能在 macOS 上生成真正的 .app / .dmg（当前系统：$(uname -s)）。Windows 工作区阶段不执行 Mac 构建。"
fi
if [ "$(uname -m)" != "arm64" ]; then
  fail "需要 Apple Silicon（arm64）Mac；当前 uname -m = $(uname -m)。"
fi
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  fail "未找到 $PYTHON_BIN。请安装原生 arm64 Python 3 并确保包含 tkinter。"
fi
PY_VER="$("$PYTHON_BIN" -c 'import sys; print(".".join(map(str, sys.version_info[:3])))')"
PY_ARCH="$("$PYTHON_BIN" -c 'import platform; print(platform.machine())')"
if [ "$PY_ARCH" != "arm64" ]; then
  fail "$PYTHON_BIN 的架构为 $PY_ARCH（可能是 Rosetta x86_64）。请用原生 arm64 Python 3 构建。"
fi
if ! "$PYTHON_BIN" -c 'import tkinter' >/dev/null 2>&1; then
  fail "$PYTHON_BIN 缺少 tkinter。请改用带 Tk 支持的原生 arm64 Python 3（也可运行 $PYTHON_BIN -m tkinter 自检；本脚本不自动安装 Tk 或 Python，避免改动系统环境）。"
fi
for f in "$SOURCE" "$BRIDGE" "$APP_ICON" "$PNG_ICON" "$REQ" "$ROOT/README.md" "$ROOT/REMOTE_USAGE_FOR_AGENTS.md"; do
  [ -f "$f" ] || fail "缺少构建所需文件：$f"
done
command -v hdiutil >/dev/null 2>&1 || fail "未找到 hdiutil（macOS 自带工具）。"
command -v ditto >/dev/null 2>&1 || fail "未找到 ditto（macOS 自带工具）。"
echo "Shell：${BASH_VERSION:-sh}"
echo "Python：$PYTHON_BIN（$PY_VER，$PY_ARCH）"

step "准备隔离构建环境并安装 PyInstaller"
if [ ! -x "$VENV_DIR/bin/python" ]; then
  "$PYTHON_BIN" -m venv "$VENV_DIR" || fail "创建 .build-venv 失败。"
fi
VENV_PY="$VENV_DIR/bin/python"
PIP_SOURCE="$PIP_INDEX_URL"
if "$VENV_PY" -m pip install --disable-pip-version-check --upgrade pip --index-url "$PIP_INDEX_URL"; then
  echo "pip 已通过源安装/更新：$PIP_INDEX_URL"
else
  echo "镜像源 pip 自更新失败，将尝试继续使用当前 pip。" >&2
fi
if "$VENV_PY" -m pip install --disable-pip-version-check --index-url "$PIP_INDEX_URL" -r "$REQ"; then
  echo "PyInstaller 安装成功（源：$PIP_INDEX_URL）"
else
  if [ "$(lower "$BUILD_FALLBACK_TO_OFFICIAL")" = "1" ]; then
    echo "镜像源安装 PyInstaller 失败，回退官方 PyPI：https://pypi.org/simple" >&2
    "$VENV_PY" -m pip install --disable-pip-version-check --index-url https://pypi.org/simple -r "$REQ" \
      || fail "PyInstaller 安装失败（国内镜像与官方源均失败）。请检查网络或手动设置 PIP_INDEX_URL。"
    PIP_SOURCE="https://pypi.org/simple"
  else
    fail "PyInstaller 安装失败（源：$PIP_INDEX_URL），且 BUILD_FALLBACK_TO_OFFICIAL=0 禁止回退。"
  fi
fi
echo "构建期依赖来源：$PIP_SOURCE"
"$VENV_PY" -m PyInstaller --version || fail "PyInstaller 不可用。"

step "清理上次构建产物"
mkdir -p "$DIST_DIR" "$BUILD_ROOT"
rm -rf "$PYI_WORK" "$STAGE_DIR" "$APP_PATH" "$DMG_PATH"
rm -f "$BUILD_ROOT/$APP_NAME.spec"

step "PyInstaller 生成 $APP_NAME.app"
"$VENV_PY" -m PyInstaller \
  --noconfirm --clean --windowed \
  --icon "$APP_ICON" \
  --name "$APP_NAME" \
  --distpath "$DIST_DIR" \
  --workpath "$PYI_WORK" \
  --specpath "$BUILD_ROOT" \
  --paths "$ROOT" \
  --add-data "$BRIDGE:." \
  --add-data "$PNG_ICON:." \
  "$SOURCE" \
  || fail "PyInstaller 构建失败。"
[ -d "$APP_PATH" ] || fail "未生成预期应用：$APP_PATH"
[ -x "$APP_PATH/Contents/MacOS/$APP_NAME" ] || fail "应用可执行文件缺失：$APP_PATH/Contents/MacOS/$APP_NAME"

step "组装 DMG 暂存目录（应用 + Applications 快捷方式）"
mkdir -p "$STAGE_DIR"
ditto "$APP_PATH" "$STAGE_DIR/$APP_NAME.app"
rm -f "$STAGE_DIR/Applications"
ln -s /Applications "$STAGE_DIR/Applications"

step "hdiutil 生成压缩 DMG"
hdiutil create \
  -volname "$APP_NAME" \
  -srcfolder "$STAGE_DIR" \
  -ov \
  -format UDZO \
  "$DMG_PATH" \
  || fail "hdiutil 生成 DMG 失败。"
[ -s "$DMG_PATH" ] || fail "DMG 文件不存在或为空：$DMG_PATH"

printf '\n构建完成：\n  %s\n  %s\n\n' "$APP_PATH" "$DMG_PATH"
printf '安装：打开 DMG，把 "%s" 拖入 Applications。首次打开未签名/隔离应用时请参考 README.md。\n' "$APP_NAME"
printf '也可检查：hdiutil verify "%s"\n' "$DMG_PATH"
