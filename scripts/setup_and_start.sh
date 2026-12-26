#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/.."

echo "=========================================="
echo "  帧记 VideoNotes 一键安装并启动"
echo "=========================================="

PYBIN=$(command -v python3 || command -v python || true)
if [ -z "$PYBIN" ]; then
  echo "[错误] 未找到 python3，请先安装 Python 3.10+（macOS 可用 brew install python）。"
  exit 1
fi

if ! command -v npm >/dev/null 2>&1; then
  echo "[错误] 未找到 npm，请先安装 Node.js 18+。"
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "[1/4] 创建 Python 虚拟环境 .venv ..."
  "$PYBIN" -m venv .venv
fi

echo "[2/4] 安装 Python 依赖 ..."
.venv/bin/python -m pip install -r requirements.txt

if [ ! -f "node_modules/.bin/electron" ] && [ ! -d "node_modules/electron" ]; then
  echo "[3/4] 安装 Electron 与 npm 依赖 ..."
  npm install
else
  echo "[3/4] npm 依赖已就绪，跳过 npm install。"
fi

echo "[4/4] 启动帧记 VideoNotes ..."
exec npm start
