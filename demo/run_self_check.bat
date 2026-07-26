@echo off
chcp 65001 >nul 2>&1
cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

echo 请先保持 start.bat 启动的服务正在运行。
echo 正在执行 AI安全哨兵功能自检...
echo.

"%PY%" self_check.py

echo.
pause
