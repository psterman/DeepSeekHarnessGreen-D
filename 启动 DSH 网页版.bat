@echo off
chcp 936 >nul
title DSH 网页版
cd /d "%~dp0"
echo 正在启动 DSH 网页版（浏览器打开），第一次启动要下载组件，请耐心等待...
if exist "%~dp0open_web.bat" (
    call "%~dp0open_web.bat"
    exit /b 0
)
echo [错误] 没找到 open_web.bat，安装可能不完整，请重新安装。
pause
exit /b 1
