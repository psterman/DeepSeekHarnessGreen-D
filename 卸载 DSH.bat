@echo off
chcp 936 >nul
title 卸载 DSH
cd /d "%~dp0"
echo 正在准备卸载 DSH，会先结束占用的进程，请稍等...
if not exist "%~dp0unins000.exe" (
    echo [错误] 没找到卸载程序 unins000.exe，可能已经卸载过了。
    pause
    exit /b 1
)
start "" /wait "%~dp0unins000.exe"
exit /b 0
