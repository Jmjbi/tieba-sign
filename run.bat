@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
  echo [ERROR] 未在 PATH 中找到 Python，请先安装 Python 3.10+ 并加入 PATH。
  pause
  exit /b 1
)

python -c "import requests, PySide6" >nul 2>&1
if errorlevel 1 (
  echo 正在安装依赖 ...
  python -m pip install -r requirements.txt
)

start "" pythonw tieba_sign_gui.py
exit /b 0
