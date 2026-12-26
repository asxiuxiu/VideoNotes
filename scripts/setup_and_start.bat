@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0\.."

echo ==========================================
echo   帧记 VideoNotes 一键安装并启动
echo ==========================================

where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 python，请先从 https://www.python.org/downloads/ 安装 Python 3.10+，并勾选 Add to PATH。
  pause
  exit /b 1
)

where npm >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 npm，请先安装 Node.js 18+：https://nodejs.org/
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [1/4] 创建 Python 虚拟环境 .venv ...
  python -m venv .venv
  if errorlevel 1 (
    echo [错误] 创建虚拟环境失败。
    pause
    exit /b 1
  )
)

echo [2/4] 安装 Python 依赖 ...
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 (
  echo [提示] 默认源安装失败，尝试使用清华镜像源...
  .venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
)

if not exist "node_modules\electron\dist\electron.exe" (
  echo [3/4] 安装 Electron 与 npm 依赖 ...
  call npm install
  if not exist "node_modules\electron\dist\electron.exe" (
    echo 尝试离线缓存兜底脚本...
    .venv\Scripts\python.exe scripts\ensure_electron.py
  )
) else (
  echo [3/4] Electron 依赖已就绪，跳过 npm install。
)

echo [4/4] 启动帧记 VideoNotes ...
start "" "node_modules\electron\dist\electron.exe" "."
endlocal
