@echo off
chcp 936 >nul
title 停止 DSH 服务
cd /d "%~dp0"
echo 正在停止 DSH 后台服务...
if exist "%~dp0stop.bat" (
    call "%~dp0stop.bat"
    exit /b 0
)
taskkill /f /im DSH_Launcher.exe >nul 2>&1
echo 已尝试结束 DSH 启动器进程。
pause
exit /b 0
