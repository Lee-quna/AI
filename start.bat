@echo off
chcp 65001 >nul 2>&1
title AI安全哨兵 - 工地安全智能系统
cd /d "%~dp0"

echo ============================================================
echo   AI安全哨兵 - 工地安全智能系统
echo ============================================================
echo.
echo 正在启动服务...
echo 访问地址: http://127.0.0.1:5001
echo 按 Ctrl+C 可以停止服务
echo.

python start_server.py

echo.
echo 服务已停止
pause
