@echo off
setlocal
title DSH 网页版启动器
cd /d "%~dp0"

rem ================================================================
rem  DSH 网页版启动器
rem  1) 先把 config.json 的 open_method 写成 browser, 否则 launcher 会按
rem     安装时的 desktop 走桌面分支, 浏览器不会自动弹出;
rem  2) 再拉起 launcher.py --start, 由 launcher 负责显示进度、等待就绪
rem     并打开带 token 的地址。
rem  (v5: 旧版自己轮询端口硬等 300 秒, 首启装插件实测需 385 秒, 必然先弹
rem   「服务启动超时」再卡在 pause, 该重复逻辑已移除)
rem  注意: 必须用 python.exe 而非 pythonw.exe —— dsh 依赖启动器保持 stdin
rem   管道打开, pythonw 下 stdout 为 None 会让启动器提前退出并带走服务。
rem ================================================================

if not exist "%~dp0runtime\python\python\python.exe" goto :fallback

"%~dp0runtime\python\python\python.exe" -c "import json,io;p=r'%~dp0config.json';d=json.load(io.open(p,encoding='utf-8'));d['open_browser']=True;io.open(p,'w',encoding='utf-8',newline=chr(10)).write(json.dumps(d,ensure_ascii=False,indent=2))" >nul 2>&1

start "" /min "%~dp0runtime\python\python\python.exe" "%~dp0launcher.py" --start-browser
exit /b 0

:fallback
if exist "%~dp0start.bat" (
    start "" "%~dp0start.bat"
    exit /b 0
)
echo [ERROR] 未找到运行环境, 请重新安装 DeepSeek Harness。
pause
exit /b 1
