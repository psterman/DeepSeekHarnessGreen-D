@echo off
chcp 936 >nul
title DSH 桌面客户端版
cd /d "%~dp0"
echo 正在启动 DSH 桌面客户端版（独立窗口），第一次启动要下载组件，请耐心等待...
if exist "%~dp0DSH_Launcher.exe" (
    start "" "%~dp0DSH_Launcher.exe" --start-desktop
    exit /b 0
)
echo [错误] 没找到 DSH_Launcher.exe，安装可能不完整，请重新安装。
pause
exit /b 1
