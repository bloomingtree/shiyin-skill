#!/usr/bin/env sh
# Shiyin Skill installer for macOS / Linux.
# Usage: ./install.sh [PYTHON]
set -eu

REPO_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SHIYIN_PY="${REPO_DIR}/scripts/shiyin.py"
PY="${1:-${SHIYIN_PYTHON:-}}"

if [ -z "${PY}" ]; then
  for candidate in python3.11 python3.10 python3; do
    if command -v "${candidate}" >/dev/null 2>&1; then
      if "${candidate}" -c "import librosa" >/dev/null 2>&1; then
        PY="${candidate}"
        break
      fi
    fi
  done
fi

if [ -z "${PY}" ] || ! command -v "${PY}" >/dev/null 2>&1; then
  echo "没有找到带 librosa 的 Python 3.10/3.11。"
  echo "先安装依赖：python3.11 -m pip install -r requirements.txt"
  echo "然后重跑：./install.sh /path/to/python3.11"
  exit 1
fi

echo "==> 检查依赖"
if ! "${PY}" -c "import librosa, numpy, scipy" >/dev/null 2>&1; then
  echo "缺少 librosa / numpy / scipy，请先："
  echo "  ${PY} -m pip install -r \"${REPO_DIR}/requirements.txt\""
  exit 1
fi
if ! "${PY}" -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('basic_pitch') else 1)"; then
  echo "提示：未安装 basic-pitch，音符转写会被跳过（可选）。"
fi

echo "==> 写入配置"
"${PY}" "${SHIYIN_PY}" config --init --set "python=${PY}" >/dev/null
"${PY}" "${SHIYIN_PY}" config

LINK_DIR="${HOME}/.agents/skills"
LINK="${LINK_DIR}/shiyin"
echo "==> 链接技能目录"
mkdir -p "${LINK_DIR}"
if [ -L "${LINK}" ]; then
  ln -sfn "${REPO_DIR}" "${LINK}"
elif [ -e "${LINK}" ]; then
  echo "已存在且不是软链接，跳过：${LINK}"
else
  ln -s "${REPO_DIR}" "${LINK}"
fi

echo "==> 自检"
"${PY}" "${SHIYIN_PY}" doctor || true

echo ""
echo "安装完成："
echo "  & \"${LINK}/bin/shiyin\" analyze \"/path/to/song.mp3\""
echo "  & \"${LINK}/bin/shiyin\" view"
