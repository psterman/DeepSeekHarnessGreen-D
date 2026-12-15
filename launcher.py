# -*- coding: utf-8 -*-
"""
DeepSeek Harness 桌面绿色整合版启动器 (Python 标准库实现, 无第三方依赖)

作用:
    1. 自动检测 / 下载便携版 Node.js 到 runtime/node
    2. 自动在 runtime/dsh 下本地安装 @deepseek-ai/dsh 包
    3. 启动 dsh web 本地服务, 并按默认打开方式打开界面 (独立桌面窗口/网页窗口)
    4. 提供 tkinter 图形界面 (启动 / 停止 / 桌面窗口 / 网页窗口 / 日志)
    5. 所有数据 (Node, dsh, DSH_HOME) 都放在本目录 runtime 下, 完全绿色便携
    6. WebUI 单页面去重: 向前端注入心跳脚本, 自动打开时检测到界面已打开就不再重复
       打开新页面; 手动点「打开界面」不受此限制, 必定打开新页面

用法:
    python launcher.py           # 启动图形界面 (默认)
    python launcher.py --silent-install --progress-file <json路径> [--port 3080]
                                 # 静默安装: 全程无界面, 进度逐行写 JSON (供安装包调用)
    python launcher.py --start   # 无界面模式: 准备环境 + 后台启动服务 + 按设置里勾选的界面打开
                                 # (桌面端 / 网页版可并列勾选, 两个都勾就两个都打开)
    python launcher.py --start-desktop   # 无界面模式: 只打开桌面客户端版
    python launcher.py --start-browser   # 无界面模式: 只打开网页版
    python launcher.py --stop    # 停止服务
    python launcher.py --purge-session <会话ID>   # 永久删除一个会话 (需先停止服务)
    python launcher.py --purge-archived           # 永久删除所有已归档会话 (需先停止服务)
    python launcher.py --restore-session <会话ID> # 复原(取消归档)一个会话 (需先停止服务)
    python launcher.py --install-plugin <本地插件目录或npm包名>  # 安装插件 (重启服务后生效)
    python launcher.py --remove-plugin <包名>     # 移除插件 (重启服务后生效)
"""

import os
import sys
import json
import time
import re
import shutil
import socket
import struct
import hashlib
import zlib
import base64
import tempfile
import webbrowser
import threading
import subprocess
# Windows 下所有子进程统一隐藏控制台窗口, 避免启动/停止时 cmd 黑框闪关
# (subprocess.run / call / Popen 均接受 creationflags, 非 Windows 自动为 0)
_SUBPROC_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
import urllib.request
import urllib.parse
import zipfile
import tarfile
import ssl
import http.server
import secrets
import ctypes
from ctypes import wintypes
import i18n

# ---------------------------------------------------------------------------
# 常量与路径
# ---------------------------------------------------------------------------
def get_base_dir():
    """程序根目录: 源码模式取脚本所在目录, 打包为 exe 后取 exe 所在目录
    (PyInstaller 的 onefile 模式下 __file__ 指向临时解压目录 _MEIPASS, 不能作为基准)"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


BASE_DIR = get_base_dir()                              # 程序根目录
RUNTIME_DIR = os.path.join(BASE_DIR, "runtime")        # 运行时目录
NODE_DIR = os.path.join(RUNTIME_DIR, "node")           # 便携 Node 目录
PYTHON_DIR = os.path.join(RUNTIME_DIR, "python")       # 内置便携 Python 目录
DSH_DIR = os.path.join(RUNTIME_DIR, "dsh")             # dsh 本地安装目录
DSH_HOME_DIR = os.path.join(RUNTIME_DIR, "dsh-home")   # dsh 数据目录(会话/配置)
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")    # 配置文件
PID_FILE = os.path.join(RUNTIME_DIR, "server.pid")     # 服务进程号文件
LOG_FILE = os.path.join(RUNTIME_DIR, "server.log")     # 服务运行日志
# pip 下载缓存目录: 默认 pip 会写到 %LOCALAPPDATA%\pip\Cache (C 盘), 与"整目录便携"冲突;
# 给所有 pip install 显式带 --cache-dir, 缓存留在绿色目录内, 拷走/删除都不影响系统盘。
PIP_CACHE_DIR = os.path.join(RUNTIME_DIR, "pip-cache")  # pip 下载缓存目录


def get_icon_path():
    """图标文件路径 (DSH_Launcher.ico, 绿色小鲸鱼):
    打包为 exe 后图标经 --add-data 打进临时解压目录 _MEIPASS, 源码模式在程序根目录。
    找不到时返回 None, 由调用方优雅降级到默认图标。"""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidate = os.path.join(meipass, "DSH_Launcher.ico")
            if os.path.exists(candidate):
                return candidate
    candidate = os.path.join(BASE_DIR, "DSH_Launcher.ico")
    return candidate if os.path.exists(candidate) else None


# 主窗口标题 (单实例检测时按此标题查找已运行窗口, 与 run_gui 中 root.title 保持一致)
WINDOW_TITLE = "DeepSeek Harness 桌面绿色整合版启动器"
# 单实例互斥量名称 (exe 版与源码版共用同名, 保证全局只允许一个启动器实例)
SINGLE_INSTANCE_MUTEX = "DSH_Launcher_GreenPortable_SingleInstance"
ERROR_ALREADY_EXISTS = 183              # CreateMutexW 返回该错误码表示互斥量已存在
_SINGLE_INSTANCE_MUTEX_HANDLE = None    # 模块级持有互斥量句柄, 防止被 GC 提前释放

# 桌面版 (desktop-shell.py) 是"固定单实例程序"的身份标记常量:
# 它启动时把自身 PID 写入 desktop_shell.pid, launcher 读该文件 + 校验进程存活即判定其在线,
# 用于排重, 不再依赖 WebUI 心跳 (网页版才需要心跳)。窗口标题与 desktop-shell.py 保持一致。
DESKTOP_WINDOW_TITLE = "DeepSeek Harness 桌面版"
DESKTOP_SHELL_PID_FILE = os.path.join(RUNTIME_DIR, "desktop_shell.pid")
STILL_ACTIVE = 259          # GetExitCodeProcess 返回该值表示进程仍在运行
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _acquire_single_instance(mutex_name=SINGLE_INSTANCE_MUTEX):
    """创建命名互斥量实现单实例 (2026-08-16):
    返回 (句柄, is_new_instance)。
    - is_new_instance=True  : 本实例是第一个, 应继续正常启动;
    - is_new_instance=False : 已有实例在运行, 调用方应激活旧窗口后退出。
    句柄必须由调用方在程序整个生命周期内持有 (存到模块级
    _SINGLE_INSTANCE_MUTEX_HANDLE), 否则 Python 释放句柄后互斥量对象
    消失, 之后再开的实例会误判为第一个, 单实例形同虚设。
    创建失败(句柄为 0, 极罕见)时降级放行, 仅失去单实例保证, 不影响启动。"""
    kernel32 = ctypes.windll.kernel32
    # 显式设置函数签名, 避免 64 位系统下句柄/返回值被 ctypes 截断
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.GetLastError.restype = ctypes.c_ulong
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.CreateMutexW(None, False, mutex_name)   # 默认安全属性 + 不初始占有
    if not handle:
        return None, True   # 创建失败(罕见), 降级放行
    error_code = kernel32.GetLastError()
    if error_code == ERROR_ALREADY_EXISTS:
        return handle, False   # 已有实例在运行
    return handle, True        # 本实例是第一个


def _activate_existing_launcher(window_title=WINDOW_TITLE):
    """把已运行的启动器窗口调到前台并恢复显示 (2026-08-16):
    覆盖两种状态: 正常显示 (被遮挡/最小化到任务栏/托盘图标在但窗口最小化)。
    新实例是当前前台进程, 可合法将前台让给旧窗口,
    故 SetForegroundWindow 通常有效, 再以 BringWindowToTop 兜底。"""
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    hwnd = user32.FindWindowW(None, window_title)
    if not hwnd:
        return False
    user32.ShowWindow(hwnd, 9)   # SW_RESTORE=9: 同时恢复最小化与隐藏(withdraw)状态
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)
    return True

# 启动器主窗口尺寸 (2026-11-01):
# 默认值只用于首次启动; 用户点「保存设置」时会把当时窗口尺寸记进 config.json,
# 保存时下限固定为主窗口最小尺寸 (避免窗口小到看不清内容), 不限制最大值。
LAUNCHER_WINDOW_DEFAULT_WIDTH = 1160
LAUNCHER_WINDOW_DEFAULT_HEIGHT = 780
LAUNCHER_WINDOW_MIN_WIDTH = 1000
LAUNCHER_WINDOW_MIN_HEIGHT = 660
# 桌面窗口默认尺寸 (desktop-shell.py 读取同名字段; 同样只限制下限, 不限制上限)
DESKTOP_WINDOW_DEFAULT_WIDTH = 1200
DESKTOP_WINDOW_DEFAULT_HEIGHT = 800

# 默认配置 (用户可在 config.json 中覆盖)
DEFAULT_CONFIG = {
    "mirror": "auto",            # 镜像: auto=自动检测 / cn=国内 / official=官方
    "node_version": "24.22.3",   # 便携 Node 版本号 (24.x LTS; dsh 0.2.3-alpha.2+ 要求 >= 24.22.3)
    "python_version": "3.10.20", # 内置便携 Python 版本号 (python-build-standalone)
    "python_release": "20260807",# python-build-standalone 发布标签(日期)
    "dsh_port": 3080,            # dsh web 服务端口
    "dsh_host": "127.0.0.1",     # dsh web 服务绑定地址: "127.0.0.1"=仅本机 / "0.0.0.0"=局域网可访问
    "dsh_require_auth": True,   # dsh web 认证开关: True=首次访问需 ?token=<launchToken> 换 Cookie (安全默认);
                                # False=关闭 token 认证, 直接裸地址即可打开 (仅保留 Host/Origin 围栏).
                                # 注意: 关闭后若绑定 0.0.0.0 局域网模式, 局域网内任何人可直接访问界面.
                                # 127.0.0.1 本机模式下关闭几乎无额外风险 (外部请求打不到 loopback).
    "trusted_hosts": [],         # 受信任主机列表 (host 或 host:port); 空=局域网模式自动信任全部局域网, 非空=只信任填写的
    "dsh_package": "@deepseek-ai/dsh",   # dsh 包名
    # 启动服务后是否自动打开 WebUI 页面 (False 则只启动服务, 需手动点「桌面窗口/网页窗口」)
    "auto_open_browser": True,
    # 打开的界面方式(旧字段): "desktop"=独立桌面窗口 / "browser"=系统浏览器网页窗口。
    # 2026-11-30 起仅为兼容旧 config.json 与 open_web.bat 保留, 实际生效值由下面两个
    # 并列开关推导 (见 resolve_open_targets); 保存设置时也会回写一个等价取值。
    "open_method": "desktop",
    # 打开方式并列开关 (2026-11-30, 需求「桌面端和网页版应该并列选择」):
    # 桌面端与网页版不再互斥二选一, 而是两个独立复选框——可只开桌面端、只开网页版,
    # 也可两个都勾(启动后两个界面都打开), 都不勾则只起服务不开界面。
    # None=尚未设置过, 启动时按旧 open_method 推导; 保存过一次设置后写 True/False。
    "open_desktop": None,
    "open_browser": None,
    # 安装时是否勾选了「同时安装桌面客户端版」: True=安装包同时装了桌面版依赖,
    # 向导完成页可让用户直接选择打开桌面版; 绿色包手工解压时为 False
    "desktop_client": False,
    # WebUI 页面心跳上报端口: 页面打开后会定期向该端口上报心跳,
    # 启动器据此判断"界面已打开"并避免重复打开新页面 (详见 UI_ALIVE_WINDOW)
    "ui_beacon_port": 3081,
    # 临时目录: 空=默认(runtime/tmp, 绿色便携); 高级用户可自定义为任意绝对路径
    # (注意: 若某会话的工作区包含该路径, dsh 的 Windows ACL 沙箱会拒绝)
    "tmp_dir": "",
    # 默认工作区: 空=自动解析(见 resolve_default_workspace, 不写死);
    # 高级用户可自定义为任意绝对路径, 若与临时目录冲突会自动回退并警告
    "default_workspace": "",
    # 多语言设置: "zh"=简体中文 / "en"=英文。启动时从 config.json 读取, 切换语言按钮会自动保存
    "language": "zh",
    # 最小化到任务栏时是否保留任务栏图标 (True=保留 / False=隐藏)。
    # 托盘图标始终常驻 (不受此开关影响); 只控制启动器主窗口最小化后的行为。
    # desktop-shell.py 的桌面窗口图标独立存在, 也不受此开关影响。
    "show_taskbar_on_minimize": True,
    # 升级 dsh 核心前是否自动备份当前版本到 runtime/backup (默认开启)。
    # 关闭后改为"直接覆盖安装": 升级更快、不额外占用磁盘, 但出问题时无法回退旧版。
    "auto_backup_on_dsh_upgrade": True,
    # 启动器主窗口尺寸 (点「保存设置」时记录当前尺寸; 下限=最小尺寸, 不限上限)
    "launcher_window_width": LAUNCHER_WINDOW_DEFAULT_WIDTH,
    "launcher_window_height": LAUNCHER_WINDOW_DEFAULT_HEIGHT,
    # 桌面窗口尺寸与最大化状态 (由 desktop-shell.py 在关闭窗口时写回;
    # 同样只限制下限, 不限制上限)
    "desktop_window_width": DESKTOP_WINDOW_DEFAULT_WIDTH,
    "desktop_window_height": DESKTOP_WINDOW_DEFAULT_HEIGHT,
    "desktop_window_maximized": False,
    # 注: 绿色版版本号统一以 GREEN_VERSION 常量为准 (唯一来源, 见 green_local_version)。
    # 曾把 "green_version" 默认值写在这里, 发布新版本时与常量不同步,
    # 导致本地一直显示旧版本号并反复提示更新 (见 DEV_NOTES 需求 #20)。
    # 用户如需特殊覆盖, 可直接在 config.json 里显式写 "green_version" 字段。
}

def resolve_open_targets(config):
    """把「桌面端 / 网页版」两个并列开关解析成待打开的界面列表 (2026-11-30)。

    返回 ["desktop"] / ["browser"] / ["desktop", "browser"] / []。
    - 两个新开关(open_desktop/open_browser)都还是 None(旧配置)时, 按旧 open_method 推导,
      保证老 config.json 升级后行为不变。
    - 两个开关都是 False 时返回空列表 = 只起服务、不开界面。
    """
    desktop_flag = config.get("open_desktop", None)
    browser_flag = config.get("open_browser", None)
    if desktop_flag is None and browser_flag is None:
        legacy = str(config.get("open_method", "desktop") or "desktop").strip().lower()
        if legacy == "both":
            return ["desktop", "browser"]
        if legacy == "browser":
            return ["browser"]
        return ["desktop"]
    targets = []
    if desktop_flag:
        targets.append("desktop")
    if browser_flag:
        targets.append("browser")
    return targets


def open_targets_to_legacy(targets):
    """把并列开关的结果折算成旧 open_method 取值, 供 open_web.bat / 旧逻辑读取。"""
    targets = list(targets or [])
    if len(targets) >= 2:
        return "both"
    if targets:
        return targets[0]
    return "none"


# 各平台 Node 压缩包的文件名规则 (node-v{version}-{platform}-{arch}.{ext})
NODE_PLATFORM = {
    "win32": "win-x64",
    "darwin": "darwin-x64",
    "linux": "linux-x64",
}[sys.platform if sys.platform in ("win32", "darwin", "linux") else "linux"]
NODE_ARCHIVE_EXT = ".zip" if sys.platform == "win32" else ".tar.gz"

# 下载源 (国内镜像 / 官方源)
NODE_URL_TEMPLATE = {
    "cn": "https://registry.npmmirror.com/-/binary/node/v{version}/node-v{version}-{platform}{ext}",
    "official": "https://nodejs.org/dist/v{version}/node-v{version}-{platform}{ext}",
}
NPM_REGISTRY = {
    "cn": "https://registry.npmmirror.com",
    "official": "https://registry.npmjs.org",
}

# 内置便携 Node 的最低版本 (2026-11-22): dsh 0.2.3-alpha.2 的 engines 要求 24.x 系列 >= 24.22.3
# (26.x 系列要求 >= 26.13.1; 版本比较按数字元组, 26.x 天然高于此下限, 不会被误判)。
# 启动时 prepare_node 会读取实际 node --version, 低于该版本就自动升级到 config.node_version。
# 老用户的 config.json 会被更新程序保留 (不覆盖), 所以不能只靠改默认值让老用户升级。
NODE_MIN_VERSION = "24.22.3"


def parse_version_tuple(version_text):
    """把 "24.22.1" / "v24.22.1" 这类版本号转成 (24, 22, 1) 整数元组, 无法解析返回 None。
    只取前三段数字, 便于不同长度版本号比较; 用于 Node 版本判断, 不做通用 semver 解析。"""
    text = str(version_text or "").strip()
    if text.startswith("v"):
        text = text[1:]
    parts = text.split(".")
    if len(parts) < 2:
        return None
    numbers = []
    for part in parts[:3]:
        digits = ""
        for character in part:
            if character.isdigit():
                digits += character
            else:
                break
        if digits == "":
            return None
        numbers.append(int(digits))
    while len(numbers) < 3:
        numbers.append(0)
    return tuple(numbers)

# 内置便携 Python 下载源 (python-build-standalone, 完整发行自带 tkinter)
# 文件名规则: cpython-{version}+{release}-x86_64-pc-windows-msvc-install_only.tar.gz
# 2026-11-12: 由"单一国内镜像 + GitHub"扩为"国内镜像 + 两个 GitHub 加速代理 + 官方",
# 因为 python-build-standalone 的产物只发布在 GitHub Release, 国内直连/单镜像在部分
# 网络下会 SSL 握手失败或长时间 0 字节 (用户反馈其他机器一直下载失败)。
# 三个国内可用源的 Content-Length 均为 39634596 字节, 内容一致, 可互为备份。
PYTHON_ARCHIVE_TEMPLATE = "cpython-{version}+{release}-x86_64-pc-windows-msvc-install_only.tar.gz"
PYTHON_URL_TEMPLATE = {
    # 南京大学 GitHub Release 镜像 (整包同步, 速度最快, 但个别网络会 SSL 握手失败)
    "cn": "https://mirror.nju.edu.cn/github-release/astral-sh/python-build-standalone/{release}/{archive}",
    # GitHub 加速代理: 直接把原始 GitHub 下载地址拼在域名后面, 支持 Range/断点
    "proxy1": "https://gh-proxy.com/https://github.com/astral-sh/python-build-standalone/releases/download/{release}/{archive}",
    "proxy2": "https://ghproxy.net/https://github.com/astral-sh/python-build-standalone/releases/download/{release}/{archive}",
    # 官方源最后兜底 (海外网络/代理环境可用)
    "official": "https://github.com/astral-sh/python-build-standalone/releases/download/{release}/{archive}",
}

# dsh 包的 bin 入口文件 (相对 DSH_DIR)
DSH_BIN_JS = os.path.join("node_modules", "@deepseek-ai", "dsh", "lib", "bin.js")

# 服务就绪检查的超时时间 (秒)
SERVER_READY_TIMEOUT = 120

# 默认 profile (插件管理的目标 profile, 对应 dsh --profile web)
DEFAULT_PROFILE = "web"

# 升级 dsh 后与新版核心不兼容的 bundle 插件黑名单 (自愈逻辑在 update_dsh 后自动移除):
# dshmarket 依赖已被新版 @deepseek-ai/dsh-settings 移除的 installSettingsSection 导出,
# 保留会拖垮整个插件树导致服务起不来 (2026-08-31 实测, 见 DEV_NOTES 避坑 45)。
# 其余未知的不兼容插件由冒烟启动验证 + 启动日志模式匹配自动定位移除。
UPGRADE_INCOMPATIBLE_BUNDLES = ["dshmarket"]

# ---- core bundles 常量 ----
# DSH v0.1.2-alpha.3 开始, profile 的 dsh.profile.bundles 必须显式列出
# 核心 bundle (不再由框架自动注入)。每个 profile 类型有固定的 core 组合:
#   - 所有 profile 都需要 @deepseek-ai/dsh-base (提供 timer/llm/session 等基础服务)
#   - web profile 需额外 @deepseek-ai/dsh-web-app (提供 webserver/webStartup 服务)
#   - headless profile 需额外 @deepseek-ai/dsh-headless (提供 headless runner)
#   - sdk profile 需额外 @deepseek-ai/dsh-sdk-app (提供 SDK 入口)
# core bundle 在 runtime 的 node_modules/@deepseek-ai/ 下, 不在 profile
# 的 dependencies 中 (属于框架内部包), reconcile_bundles 不会自动补它们,
# 必须由 _ensure_core_bundles 主动注入 bundles 列表最前端 (patch 栈底层)。
REQUIRED_CORE_BUNDLES_BY_PROFILE = {
    "web": ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-web-app"],
    "headless": ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-headless"],
    "sdk": ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-sdk-app"],
}
# 任何 profile 都至少需要的基础 core bundle (兜底)
_MINIMUM_CORE_BUNDLES = ["@deepseek-ai/dsh-base"]

# 官方已退役 / 已合并的 bundle (2026-10-29 建立, 2026-11-22 按 0.2.3-alpha.1 补齐):
# 旧版 dsh 会把它们写进 profile 的 dsh.profile.bundles, 新版安装里已不再提供,
# 启动时只会打印 "cannot resolve profile bundle ... skipping" 然后继续, 属无害噪音,
# 但会让用户误以为插件损坏。启动前由 _prune_retired_bundles 幂等清理。
# 来源: 官方 @deepseek-ai/dsh-official-bundles 的 RETIRED_BUNDLES 常量, 按版本取并集
# (新版 dsh 自己也会清理, 这里兜底旧版 profile 与手工解压覆盖的场景)。
#   dsh-experimental-agent-team-web-profile: 0.1.6 之前的旧名, Web UI 已合并进
#     dsh-experimental-agent-team-profile; 旧版环境仍需清理, 故保留。
#   dsh-experimental-agent-team-profile: 0.2.3-alpha.1 起进入官方 RETIRED_BUNDLES。
#   dsh-personalized-recommendations: 0.2.3-alpha.1 起退役, 推荐组件由 dsh-web-app
#     直接挂载, 总开关移到「设置 → 通用设置」。
#   dsh-experimental-schedule-bundle: 与官方 dsh-official-bundles 的 RETIRED_BUNDLES 保持一致。
RETIRED_OFFICIAL_BUNDLES = [
    "@deepseek-ai/dsh-experimental-agent-team-web-profile",
    "@deepseek-ai/dsh-experimental-agent-team-profile",
    "@deepseek-ai/dsh-personalized-recommendations",
    "@deepseek-ai/dsh-experimental-schedule-bundle",
]

# 服务启动失败日志里代表"插件与核心不兼容"的关键字 (冒烟验证/历史日志匹配用)。
# 匹配到任意关键字 + 日志堆栈里出现 profile 的 bundle 插件路径, 即判定该插件不兼容。
# 新核心版本常新增的硬校验 (如 v0.1.6 的 typert result codec 必须有 create() 工厂),
# 第三方旧插件过不了校验, 会直接让插件树崩。
UPGRADE_INCOMPATIBLE_LOG_KEYWORDS = [
    "does not provide an export", "is not in cache",
    "ERR_MODULE_NOT_FOUND", "Cannot find package", "SyntaxError",
    "codec has no create", "codec must use a strict codec",
    "typert contributor", "invocation result codec",
]

# ---------------------------------------------------------------------------
# WebUI 单页面去重 (检测"界面已在浏览器中打开"则不再重复打开新页面)
# 原理: 启动器向 WebUI 前端 index.html 注入一小段心跳脚本, 页面打开后每
# UI_BEACON_PING_INTERVAL 秒向启动器的本地心跳服务上报一次; 启动器在自动打开
# 浏览器前检查: 若最近 UI_ALIVE_WINDOW 秒内收到过心跳, 说明界面已打开, 跳过。
# 该去重只按"同一种方式"进行: 若当前默认打开方式(桌面窗/网页窗)已有页面在运行,
# 则跳转/复用该页面, 绝不另开; 另一种方式不自动打开 (open_ui 内部统一拦截)。
# dsh 升级重装后由 patch_frontend() 自动重新注入 (见 install_dsh 末尾)。
# ---------------------------------------------------------------------------
UI_BEACON_PORT = 3081            # 心跳上报端口 (config.json 的 ui_beacon_port 可覆盖)
UI_BEACON_PING_INTERVAL = 15     # 页面心跳上报间隔 (秒)
UI_ALIVE_WINDOW = 180            # 最近 N 秒内有心跳即视为界面已打开 (容忍后台标签页定时器节流)
UI_BEACON_PATH = "/__dsh_ui_alive"            # 心跳上报路径
UI_BEACON_TOKEN_FILE = os.path.join(RUNTIME_DIR, "ui-beacon.token")   # 心跳令牌文件 (防伪造上报)
UI_BEACON_MARKER_START = "<!-- dsh-launcher-ui-beacon:start -->"     # 注入标记(起)
UI_BEACON_MARKER_END = "<!-- dsh-launcher-ui-beacon:end -->"         # 注入标记(止)
# i18n bridge 路径 (由同一个心跳 server 3081 端口服务, 供浏览器直接访问时动态加载)
I18N_BRIDGE_PATH = "/__dsh_i18n_bridge.js"
I18N_ZH_PATH = "/__dsh_locales/zh.json"
I18N_EN_PATH = "/__dsh_locales/en.json"
# crypto.randomUUID polyfill 注入标记 (局域网 http 访问不是 secure context, 该 API 缺失,
# 见 2026-08-18 需求 #47; 用 getRandomValues 兜底实现 RFC4122 v4, 幂等可重复)
UI_UUID_MARKER_START = "<!-- dsh-launcher-uuid-polyfill:start -->"   # 注入标记(起)
UI_UUID_MARKER_END = "<!-- dsh-launcher-uuid-polyfill:end -->"       # 注入标记(止)

# ---------- WebUI 前端品牌图标覆盖 (D版兄弟 紫底蓝鲸) ----------
# 背景 (2026-12-01): dsh-web-frontend/dist 自带 favicon.svg / favicon-dark.svg /
# apple-touch-icon.png / icon-192.png / icon-512.png / icon-maskable-512.png,
# 全部是上游 DeepSeek 官方蓝白羽毛笔标, 浏览器标签页 (亮/暗两套)、PWA 以及桌面客户端
# WebView2 页面图标都直接读它们; 前端 JS bundle 与品牌插件都覆盖不到 (插件只改 DOM 内 logo),
# 所以必须在启动器层把落地资源整体改写。前端 JS bundle 内确认无图标资源引用, 故只改文件。
# 资源用 base64 内嵌在启动器里 (不依赖安装目录额外文件, 也防被用户误删),
# 由 patch_frontend_brand() 在 install_dsh()/start_server() 后幂等重写。
BRAND_WEB_ASSETS_B64 = {
    "dsh-brand-icon.svg": (
        "PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHdpZHRoPSI2NCIgaGVpZ2h0PSI2NCIgdmlld0JveD0iMCAw"
        "IDY0IDY0Ij48ZGVmcz48Y2xpcFBhdGggaWQ9InIiPjxyZWN0IHg9IjAiIHk9IjAiIHdpZHRoPSI2NCIgaGVpZ2h0PSI2NCIgcng9"
        "IjE0IiByeT0iMTQiLz48L2NsaXBQYXRoPjwvZGVmcz48ZyBjbGlwLXBhdGg9InVybCgjcikiPjxpbWFnZSB4PSIwIiB5PSIwIiB3"
        "aWR0aD0iNjQiIGhlaWdodD0iNjQiIGhyZWY9ImRhdGE6aW1hZ2UvcG5nO2Jhc2U2NCxpVkJPUncwS0dnb0FBQUFOU1VoRVVnQUFB"
        "R0FBQUFCZ0NBWUFBQURpbUhjNEFBQVJ6RWxFUVZSNDJ1MmQyMjljMTNXSHY3WFA0UXp2SWlWUnNpNjBuZGlpWmRteUxMdHBLeWRS"
        "R2lkR210Wko2b2NBRGRxWEZBVmFvRS81QjRJODlMRnZmVWlmaXJSRkFyaHBHcmh0Z2lDcEV5Uk9iTXRYK1NMTHVwaXlKTnE2VUx5"
        "SUhNNzFuTFg2c00rWkN6bWtocGNab3NBTUlKQWN6WnpaNTl0N3I3WDJiNjI5UjJZdnE1a1oxWWMxL0tqN0pmbTE3dTkxdlRiNTIx"
        "YThhYTNYdG5aZGEvSmUvOFBXOGRvbW43V3UxOXJxN1Yvakhsd1gvdmJCQjNCZCtOc0hIMHM3b0F0L1crQWI0THJ3dHc5KzFRUjE0"
        "VzhQZk8rRXUvQzNEZjRLSDlDRjMxbjQxUHVBTHZ6T3cyOElRN3Z3T3cvZkdweHdGMzdINFdPcEUrN0MzeGI0SzN4QUYzNW40Vzlj"
        "aXVqQzN4TDR0UTdvd3Q4VytHYTJUaW1pQzM5TDRhOVBpdWpDMzNMNHJVc1JYZmh0Z2QrYUZOR0YzemI0ZDVZaXV2RGJDbjl0S2FJ"
        "THYrM3dWNWNpdXZBN0FyKzVGTkdGM3pINEs2V0lEc0kzOC85aURGVlFxLzJMMWFxdk4wQzE4U05LRldHeEtPU0svdWRTOGM2Vkhm"
        "N3psTy8rSXVTRmM0Ri9UcmNYUGtEWVNmaG1kVk5Qd01UOEZKVEcxNHJVbmhBREVkOHgxK2FGOXorQ2x5OElDM2x2UDRPTTQ3T0g0"
        "S2xIREUzQ3V1WHRVZ1BCbUp3TytEZ24yQlhqNUFURUs1eGdaK0UzZGtBYjRYc0FIcVNrd01YSUY0VktCVzRYSUZjVVlsVkdCNFRo"
        "ZmlNVENObFFtVmwwbkw4bXZQS0JZem9IK1JJVUN5QmlCS0Z3OUM3bDVCSEZUSnJDVDRHSXdIdFRrQzhZSDZ2anJhdkswWEhmYWZY"
        "UlNDdndyVHBRTmdmZkxPMkFOc0tQRFlKa1FCZEtjSGJLY2Y1ajVlb3R4KzA4SUE0SjBwdHlCQUlhZzBNWnlBYmtLbzVDQkxrbGI0"
        "dWM4OWVMZ1pFQjRXdS9wMlFEUVZjWm9hcUdFdy9yOGkwaGlvVmNUbm51elpDZU1PYndYZjZkbWs3RU84RlB3VzhCZkQ4RDJnUmYx"
        "VGMwRUxneEw1eitFSDczdnFOUWdWSWxvQko1MEpqNm1TRTFjNEVKSWc1eG9Lb0VBZ0ZnSWg1QUVzQmxuVExTbjVpcU96amMyM2xo"
        "ZXNGaEVUZ0gwM1BLOTE4S09IclFjWElpWnU4T3c3VFdqdlJlTlRHREtYem53QVNlZnkvZ0M0ZmpUY0VIQ05zSkgrRFVlY2VQVHdt"
        "RkNJcEZDSnlTRHFCUVBOVDZTd1RKZndxS0dRVGljUzl2RHFuVFZvaWx6cnd0QjVLMEkxY3lWRUJFVVFRUldGaFVUbjNnZU8ramtH"
        "ZU9Senh5ZCtMOERWUzhXYXI2aU9RekNoWGhKMjhMcDZkY3RRTTJDcDk2RTdUVjhDc3gvT2ZMd3V1WGhZV2NFaVNtdzB5cWIxa0J0"
        "ZTQ1cS9mTXl4NGVvSktMSE85OXBCeTdCK0tZcXFscEJtUjBRTWlJb3VZSXE1MGdXS1RNTGNKL3Z4c3lPbERoNEtnZjlRNVFNMjdu"
        "SGJjTFFyNXN6Q3dKcjM0ZzNNdzU0ckp1R243VkJHMGxmSUFvaG45K1hqaDd6VkV1S2s2azZ1eTI3aUVzTGlvL2Z0WFIxNk5NN1BQ"
        "K1J0UVFXVFpUQkhwN2pIdDNHN041MEtpdXpTWTRqSm5iOExPM0EvNzZqMkljY09HRzhJdDNBMjRzT3B5UFdxbEVzSlFISjk1amJC"
        "YSsxVWRCV3dGZmdjREJzNzhSem43c3FKUVU2a2I4bG5lQkNETUx4ZzlPaFR4NU9PYXpEeWdrSWF0TG5XU2RzN3g3TjV5NUFjVm91"
        "YThWcUNpWFpody9mMGZKbCtHdGF5RzNGOEJVZmNpY1hNcmhaekhyQ2t0WFh5U0dXeGJuSjQ3eU4rOFlwNmNDeWlWZDJkQTJQQUtC"
        "bVRubHAyOEh6T2JnUzBlVjNrd3Q5SzF2K09GOXlxL2VGNWFNeGxrQzRJUjhRZm5WdVJBMUtKZTg4MWRwYmpKRHQzbjRkNUFpMWgv"
        "bnp5NEtQMzg3SUpkYnhjQzM0YUVJVG9SQ1FmbnRoWUIvK21YQVhFNzh3Sy96dzJvd05nd0hSb3hzMXVIRW1zNm9ja21KS29xSW9F"
        "MzhrQ1IyZjNSSU5nMS9EU21pZGZobXRSdjg0WXN3bHhjY3VxWVQzZXFISldhaFVsWXUzWFI4N3dXL3h2QU91VVpPRFo1NnlNOFFz"
        "OVd1Sld2UFhEUDYreDBuRDBXYmh0OVlGYkZSZVNINSs5SjFZWExHb1pHaTFqbjRqVzBTeEpTcnM0NW5YdzRwVjZRNk9OSVpNYjRM"
        "VGg2SzZSOTB5RHFHaVFCT2pFeS80OGhkTVNjK0dXOGEvb3F5bEkwSWE3NWg4Tndya01zMXNhMmQ3Z1NFT0ZJdVRncy9lazJxRW9o"
        "cGJhWis4U0hsVStNUmZZTnU5YWxRdlQ5RHhGQXp3cXhqWWsvTW56MGFRK29iTmdGL21SU3hjVW41Nm94d2ZjR3ZXbUdiZXlEQlZp"
        "a3FwNjhHOUdjZFh6c2VRV0tPSEJBcmZPVXhJNU9KZWVGOFFENnZEUUlneVdqM1Vvb1FPR0hYS0R3K3Juenh3ZGc3WjF0NXArdUZY"
        "eWRGYkJ5K0NQem1qRkdLQTBRVXpQeHl2Ym41N0Voa2xIaFVTZ1hsMUNXSEU4ZFhqdmxGU3B5R3FNQ1hIMWF1emNHWmp4d1dXNE5C"
        "a3REUm40SEFsRStNS1Y4NG91d2J0anAxZGZQd0V5bGljOG1VUWtuNWNEcWdYRXltT0k1c3RqbVRjaGtzMXFxWmFtZG5HQ0JPS09T"
        "Vmx5WUR5aEU4ODVpUDZkWEFZaU1JaExFQkNIdUVxQzRIRVFiR3NYRzRieXpteUg1bEtGc0xPTHhNc2pYd2EzTDBKakpaNXo4V1pn"
        "c09FY1Z3akEwcW4zbXcwYm1sYjUrOElWeWVjNVFqS0piQUt1cFhtWnRjckFsV1czQkphbEpUNFU3STU1UlRsd0xLRmNkWGowZjA5"
        "ZmdGUkNrU3p0OE1LQlY4ek8rdjQ5ZzNZbnpqOXlzTkNxaXltdnk4Y2ZoZUM5cGtHbkdoSUdqczczdWdENzc1cEhMdm51WU5Fb3lw"
        "V1dOdTBmamRlY2VIMDQ1U0RNV0MxNG8yR3JxYU9ESVpDQU92UVpXS0VJZ1BoUzJONzR2SzY1Y2QxMjRIUEhWRU9ielBlT3VxTUZ0"
        "TUVqNElrdWpDL1QzV0lLMUltK0FidHJZVTBVb09kL0k2bENPSUZIb0VkZzk3TzVzSzdQVU5DZ1FPakJyN1IrRGh1NVhyODhhcEMv"
        "RGFaTUJTeGE4K2hkWTdRakFVWWZlQTh1Zzl5bEF2TEJUaDNTbkhmTW5yVUVJNnUzeDBkT1dXNHdlbkhBTTl5bExaVVNqcWl0Q3RX"
        "S2xGZDJhcmFmK2JoNyttRk5GcUF2M2N0WUNvWWtpeXBvdmlWTHV2QzRpU20waFRrcGFVNU8zZFlYejFjVGh4S09LVnlZQVhMenB1"
        "TDNvcHVxVm95bUI0V0hqNnVQTG9QYlYyZmU1d3pLL1BDUzllZEJTTHRXdVpDWUpTS0RxS0pZZnBNdmppOWY0ZC9UWFRZelRLM0Zz"
        "SmYxVXBZajNWQzhWU29zVW40WjNwMmcycUNWcCtpcHY1V2ZNbmo4Wjg4ek1SOTR3cFlVOXJpeVFUaUNPNHRXamtTMUpsT2R3TFR4"
        "K0xlT0srbU42K2hrUmxjbFdqTWZ0U3l6LzNadUdSZzFvZEtGdnBjSnNsdjl4bVMwY2tpWmZUSElCcWE2VWo2UlJQSlFKVnVHOHYv"
        "TjFUTWNmSFkzcXlydGJZVlUyUXNMaGsvUHA4eUwrK0dQS0RGd09XaWtsbGhjR2ZIbE1lR0l0eG9XTzVtMSt0ZTBVZzI4T1dMTEph"
        "S1hod1cxYTNJeENHVUZacEd2K3ZWYmZqa3M1UWhkNGUrTWFubFdNSFk4TE1TbkNOc0l4c1ZuaHdiOHpYSDY4UXEvSERWd0lreVdZ"
        "SjhNemp5dTVCVFl5YTNUbDBCWHFDenNCdkxFM2NLUHhValVPSkRONllyTm5QOVJaTmlmaG1CZzcrNGdubHlENGx5RGlXcGR4WGpO"
        "Z3dnTkVCNk11QWM5YlF0T0UrK0lON2piNWVkMGV0UncwR1F0aTNvelB3MDVYNXBrWisyT09xejVYTDhQNVVWVjZ2aG5IcnFWZ1Rh"
        "akgzTjA3RVRPeFJYQmcwSGIxcVFybGt2SG9wNE8rZmM3eHpJK0QrUFVrV0xESHhzY0hKdzhxdWZzVmtqUmtsUmsvR2NkL3VtUDVN"
        "emF5MkUzNXlYdERteWdYSGQ4WUVRYUsvcTA5YVY2TE5sUXM2ODJVbmZSay9Fdzd0VlNSd1RaTU1JaEJIeW16T3NiQUFaNmFTa1NW"
        "cGhZWC8vWW43bGI3ZXRlMVBieGJHZDJsSFJ2NnFjdlI2YXpVbjlrRW1rejduRStXblAyemUyUFhVYXFhUjBrRFcrTXNUTWZ0M3FD"
        "OVZhWkpJTWNTTFo2cE1MUVpNVGlkaGIxMUFNTEhYQ04zcWVhTFkvRHJtM3QxTm1MVUovaXE3Sk5kWEtMdWozMGg5bGdqa0MzRDJx"
        "bXRjQTJ5d1VEYTF5NE45OE9jbllrWUdBWE5Oc2tpK0V3Ull6TUZ6YndSTXpRaEJVQ3NLTzNmZHo4eG1jcm1JRVlhT1BRTXhZME8r"
        "VmxVNkFIOUZXY3BHcXBUM0RFTW1oRnpCMS9ERUZiZ3c3WmhmTWtiNmJQV2F5aGFybEozNDljV0JVWGpxU014UDNnM0lMelUzUjVi"
        "RXRGZG5ITjk3eWZISm5USGpPK0g4ZGJoeU8vQ0xzaVk5SUFaOVdUaDZVS3RodEhRQS9ySURtelpXSW43M0dJd054TGpBZ1JqT0ti"
        "a1MvT0swdjdPcWlyaUpFdkYwSnB3NHBCd2NqaEczUmtncHZteGtabDU1Y3lyZ1oyY0R6bDRQV016cHF0bWl5Q0FUd0tHOTlZbmY5"
        "c092MnlXNWlmcDhnUU03dlFOTEJhdHlDZDY2NHNnWFpZV0l0Wkg2L1BwYXpHY2VWMFlHV2JQT3lQQkpGSXVVY2tHVDhzZm04SjBZ"
        "bVI3SC9ic2lSZ2Y4Z0hFZGdwOEVISnZiSEtFS1R6eGc5SVhwS2xod1Rva1FYcHYwYXB4dXhlbUN5WFgyN0lEajQxNWlXR3RoWlVs"
        "SDZCMlM3TEhDVUQ4OGNYK2RVTlVoK0g2WDVDWjNwb2pBL2wzUUg2aXZkRTQrWmFrQXIwNEtwWXEvSzlVdDJKbVNtTE12UEJTenN5"
        "OEc1OWhNSmtFd2doN0hQU01SQjNaYWRlM1FLZmpya0NKVzEzWTAwYldlZkZqcDYwc2xhQjhEM2x4eXZIQldxaUZscS9CTmFmQWRW"
        "aGZ6RzlBYkNuOTgxQmdlM0hqOVVhcjlEMmVOcHgvUjZqVHRKUHdXcFlpMWhiVjBjajg4Ym94a2ZJMi9KRUhoMHBMeTYvTUJWMjhs"
        "WmQzV3VzMVBGVlpkMW5HU0ZJSTlQRzQ4T0JZVFpKdXZEVnFSc2djSEhaODdGREhjV3d1ak93bS9CU21pTlZVek51anJGWjU4S0da"
        "Z29KYUljY0R0SmVFL1hnM0lsMm95dzFvakg2QlFobkpGcWxDMDdyWFZmSElNVHorcTNEV1VtTDUxZElMRENES09pVjB4bjc3ZlZu"
        "UnlwK0RmUVlwb2ZUZGlHdWc4OWdsak5LdEo2R2hWVTNSMTF2SHZMenNxa2RVaXZPWHdrNUVmUmZEZDV4My84TE9RSDczbS9GNHdx"
        "ODJFZW8yK0x3TmZla2daR2E3VEJGc3hQZUxZdjBONTVuaThhcEZ0SitDdklVV3NieXRvS2xyMWhQQ1Z4NVdSNFhyZkxtaWtuTGtX"
        "OE94TG9kK3ZaVFFXdk5iQjg1cVNjSE1CVGswRy9PUC9CcHlaa21xRmNqcEwwczk4Y0wveWgrTVJBNE51WlpUVlpPUXJqdDNEOFBY"
        "SFlySmhVbUlpMndPLzlRT2JXcGdsTGpFdmgvY2JueHFQeWZiV3k4aENwYVM4ZmMzeDQ5Y0NZcldhZmE4UGFRMWNBSjgvRWpQWUR4"
        "b3Awd3ZDRDk4SWVmNjlnRGoydGY4MWxkV0lEWjQ4b2h6YkY1UHRjOGdhbmFEQWprSDQ4cEVLZTRlTmFKdmh0M1oyOURwTUZFbHR6"
        "WmVQS3dlR0ZCT2ZnMDJGNW5MUmw0Zjh5d3M5TEpWcS9zT1dOZnlCZmNMT0xOWGRMQXVMeXE4dU9MNy9ja2loN0IxNnJMWHpkZ1I0"
        "NW5qTWtiMHhRY2JoVmpGR2xrZ2IvVm4vZTVEQTEyMkNiMER3cmIvNTluZTJhZ2Q2dW1KMUFnZEhqVXN6SVF0NVh3cnU0eUloaW94"
        "YlM0NkwxNFM5dzdCemtLcEpTZ3RvTXdITUxzTFVna3VFTVNHT2pPbWNZL0ttc0hmSUdCbW8zM2RzaUFnVGUrSFNMV0crV0YvTzBK"
        "akNMSmFNSzNNaGNhejBobzZoM3FSeXdwcjNXRHZoQXdUZit0dHZmMmNydC8rbnBtVzRIKzdkYVh3NDQxZ3NTYlVUUURBMTVndU84"
        "emNkYzR0ZXpCc1pxT1dKcDJhRUZ5Nkd6T1UwNlJ3ZjJKb2FjM25IeFptQUhqSEdkM3A0SWtKa2Z0UGZ4QjdsbzNraEZ6dmlpcTJV"
        "SUVSWUxIaHg3dHkwNDlxOGtBMWh0TDhXYllsMEJqNkFYSDZ6WXUwNGV5SGQ2SFp6SHY3dGR3RWZ6VHNzanJIRTZnaysvT3ZKT29a"
        "N29UOVVlcEtTaWZtQ1l6N3Z5d2VYV3hQL1BzZndFQnpkRjNOeVF0azlaRlhuREZDT2hQOTUyL0g2bFlCS1dSdENOYWtMWldNRkZ6"
        "cDJETUtKOFlpVEUxb3RRK2tFL09hN0pMZm80QXVYNkVSN2RzQmZmVGJtMlZmaGcrbUFTaW1wejB5MmltcEZtU25CckhPMXZjS1Iz"
        "NURkVEwxTWt5K0xPZU9WU3dGbmJ3UWMyaGx4M3g3RkNCanRWOGFHakw0QUJnWkFNNDRZcUZTZ1ZQWjFTdzA1Nk1nb1JzSk1ybk5t"
        "cHlHRXYveEd4ZHA1NmtocWlrc2wrSy9UampQWEF1WVdmT2xndmFnc2RiRm9xMFc3NlN3S2V4elpURzNYNFdBL3hCWDQ0Z05saHZ1"
        "RWNneFhab1FyczQ3YkJkOEptdmlhMFVHZkxYdHNYTWtHaG9tdDNESGZKdmlHMVRxZ25VZStwSWRvQ0hEdW12RFQwNDZiZVVkdXlR"
        "Z0QyM1J4cmhPL3RxZ29EQTA1N3RzWjg5VkhZb2I3VnJhL1dCRTA4ZDRpMEp1cFNxY2RIZm1wQ2kyWDM2aFlwOC9iS1ZYZzFFWEhp"
        "eGNDRmlwUUtGaTFadC9XSmFqVjFnLzkvY0xZUU16bko1U0hEMWgxODJEMWM2WHVRSTZtbThzN0R4OUFQbnk5WXAyQ3IvVWdET2FX"
        "NFAyUEhiOThMMkErWDFmTnZFWkh5UElUcDhRWUhZTFBQNkE4dEUvcHo5UWRVZFBrUXN0VmNkbW1rVi85L0lZTytIOTAwbFFuUzBm"
        "YUJYOGRVa1FYZmp2Z3R5aEZkT0czQy82ZHY4YXFDNyt0OE5jK083b0x2KzN3Vno4N3VndS9JL0NibngzZGhkOHgrQ3ZQanU3Qzd5"
        "aDhhNnlLNk1Mdk5QeWFFKzdDM3hiNGZwZGtGLzYyd1YvN3ZLQXUvTGJEWC8yOG9DNzhqc0J2Q0VPNzhEc1B2eXBGZE9GdkQvekds"
        "WEFYZnNmaE41V2p1L0E3QjcvbGI5VHV3bThQL0phK1Vic0x2MzN3N1U3ZnFOMkYzMTc0clBXTjJsMzQ3WWUvNmpkcWQrRjNCbjdU"
        "YjlUdXd1OGMvSTFMRVYzNFd3SWY0UDhBc1ZGN1F2RzRuYXNBQUFBQVNVVk9SSzVDWUlJPSIvPjwvZz48L3N2Zz4="
    ),
    "dsh-brand-icon-dark.svg": (
        "PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHdpZHRoPSI2NCIgaGVpZ2h0PSI2NCIgdmlld0JveD0iMCAw"
        "IDY0IDY0Ij48ZGVmcz48Y2xpcFBhdGggaWQ9InIiPjxyZWN0IHg9IjAiIHk9IjAiIHdpZHRoPSI2NCIgaGVpZ2h0PSI2NCIgcng9"
        "IjE0IiByeT0iMTQiLz48L2NsaXBQYXRoPjwvZGVmcz48ZyBjbGlwLXBhdGg9InVybCgjcikiPjxpbWFnZSB4PSIwIiB5PSIwIiB3"
        "aWR0aD0iNjQiIGhlaWdodD0iNjQiIGhyZWY9ImRhdGE6aW1hZ2UvcG5nO2Jhc2U2NCxpVkJPUncwS0dnb0FBQUFOU1VoRVVnQUFB"
        "R0FBQUFCZ0NBWUFBQURpbUhjNEFBQVJ6RWxFUVZSNDJ1MmQyMjljMTNXSHY3WFA0UXp2SWlWUnNpNjBuZGlpWmRteUxMdHBLeWRS"
        "R2lkR210Wko2b2NBRGRxWEZBVmFvRS81QjRJODlMRnZmVWlmaXJSRkFyaHBHcmh0Z2lDcEV5Uk9iTXRYK1NMTHVwaXlKTnE2VUx5"
        "SUhNNzFuTFg2c00rWkN6bWtocGNab3NBTUlKQWN6WnpaNTl0N3I3WDJiNjI5UjJZdnE1a1oxWWMxL0tqN0pmbTE3dTkxdlRiNTIx"
        "YThhYTNYdG5aZGEvSmUvOFBXOGRvbW43V3UxOXJxN1Yvakhsd1gvdmJCQjNCZCtOc0hIMHM3b0F0L1crQWI0THJ3dHc5KzFRUjE0"
        "VzhQZk8rRXUvQzNEZjRLSDlDRjMxbjQxUHVBTHZ6T3cyOElRN3Z3T3cvZkdweHdGMzdINFdPcEUrN0MzeGI0SzN4QUYzNW40Vzlj"
        "aXVqQzN4TDR0UTdvd3Q4VytHYTJUaW1pQzM5TDRhOVBpdWpDMzNMNHJVc1JYZmh0Z2QrYUZOR0YzemI0ZDVZaXV2RGJDbjl0S2FJ"
        "THYrM3dWNWNpdXZBN0FyKzVGTkdGM3pINEs2V0lEc0kzOC85aURGVlFxLzJMMWFxdk4wQzE4U05LRldHeEtPU0svdWRTOGM2Vkhm"
        "N3psTy8rSXVTRmM0Ri9UcmNYUGtEWVNmaG1kVk5Qd01UOEZKVEcxNHJVbmhBREVkOHgxK2FGOXorQ2x5OElDM2x2UDRPTTQ3T0g0"
        "S2xIREUzQ3V1WHRVZ1BCbUp3TytEZ24yQlhqNUFURUs1eGdaK0UzZGtBYjRYc0FIcVNrd01YSUY0VktCVzRYSUZjVVlsVkdCNFRo"
        "ZmlNVENObFFtVmwwbkw4bXZQS0JZem9IK1JJVUN5QmlCS0Z3OUM3bDVCSEZUSnJDVDRHSXdIdFRrQzhZSDZ2anJhdkswWEhmYWZY"
        "UlNDdndyVHBRTmdmZkxPMkFOc0tQRFlKa1FCZEtjSGJLY2Y1ajVlb3R4KzA4SUE0SjBwdHlCQUlhZzBNWnlBYmtLbzVDQkxrbGI0"
        "dWM4OWVMZ1pFQjRXdS9wMlFEUVZjWm9hcUdFdy9yOGkwaGlvVmNUbm51elpDZU1PYndYZjZkbWs3RU84RlB3VzhCZkQ4RDJnUmYx"
        "VGMwRUxneEw1eitFSDczdnFOUWdWSWxvQko1MEpqNm1TRTFjNEVKSWc1eG9Lb0VBZ0ZnSWg1QUVzQmxuVExTbjVpcU96amMyM2xo"
        "ZXNGaEVUZ0gwM1BLOTE4S09IclFjWElpWnU4T3c3VFdqdlJlTlRHREtYem53QVNlZnkvZ0M0ZmpUY0VIQ05zSkgrRFVlY2VQVHdt"
        "RkNJcEZDSnlTRHFCUVBOVDZTd1RKZndxS0dRVGljUzl2RHFuVFZvaWx6cnd0QjVLMEkxY3lWRUJFVVFRUldGaFVUbjNnZU8ramtH"
        "ZU9Senh5ZCtMOERWUzhXYXI2aU9RekNoWGhKMjhMcDZkY3RRTTJDcDk2RTdUVjhDc3gvT2ZMd3V1WGhZV2NFaVNtdzB5cWIxa0J0"
        "ZTQ1cS9mTXl4NGVvSktMSE85OXBCeTdCK0tZcXFscEJtUjBRTWlJb3VZSXE1MGdXS1RNTGNKL3Z4c3lPbERoNEtnZjlRNVFNMjdu"
        "SGJjTFFyNXN6Q3dKcjM0ZzNNdzU0ckp1R243VkJHMGxmSUFvaG45K1hqaDd6VkV1S2s2azZ1eTI3aUVzTGlvL2Z0WFIxNk5NN1BQ"
        "K1J0UVFXVFpUQkhwN2pIdDNHN041MEtpdXpTWTRqSm5iOExPM0EvNzZqMkljY09HRzhJdDNBMjRzT3B5UFdxbEVzSlFISjk1amJC"
        "YSsxVWRCV3dGZmdjREJzNzhSem43c3FKUVU2a2I4bG5lQkNETUx4ZzlPaFR4NU9PYXpEeWdrSWF0TG5XU2RzN3g3TjV5NUFjVm91"
        "YThWcUNpWFpody9mMGZKbCtHdGF5RzNGOEJVZmNpY1hNcmhaekhyQ2t0WFh5U0dXeGJuSjQ3eU4rOFlwNmNDeWlWZDJkQTJQQUtC"
        "bVRubHAyOEh6T2JnUzBlVjNrd3Q5SzF2K09GOXlxL2VGNWFNeGxrQzRJUjhRZm5WdVJBMUtKZTg4MWRwYmpKRHQzbjRkNUFpMWgv"
        "bnp5NEtQMzg3SUpkYnhjQzM0YUVJVG9SQ1FmbnRoWUIvK21YQVhFNzh3Sy96dzJvd05nd0hSb3hzMXVIRW1zNm9ja21KS29xSW9F"
        "MzhrQ1IyZjNSSU5nMS9EU21pZGZobXRSdjg0WXN3bHhjY3VxWVQzZXFISldhaFVsWXUzWFI4N3dXL3h2QU91VVpPRFo1NnlNOFFz"
        "OVd1Sld2UFhEUDYreDBuRDBXYmh0OVlGYkZSZVNINSs5SjFZWExHb1pHaTFqbjRqVzBTeEpTcnM0NW5YdzRwVjZRNk9OSVpNYjRM"
        "VGg2SzZSOTB5RHFHaVFCT2pFeS80OGhkTVNjK0dXOGEvb3F5bEkwSWE3NWg4Tndya01zMXNhMmQ3Z1NFT0ZJdVRncy9lazJxRW9o"
        "cGJhWis4U0hsVStNUmZZTnU5YWxRdlQ5RHhGQXp3cXhqWWsvTW56MGFRK29iTmdGL21SU3hjVW41Nm94d2ZjR3ZXbUdiZXlEQlZp"
        "a3FwNjhHOUdjZFh6c2VRV0tPSEJBcmZPVXhJNU9KZWVGOFFENnZEUUlneVdqM1Vvb1FPR0hYS0R3K3Juenh3ZGc3WjF0NXArdUZY"
        "eWRGYkJ5K0NQem1qRkdLQTBRVXpQeHl2Ym41N0Voa2xIaFVTZ1hsMUNXSEU4ZFhqdmxGU3B5R3FNQ1hIMWF1emNHWmp4d1dXNE5C"
        "a3REUm40SEFsRStNS1Y4NG91d2J0anAxZGZQd0V5bGljOG1VUWtuNWNEcWdYRXltT0k1c3RqbVRjaGtzMXFxWmFtZG5HQ0JPS09T"
        "Vmx5WUR5aEU4ODVpUDZkWEFZaU1JaExFQkNIdUVxQzRIRVFiR3NYRzRieXpteUg1bEtGc0xPTHhNc2pYd2EzTDBKakpaNXo4V1pn"
        "c09FY1Z3akEwcW4zbXcwYm1sYjUrOElWeWVjNVFqS0piQUt1cFhtWnRjckFsV1czQkphbEpUNFU3STU1UlRsd0xLRmNkWGowZjA5"
        "ZmdGUkNrU3p0OE1LQlY4ek8rdjQ5ZzNZbnpqOXlzTkNxaXltdnk4Y2ZoZUM5cGtHbkdoSUdqczczdWdENzc1cEhMdm51WU5Fb3lw"
        "V1dOdTBmamRlY2VIMDQ1U0RNV0MxNG8yR3JxYU9ESVpDQU92UVpXS0VJZ1BoUzJONzR2SzY1Y2QxMjRIUEhWRU9ielBlT3VxTUZ0"
        "TUVqNElrdWpDL1QzV0lLMUltK0FidHJZVTBVb09kL0k2bENPSUZIb0VkZzk3TzVzSzdQVU5DZ1FPakJyN1IrRGh1NVhyODhhcEMv"
        "RGFaTUJTeGE4K2hkWTdRakFVWWZlQTh1Zzl5bEF2TEJUaDNTbkhmTW5yVUVJNnUzeDBkT1dXNHdlbkhBTTl5bExaVVNqcWl0Q3RX"
        "S2xGZDJhcmFmK2JoNyttRk5GcUF2M2N0WUNvWWtpeXBvdmlWTHV2QzRpU20waFRrcGFVNU8zZFlYejFjVGh4S09LVnlZQVhMenB1"
        "TDNvcHVxVm95bUI0V0hqNnVQTG9QYlYyZmU1d3pLL1BDUzllZEJTTHRXdVpDWUpTS0RxS0pZZnBNdmppOWY0ZC9UWFRZelRLM0Zz"
        "SmYxVXBZajNWQzhWU29zVW40WjNwMmcycUNWcCtpcHY1V2ZNbmo4Wjg4ek1SOTR3cFlVOXJpeVFUaUNPNHRXamtTMUpsT2R3TFR4"
        "K0xlT0srbU42K2hrUmxjbFdqTWZ0U3l6LzNadUdSZzFvZEtGdnBjSnNsdjl4bVMwY2tpWmZUSElCcWE2VWo2UlJQSlFKVnVHOHYv"
        "TjFUTWNmSFkzcXlydGJZVlUyUXNMaGsvUHA4eUwrK0dQS0RGd09XaWtsbGhjR2ZIbE1lR0l0eG9XTzVtMSt0ZTBVZzI4T1dMTEph"
        "S1hod1cxYTNJeENHVUZacEd2K3ZWYmZqa3M1UWhkNGUrTWFubFdNSFk4TE1TbkNOc0l4c1ZuaHdiOHpYSDY4UXEvSERWd0lreVdZ"
        "SjhNemp5dTVCVFl5YTNUbDBCWHFDenNCdkxFM2NLUHhValVPSkRONllyTm5QOVJaTmlmaG1CZzcrNGdubHlENGx5RGlXcGR4WGpO"
        "Z3dnTkVCNk11QWM5YlF0T0UrK0lON2piNWVkMGV0UncwR1F0aTNvelB3MDVYNXBrWisyT09xejVYTDhQNVVWVjZ2aG5IcnFWZ1Rh"
        "akgzTjA3RVRPeFJYQmcwSGIxcVFybGt2SG9wNE8rZmM3eHpJK0QrUFVrV0xESHhzY0hKdzhxdWZzVmtqUmtsUmsvR2NkL3VtUDVN"
        "emF5MkUzNXlYdERteWdYSGQ4WUVRYUsvcTA5YVY2TE5sUXM2ODJVbmZSay9Fdzd0VlNSd1RaTU1JaEJIeW16T3NiQUFaNmFTa1NW"
        "cGhZWC8vWW43bGI3ZXRlMVBieGJHZDJsSFJ2NnFjdlI2YXpVbjlrRW1rejduRStXblAyemUyUFhVYXFhUjBrRFcrTXNUTWZ0M3FD"
        "OVZhWkpJTWNTTFo2cE1MUVpNVGlkaGIxMUFNTEhYQ04zcWVhTFkvRHJtM3QxTm1MVUovaXE3Sk5kWEtMdWozMGg5bGdqa0MzRDJx"
        "bXRjQTJ5d1VEYTF5NE45OE9jbllrWUdBWE5Oc2tpK0V3Ull6TUZ6YndSTXpRaEJVQ3NLTzNmZHo4eG1jcm1JRVlhT1BRTXhZME8r"
        "VmxVNkFIOUZXY3BHcXBUM0RFTW1oRnpCMS9ERUZiZ3c3WmhmTWtiNmJQV2F5aGFybEozNDljV0JVWGpxU014UDNnM0lMelUzUjVi"
        "RXRGZG5ITjk3eWZISm5USGpPK0g4ZGJoeU8vQ0xzaVk5SUFaOVdUaDZVS3RodEhRQS9ySURtelpXSW43M0dJd054TGpBZ1JqT0ti"
        "a1MvT0swdjdPcWlyaUpFdkYwSnB3NHBCd2NqaEczUmtncHZteGtabDU1Y3lyZ1oyY0R6bDRQV016cHF0bWl5Q0FUd0tHOTlZbmY5"
        "c092MnlXNWlmcDhnUU03dlFOTEJhdHlDZDY2NHNnWFpZV0l0Wkg2L1BwYXpHY2VWMFlHV2JQT3lQQkpGSXVVY2tHVDhzZm04SjBZ"
        "bVI3SC9ic2lSZ2Y4Z0hFZGdwOEVISnZiSEtFS1R6eGc5SVhwS2xod1Rva1FYcHYwYXB4dXhlbUN5WFgyN0lEajQxNWlXR3RoWlVs"
        "SDZCMlM3TEhDVUQ4OGNYK2RVTlVoK0g2WDVDWjNwb2pBL2wzUUg2aXZkRTQrWmFrQXIwNEtwWXEvSzlVdDJKbVNtTE12UEJTenN5"
        "OEc1OWhNSmtFd2doN0hQU01SQjNaYWRlM1FLZmpya0NKVzEzWTAwYldlZkZqcDYwc2xhQjhEM2x4eXZIQldxaUZscS9CTmFmQWRW"
        "aGZ6RzlBYkNuOTgxQmdlM0hqOVVhcjlEMmVOcHgvUjZqVHRKUHdXcFlpMWhiVjBjajg4Ym94a2ZJMi9KRUhoMHBMeTYvTUJWMjhs"
        "WmQzV3VzMVBGVlpkMW5HU0ZJSTlQRzQ4T0JZVFpKdXZEVnFSc2djSEhaODdGREhjV3d1ak93bS9CU21pTlZVek51anJGWjU4S0da"
        "Z29KYUljY0R0SmVFL1hnM0lsMm95dzFvakg2QlFobkpGcWxDMDdyWFZmSElNVHorcTNEV1VtTDUxZElMRENES09pVjB4bjc3ZlZu"
        "UnlwK0RmUVlwb2ZUZGlHdWc4OWdsak5LdEo2R2hWVTNSMTF2SHZMenNxa2RVaXZPWHdrNUVmUmZEZDV4My84TE9RSDczbS9GNHdx"
        "ODJFZW8yK0x3TmZla2daR2E3VEJGc3hQZUxZdjBONTVuaThhcEZ0SitDdklVV3NieXRvS2xyMWhQQ1Z4NVdSNFhyZkxtaWtuTGtX"
        "OE94TG9kK3ZaVFFXdk5iQjg1cVNjSE1CVGswRy9PUC9CcHlaa21xRmNqcEwwczk4Y0wveWgrTVJBNE51WlpUVlpPUXJqdDNEOFBY"
        "SFlySmhVbUlpMndPLzlRT2JXcGdsTGpFdmgvY2JueHFQeWZiV3k4aENwYVM4ZmMzeDQ5Y0NZcldhZmE4UGFRMWNBSjgvRWpQWUR4"
        "b3Awd3ZDRDk4SWVmNjlnRGoydGY4MWxkV0lEWjQ4b2h6YkY1UHRjOGdhbmFEQWprSDQ4cEVLZTRlTmFKdmh0M1oyOURwTUZFbHR6"
        "WmVQS3dlR0ZCT2ZnMDJGNW5MUmw0Zjh5d3M5TEpWcS9zT1dOZnlCZmNMT0xOWGRMQXVMeXE4dU9MNy9ja2loN0IxNnJMWHpkZ1I0"
        "NW5qTWtiMHhRY2JoVmpGR2xrZ2IvVm4vZTVEQTEyMkNiMER3cmIvNTluZTJhZ2Q2dW1KMUFnZEhqVXN6SVF0NVh3cnU0eUloaW94"
        "YlM0NkwxNFM5dzdCemtLcEpTZ3RvTXdITUxzTFVna3VFTVNHT2pPbWNZL0ttc0hmSUdCbW8zM2RzaUFnVGUrSFNMV0crV0YvTzBK"
        "akNMSmFNSzNNaGNhejBobzZoM3FSeXdwcjNXRHZoQXdUZit0dHZmMmNydC8rbnBtVzRIKzdkYVh3NDQxZ3NTYlVUUURBMTVndU84"
        "emNkYzR0ZXpCc1pxT1dKcDJhRUZ5Nkd6T1UwNlJ3ZjJKb2FjM25IeFptQUhqSEdkM3A0SWtKa2Z0UGZ4QjdsbzNraEZ6dmlpcTJV"
        "SUVSWUxIaHg3dHkwNDlxOGtBMWh0TDhXYllsMEJqNkFYSDZ6WXUwNGV5SGQ2SFp6SHY3dGR3RWZ6VHNzanJIRTZnaysvT3ZKT29a"
        "N29UOVVlcEtTaWZtQ1l6N3Z5d2VYV3hQL1BzZndFQnpkRjNOeVF0azlaRlhuREZDT2hQOTUyL0g2bFlCS1dSdENOYWtMWldNRkZ6"
        "cDJETUtKOFlpVEUxb3RRK2tFL09hN0pMZm80QXVYNkVSN2RzQmZmVGJtMlZmaGcrbUFTaW1wejB5MmltcEZtU25CckhPMXZjS1Iz"
        "NURkVEwxTWt5K0xPZU9WU3dGbmJ3UWMyaGx4M3g3RkNCanRWOGFHakw0QUJnWkFNNDRZcUZTZ1ZQWjFTdzA1Nk1nb1JzSk1ybk5t"
        "cHlHRXYveEd4ZHA1NmtocWlrc2wrSy9UampQWEF1WVdmT2xndmFnc2RiRm9xMFc3NlN3S2V4elpURzNYNFdBL3hCWDQ0Z05saHZ1"
        "RWNneFhab1FyczQ3YkJkOEptdmlhMFVHZkxYdHNYTWtHaG9tdDNESGZKdmlHMVRxZ25VZStwSWRvQ0hEdW12RFQwNDZiZVVkdXlR"
        "Z0QyM1J4cmhPL3RxZ29EQTA1N3RzWjg5VkhZb2I3VnJhL1dCRTA4ZDRpMEp1cFNxY2RIZm1wQ2kyWDM2aFlwOC9iS1ZYZzFFWEhp"
        "eGNDRmlwUUtGaTFadC9XSmFqVjFnLzkvY0xZUU16bko1U0hEMWgxODJEMWM2WHVRSTZtbThzN0R4OUFQbnk5WXAyQ3IvVWdET2FX"
        "NFAyUEhiOThMMkErWDFmTnZFWkh5UElUcDhRWUhZTFBQNkE4dEUvcHo5UWRVZFBrUXN0VmNkbW1rVi85L0lZTytIOTAwbFFuUzBm"
        "YUJYOGRVa1FYZmp2Z3R5aEZkT0czQy82ZHY4YXFDNyt0OE5jK083b0x2KzN3Vno4N3VndS9JL0NibngzZGhkOHgrQ3ZQanU3Qzd5"
        "aDhhNnlLNk1Mdk5QeWFFKzdDM3hiNGZwZGtGLzYyd1YvN3ZLQXUvTGJEWC8yOG9DNzhqc0J2Q0VPNzhEc1B2eXBGZE9GdkQvekds"
        "WEFYZnNmaE41V2p1L0E3QjcvbGI5VHV3bThQL0phK1Vic0x2MzN3N1U3ZnFOMkYzMTc0clBXTjJsMzQ3WWUvNmpkcWQrRjNCbjdU"
        "YjlUdXd1OGMvSTFMRVYzNFd3SWY0UDhBc1ZGN1F2RzRuYXNBQUFBQVNVVk9SSzVDWUlJPSIvPjwvZz48L3N2Zz4="
    ),
    "dsh-brand-touch-icon.png": (
        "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"
        "AABJRU5ErkJggg=="
    ),
    "icon-192.png": (
        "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"
    ),
    "icon-512.png": (
        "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"
        "SUVORK5CYII="
    ),
    "icon-maskable-512.png": (
        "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"
        "4Or/BfQ9W5jSrqAnAAAAAElFTkSuQmCC"
    ),
}
# 字节化: 只在模块加载时解码一次
BRAND_WEB_ASSETS = {
    _name: base64.b64decode(_chunk)
    for _name, _chunk in BRAND_WEB_ASSETS_B64.items()
}
# index.html 里旧图标引用 -> 新品牌文件名
# (改文件名而非加 ?v= 查询串: 换 URL 才能绕开浏览器已缓存的旧 favicon,
#  而 dsh 静态服务按路径取文件, 不保证忽略 query)
BRAND_ICON_LINK_MAP = (
    ("./favicon-dark.svg", "./dsh-brand-icon-dark.svg"),
    ("./favicon.svg", "./dsh-brand-icon.svg"),
    ("./apple-touch-icon.png", "./dsh-brand-touch-icon.png"),
)
# 官方原文件名 -> 品牌资源名: 原位再覆盖一份, 让 /favicon.svg 这类"直接按原名取图"
# 的请求 (旧缓存、系统缩略图、外部引用) 也拿到品牌图, 兜住改名方案的漏洞
BRAND_INPLACE_ASSETS = (
    ("favicon.svg", "dsh-brand-icon.svg"),
    ("favicon-dark.svg", "dsh-brand-icon-dark.svg"),
    ("apple-touch-icon.png", "dsh-brand-touch-icon.png"),
)
# 页面内 logo 兜底覆盖: 官方前端把羽毛笔 logo 画在 sidebar.brand.mark /
# conversation.hero.brand.mark 两个 slot 内, SVG 的 viewBox 恒为 "0 0 23.16 17.04";
# 该路径数据前后端 bundle 里都有, 直接改 JS 会被 dsh 升级整包还原。所以改由启动器
# 每次启动往 index.html 注入一段 <style> (幂等, 带锚点注释), 载入即生效:
# 隐藏所有羽毛笔 SVG, 再用 ::before 贴品牌图。与 dsh-d-brand 插件互为双保险,
# 即使插件被禁用或插件 CSS 选择器随上游改版失效, 图标仍是蓝鲸。
BRAND_OVERRIDE_MARK_BEGIN = "<!-- dsh-launcher-brand-override:begin -->"
BRAND_OVERRIDE_MARK_END = "<!-- dsh-launcher-brand-override:end -->"
BRAND_OVERRIDE_STYLE = (
    BRAND_OVERRIDE_MARK_BEGIN
    + '<style id="dsh-launcher-brand-override">'
    + 'svg[viewBox="0 0 23.16 17.04"]{display:none !important;}'
    + '[data-slot="sidebar.brand.mark"] svg,'
    + '[data-slot="conversation.hero.brand.mark"] svg{display:none !important;}'
    + '[data-slot="sidebar.brand.mark"]::before{content:"";display:inline-block;'
    + 'width:20px;height:20px;vertical-align:middle;'
    + 'background:url("./dsh-brand-icon.svg") center/contain no-repeat;}'
    + '[data-slot="conversation.hero.brand.mark"]::before{content:"";display:block;'
    + 'width:56px;height:56px;margin:0 auto 12px;'
    + 'background:url("./dsh-brand-icon.svg") center/contain no-repeat;}'
    + '</style>'
    + BRAND_OVERRIDE_MARK_END
)
# PWA / 桌面客户端安装后的应用名 (manifest.webmanifest), 一并品牌化
BRAND_APP_NAME = "D版兄弟专用"
BRAND_APP_SHORT_NAME = "D版兄弟"


# GitHub 官方 dsh 插件话题页 (插件发现入口, 仅作辅助来源; 国内网络可能无法直连)
GITHUB_TOPIC_URL = "https://github.com/topics/dsh-plugin"

# ---------------------------------------------------------------------------
# 绿色版外围更新通道 (本项目自己的 GitHub Release)
# 与官方核心更新(update_dsh, 动 runtime/dsh)完全独立: 本通道只更新项目根目录的外围文件,
# 绝不触碰 runtime/(用户数据与已装环境), 也不替换用户自定义的 config.json。
# 发布流程: 打 tag v{GREEN_VERSION} + Release 资产 DSH-GreenPortable-v{tag}.zip
# ---------------------------------------------------------------------------
GITHUB_REPO = "LiuJunheng/DeepSeekHarnessGreen"    # 本绿色版仓库 (owner/repo)
GREEN_VERSION = "1.0.51"                           # 绿色版版本号 (与 Release tag 一致, 不含 v 前缀)
GREEN_VERSION_DATE = "2026年11月24日"               # 绿色版版本日期 (release_upload.py 会按构建当天回写)
GREEN_RELEASE_API = ("https://api.github.com/repos/%s/releases/latest"
                     % GITHUB_REPO)                # GitHub 官方 Releases API
GREEN_RELEASE_MIRROR = ("https://mirror.nju.edu.cn/github-release/%s/latest"
                        % GITHUB_REPO)             # 国内镜像 (与其它下载源镜像一致)
GREEN_ZIP_PREFIX = "DSH-GreenPortable-v"           # Release 分发 zip 资产名前缀 (新命名规范: DSH-GreenPortable-v{ver}.zip)

# Gitee 镜像兜底通道 (GitHub Release / 国内镜像都连不通时, 自动转 Gitee), 两级策略:
#   1. Gitee Release 优先: 查 GITEE_RELEASES_API 找"最新且带手动上传 zip 附件"的发布版,
#      附件下载走 releases/download/<tag>/<file> 直连 (2026-08-18 实测返回真实 zip, 不走挑战页),
#      来源标记 source="gitee_release"。注意附件必须 URL 含 /releases/download/, 否则会误选
#      Gitee 自动生成的 tag 源码包 (archive/refs/tags/...zip, 仍是 JS 挑战页) —— 见避坑 #71。
#   2. 无 Release/无附件回退整仓快照: 版本号从 master 分支 launcher.py 源码提取 GREEN_VERSION,
#      下载 = git 智能 HTTP 协议克隆整仓 (见 green_gitee_clone_tree):
#      Gitee 的 archive zip 地址 (repository/archive/master.zip) 会返回带 JS 轮询
#      的挑战页, 纯 urllib 拿不到真实 zip; 改用 /info/refs + /git-upload-pack
#      拉取 pack 并解析对象, 等价拿到整仓文件 (2026-08-18 已验证)
#   - 整仓内容会比 GitHub 发货清单多出 DEV_NOTES.md / .gitignore,
#     由 update_agent.py 的 overlay_copy 统一排除 (与 GitHub 通道一致)
GITEE_REPO = "liujunheng/DeepSeekHarnessGreen"     # Gitee 仓库 (owner/repo, Gitee 全小写)
GITEE_BRANCH = "master"                            # Gitee 仓库默认分支
GITEE_ARCHIVE_URL = ("https://gitee.com/%s/repository/archive/%s.zip"
                     % (GITEE_REPO, GITEE_BRANCH))  # 整仓 zip (仅供界面展示/手动提示, 下载不走它)
GITEE_RAW_LAUNCHER_URL = ("https://gitee.com/%s/raw/%s/launcher.py"
                          % (GITEE_REPO, GITEE_BRANCH))  # 读取 GREEN_VERSION
GITEE_RELEASES_API = ("https://gitee.com/api/v5/repos/%s/releases"
                      % GITEE_REPO)  # Gitee 发布版列表 (公开读无需令牌)
GITEE_REPO_PAGE_URL = "https://gitee.com/%s" % GITEE_REPO  # Gitee 仓库主页 (失败手动提示)
GREEN_HOME_PAGE_URL = "https://dsh-green.website/"  # 发布主页 (独立站点, About 里跳转)

# 「加载推荐」一键展示的 dsh 插件列表 (2026-09-10 精简为只保留"插件市场类"插件:
# 这类插件本身就是一个可浏览/搜索/一键安装社区插件的「应用商店」入口,
# 其他工具/界面/视觉类插件全部移除, 由市场插件自己去发现, 避免列表又杂又过时)
# 字段说明: name=展示名; category=分类(显示在「分类」列); source=来源平台(github/npm, 与搜索项统一, 显示在「来源」列);
#   description=一句话功能; spec=真实安装标识(以 github: 开头走 GitHub 仓库安装, 否则按 npm 包名装);
#   version 统一填显示值 "latest", 表示安装时自动取最新版
# 提示: 第三方插件即以本机身份运行, 装前请先看源码
RECOMMENDED_PLUGINS = [
    # 推荐项优先给 dsh market 的 npm 版 (包名 dshmarket), 装起来更快更稳 (2026-09-10)
    {"name": "dsh-market", "category": "商店", "source": "npm", "version": "latest",
     "spec": "dshmarket",
     "description": "可视化插件市场(应用商店): 浏览 / 搜索 / 按已装项推荐 / 一键安装 (建议第一个装)"},
    {"name": "dsh-plugin-hub", "category": "商店", "source": "github", "version": "latest",
     "spec": "github:dshplugin/dsh-plugin-hub",
     "description": "DSH Plugin Hub 社区插件市场: 人工精选收录, 一键安装/升级/卸载, 内置「设置→插件市场」 (npm 名 dsh-plugin)"},
    {"name": "dsh-usage-stats", "category": "统计", "source": "npm", "version": "latest",
     "spec": "dsh-usage-stats",
     "description": "WebUI 用量统计: 扫描会话日志按模型汇总 token 用量与费用估算, 消息行常驻显示本次 token (价格表可编辑)"},
    {"name": "dsh-context", "category": "上下文", "source": "npm", "version": "latest",
     "spec": "dsh-context",
     "description": "上下文洞察与管理: WebUI 面板实时查看当前会话上下文的 token 构成与历史演变, 理解 context 是怎么拼出来和怎么变化的"},
]

# ---------------------------------------------------------------------------
# npm 插件「核心兼容」best-effort 判定 (2026-09-10, 用于 npm 搜索结果)
# ---------------------------------------------------------------------------
# 语义: 插件 manifest 的 dependencies/peerDependencies 里声明依赖哪些 @deepseek-ai/*
# 核心子包及版本区间, 与本地已装核心子包版本做区间匹配。兼容性无官方统一字段, 只做启发式:
# 全部声明区间被满足=_兼容; 有区间不满足=_可能不兼容; 无核心依赖=_一般兼容;
# 拉取失败/无法解析=_无法验证。

def _version_tuple(version_text):
    """把 'x.y.z' 或 'x.y.z-pre' 解析成可比较的 (major, minor, patch, prerelease); 失败返回 None。"""
    if version_text is None:
        return None
    text = str(version_text).strip().lstrip("v").strip()
    if not text:
        return None
    parts = [item for item in text.split(".")[:3]]
    if len(parts) < 2:
        return None
    try:
        major = int(parts[0])
        minor = int(parts[1])
        patch = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
    except (ValueError, TypeError):
        return None
    prerelease = None
    if len(parts) > 2 and not parts[2].isdigit():
        prerelease = parts[2]
    return (major, minor, patch, prerelease)

def _version_after(ver_tuple, spec_tuple):
    """判断 (major, minor, patch, pre) 是否 >= 规格的下界元组 (含预发布比较)"""
    if ver_tuple is None or spec_tuple is None:
        return False
    for index in range(3):
        if ver_tuple[index] != spec_tuple[index]:
            return ver_tuple[index] > spec_tuple[index]
    ver_pre = ver_tuple[3]
    spec_pre = spec_tuple[3]
    if spec_pre is None:
        return ver_pre is None
    if ver_pre is None:
        return True
    return ver_pre >= spec_pre

def _satisfies_range(version_text, range_text):
    """best-effort 判断本地核心包版本是否满足声明区间。支持:
    精确 x.y.z / ^x.y.z / ~x.y.z / >= < <= > 单比较器 / 多比较器空格 AND。
    遇到 || 组合或无法解析时返回 None (表示"无法判定", 不据此断言兼容)。"""
    if version_text is None or not range_text:
        return None
    spec = str(range_text).strip()
    if not spec or "||" in spec:
        return None
    ver = _version_tuple(version_text)
    if ver is None:
        return None
    tokens = spec.split()
    def compare(operator, target):
        target_tuple = _version_tuple(target)
        if target_tuple is None:
            return None
        if operator in (">=", ">", "<", "<="):
            if operator == ">=":
                return _version_after(ver, target_tuple)
            if operator == ">":
                return _version_after(ver, target_tuple) and not (ver[:3] == target_tuple[:3])
            if operator == "<":
                return not _version_after(ver, target_tuple)
            if operator == "<=":
                return ver[:3] <= target_tuple[:3]
        if operator in ("=", ""):
            return ver[:3] == target_tuple[:3]
        if operator == "^":
            return _version_after(ver, target_tuple) and _before_major_bump(ver, target_tuple)
        if operator == "~":
            return _version_after(ver, target_tuple) and ver[0:2] == target_tuple[0:2]
        return None
    operators = (">=", "<=", ">", "<", "=", "^", "~", "")
    result_any_failed = False
    result_any_unknown = False
    for token in tokens:
        chosen_operator = ""
        rest = token
        for op in operators:
            if token.startswith(op) and op != "":
                chosen_operator = op
                rest = token[len(op):]
                break
        decided = compare(chosen_operator, rest)
        if decided is None:
            result_any_unknown = True
        elif not decided:
            result_any_failed = True
    if result_any_failed:
        return False
    if result_any_unknown:
        return None
    return True

def _before_major_bump(ver, target):
    """ver < (target.major+1).0.0; target.major==0 时按 <(0.minor+1) 处理 (npm ^ 语义)"""
    if target[0] > 0:
        return ver[0] < target[0] + 1
    return ver[0] == 0 and ver[1] < target[1] + 1

def _classify_core_compat(manifest, host_versions):
    """根据插件 manifest 声明的 @deepseek-ai/* 依赖区间与本地核心子包版本, 返回兼容状态
    status: "ok" / "warn" / "unknown"; detail: 人类可读的差异说明
    无核心依赖(=empty) 也判为 "ok": 插件不依赖任何 @deepseek-ai/* 核心包,
    天然不受官方核心版本变化影响, 兼容性更稳, 语义上等同"预估兼容" (2026-09-10)"""
    if manifest is None or not isinstance(manifest, dict):
        return {"status": "unknown", "detail": ""}
    declared = dict(manifest.get("dependencies") or {})
    for key_name, value_range in (manifest.get("peerDependencies") or {}).items():
        declared.setdefault(key_name, value_range)
    core_declarations = {
        key_name: value_range
        for key_name, value_range in declared.items()
        if key_name.startswith("@deepseek-ai/") and value_range
    }
    if not core_declarations:
        # 无核心依赖: 与核心无版本冲突面, 等同 null(空) 安全, 判为 ok/预估兼容
        return {"status": "ok", "detail": "无核心依赖, 不受核心版本变化影响"}
    mismatched = []
    uncheckable = []
    checked_count = 0
    for key_name, value_range in core_declarations.items():
        host_version = host_versions.get(key_name)
        if host_version is None:
            uncheckable.append("%s@%s(未随核心安装)" % (key_name, value_range))
            continue
        checked_count += 1
        decided = _satisfies_range(host_version, value_range)
        if decided is False:
            mismatched.append("%s: 需%s, 已装%s" % (key_name, value_range, host_version))
        elif decided is None:
            uncheckable.append("%s: 区间无法解析(%s)" % (key_name, value_range))
    if mismatched:
        return {"status": "warn", "detail": "；".join(mismatched)}
    if uncheckable and checked_count == 0:
        return {"status": "unknown", "detail": "；".join(uncheckable)}
    return {"status": "ok", "detail": "；".join(uncheckable) if uncheckable else ""}

# ---------------------------------------------------------------------------
# 绿色便携: 所有缓存/配置/临时目录全部重定向到本程序 runtime 下,
# 避免 npm/pnpm/临时文件写到用户主目录 (~/.npm, ~/.pnpm-store 等)
# ---------------------------------------------------------------------------
NPM_CACHE_DIR = os.path.join(RUNTIME_DIR, "npm-cache")      # npm 下载缓存
NPM_USER_CONFIG = os.path.join(RUNTIME_DIR, "npm-userconfig")  # npm 用户配置文件(本地空文件)
PNPM_HOME_DIR = os.path.join(RUNTIME_DIR, "pnpm-home")      # pnpm 全局 home (插件管理)
# pnpm 11 的内容寻址存储实际落在 <PNPM_HOME>\store (设置 PNPM_HOME 后不再写用户主目录)。
# 【重要】不要用 pnpm-workspace.yaml 的 storeDir / 环境变量另指位置:
# 已装 node_modules 的 .modules.yaml 记录了安装时的 store 绝对路径, 一旦指向别处,
# pnpm 会以 ERR_PNPM_UNEXPECTED_STORE 拒绝一切安装/卸载, 只能 pnpm install 重建才能恢复
# (v1.0.51 踩过此坑: 插件装不上、卸不掉)。
PNPM_STORE_DIR = os.path.join(PNPM_HOME_DIR, "store")       # pnpm 内容寻址存储 (真实落点)
# v1.0.51 曾错误地把 storeDir 覆盖到该位置; 保留常量用于识别并移除该覆盖配置。
PNPM_STORE_OVERRIDE_DIR = os.path.join(RUNTIME_DIR, "pnpm-store")
TMP_DIR = os.path.join(RUNTIME_DIR, "tmp")
GREEN_UPDATE_DIR = os.path.join(RUNTIME_DIR, "update")      # 绿色版更新暂存目录 (zip/解压/job/备份)
# 上次启动时记录的本体版本号 (检测"用户更新了绿色版本体", 触发内置插件自动同步)
LAST_RUN_VERSION_FILE = os.path.join(RUNTIME_DIR, "last_run_version.txt")
# 上次成功同步时 plugins/ 源码的指纹 (13 个内置插件合计约 1MB, 哈希耗时几十毫秒)。
# 用途: 本体版本号没变、但插件源码被改动 (开发/热修/替换单个文件) 时也能在下次
# 启动时自动把已装副本同步成最新, 避免"桌面端仍在跑旧插件"的隐性分叉。
PLUGIN_SOURCE_FINGERPRINT_FILE = os.path.join(RUNTIME_DIR, "bundled_plugins_fingerprint.txt")
BACKUP_DIR = os.path.join(RUNTIME_DIR, "backup")            # 统一备份目录 (dsh 旧版本备份等)

# 「清理更新缓存」按钮统一清理的本地缓存目录 (标签只用于日志)。
# 只收"可安全重建的下载缓存/升级暂存": 删了不影响已装版本、插件、会话与登录状态。
# 刻意不收: runtime/backup (有独立按钮)、runtime/webview2_data (登录与站点数据)、
# runtime/npm-userconfig (配置)、runtime/pnpm-home (pnpm 程序本体)、runtime/tmp
# (运行中进程正在用的临时文件, 强删可能打断 npm/pip/服务)。
CLEANABLE_CACHE_DIRS = [
    (GREEN_UPDATE_DIR, "更新暂存"),
    (NPM_CACHE_DIR, "npm 下载缓存"),
    (PNPM_STORE_DIR, "pnpm 内容寻址存储"),
    (PNPM_STORE_OVERRIDE_DIR, "pnpm 旧版误配置存储"),
    (PIP_CACHE_DIR, "pip 下载缓存"),
]

# 默认工作区子目录名: 仅在"程序根目录包含临时目录"(绿色便携默认形态)冲突时,
# 才把它作为默认工作区使用; 不冲突时默认工作区直接用程序根目录本身,
# 由 resolve_default_workspace() 自动判定, 不再写死完整路径。
DEFAULT_WORKSPACE_SUBDIR = "workspace"


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
class UiBeaconHandler(http.server.BaseHTTPRequestHandler):
    """WebUI 本地服务: 心跳上报 + i18n bridge + locales JSON.
    同一个 3081 端口同时服务三类请求 (共用 server 减少资源占用 + 避免端口冲突):
      - /__dsh_ui_alive?=<令牌>         → 心跳上报 (原有)
      - /__dsh_i18n_bridge.js          → i18n bridge 脚本 (浏览器访问时动态加载)
      - /__dsh_locales/zh.json          → 中文翻译字典
      - /__dsh_locales/en.json          → 英文翻译字典"""

    token = ""              # 由 _ensure_ui_beacon_server 注入心跳令牌
    on_ping = None          # 回调: on_ping(unix_timestamp)
    bridge_js = ""          # 由 _ensure_ui_beacon_server 注入完整 bridge 脚本
    zh_json = "{}"          # 中文翻译 JSON
    en_json = "{}"          # 英文翻译 JSON

    def do_GET(self):
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path

            # --- 心跳上报 ---
            if path == UI_BEACON_PATH:
                query = urllib.parse.parse_qs(parsed.query)
                if query.get("t") == [self.token] and self.on_ping is not None:
                    self.on_ping(time.time())
                self.send_response(204)
                self.end_headers()
                return

            # --- i18n bridge 脚本 (供浏览器访问时动态加载) ---
            if path == I18N_BRIDGE_PATH:
                self._serve_text("application/javascript", self.bridge_js or "console.log('[DSH-i18n] bridge empty');")
                return

            # --- locales JSON ---
            if path == I18N_ZH_PATH:
                self._serve_text("application/json; charset=utf-8", self.zh_json or "{}")
                return
            if path == I18N_EN_PATH:
                self._serve_text("application/json; charset=utf-8", self.en_json or "{}")
                return

            # 未知路径 → 404 (静默, 不影响)
            self.send_response(404)
            self.end_headers()
        except Exception:
            try:
                self.send_response(204)
                self.end_headers()
            except Exception:
                pass

    def _serve_text(self, content_type, body):
        """返回 UTF-8 编码的文本响应"""
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache, must-revalidate")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, _format, *args):
        """关闭默认访问日志 (心跳每 15 秒一次, 避免刷屏)"""
        pass


class Launcher:
    """封装所有业务逻辑, 界面与命令行模式共用"""

    def __init__(self, on_log=None):
        self.config = self.load_config()
        self.on_log = on_log or (lambda message: None)
        self.server_process = None      # 当前管理的服务进程
        self.server_stdin = None        # 服务进程的 stdin 管道 (保持打开, 防止 dsh 因 EOF 退出)
        self.server_thread = None       # 服务输出读取线程
        self._stopping_server = False   # 标记"正在主动停止", 用于区分意外退出
        self._beacon_server = None      # WebUI 心跳接收服务 (http.server 实例)
        self._last_ui_ping = None       # 最近一次收到 WebUI 心跳的时间戳 (None=从未收到)

    # ---------- 日志 ----------
    def log(self, message):
        """输出日志 (带时间戳), 交给界面显示"""
        line = "[%s] %s" % (time.strftime("%H:%M:%S"), message)
        self.on_log(line)

    # ---------- 配置 ----------
    def load_config(self):
        """读取 config.json, 不存在则使用默认配置. 同时根据 language 字段初始化 i18n translator"""
        config = dict(DEFAULT_CONFIG)
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as file_handle:
                    saved = json.load(file_handle)
                config.update(saved)
            except Exception as error:
                self.log("读取配置失败, 使用默认配置: %s" % error)
        # 根据 config 里的 language 字段初始化多语言翻译器
        lang_code = config.get("language", "zh")
        i18n.translator.switch(lang_code)
        return config

    def save_config(self):
        """保存配置到 config.json"""
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as file_handle:
                json.dump(self.config, file_handle, ensure_ascii=False, indent=2)
        except Exception as error:
            self.log("保存配置失败: %s" % error)

    # ---------- 镜像选择 ----------
    def resolve_mirror(self):
        """根据配置决定使用哪个镜像, 返回 (name, 是否自动检测)"""
        mirror = self.config.get("mirror", "auto")
        if mirror in ("cn", "official"):
            return mirror, False
        return "cn", True     # auto 默认先试国内

    # ---------- 路径查找 ----------
    def find_node_exe(self):
        """在 runtime/node 下查找便携版 node 可执行文件, 找不到返回 None。
        同时存在多个版本目录时 (升级后旧目录被占用删除失败), 优先返回版本号最高的那个,
        避免启动时又切回旧版 Node。"""
        if not os.path.isdir(NODE_DIR):
            return None
        best_node_exe = None
        best_version = None
        for entry_name in sorted(os.listdir(NODE_DIR)):
            entry_path = os.path.join(NODE_DIR, entry_name)
            if not os.path.isdir(entry_path):
                continue
            if sys.platform == "win32":
                candidate = os.path.join(entry_path, "node.exe")
            else:
                candidate = os.path.join(entry_path, "bin", "node")
            if not os.path.isfile(candidate):
                continue
            # 目录名形如 node-v24.22.1-win-x64, 取 node-v 之后、第一个 "-" 之前的版本号
            entry_version = parse_version_tuple(entry_name.replace("node-v", "").split("-")[0])
            if best_node_exe is None:
                best_node_exe = candidate
                best_version = entry_version
                continue
            if entry_version is not None and (best_version is None or entry_version > best_version):
                best_node_exe = candidate
                best_version = entry_version
        return best_node_exe

    def find_python_exe(self):
        """在 runtime/python 下查找内置便携版 python 可执行文件, 找不到返回 None
        兼容两种布局: 顶层直接是 python.exe, 或顶层有子目录(如 python/ / cpython-xxx/) 内含 python.exe"""
        if not os.path.isdir(PYTHON_DIR):
            return None
        top_exe = os.path.join(PYTHON_DIR, "python.exe")
        if os.path.isfile(top_exe):
            return top_exe
        for entry_name in sorted(os.listdir(PYTHON_DIR)):
            entry_path = os.path.join(PYTHON_DIR, entry_name)
            if os.path.isdir(entry_path):
                candidate = os.path.join(entry_path, "python.exe")
                if os.path.isfile(candidate):
                    return candidate
        return None

    def find_npm_cli(self):
        """在便携 Node 目录下查找 npm-cli.js, 找不到返回 None
        注意: Linux/Mac 的 tar.gz 里 node 在 bin/ 下、npm 在 lib/node_modules/npm;
              Windows 的 zip 里 node.exe 在顶层、npm 在 node_modules/npm,
              两者的 node 发行根目录取法不同, 需要按平台区分"""
        node_exe = self.find_node_exe()
        if node_exe is None:
            return None
        # Windows: node.exe 直接位于发行根目录, 根目录 = node.exe 所在目录
        # Linux/Mac: node 位于 bin/ 子目录, 根目录 = node.exe 上两级目录
        if sys.platform == "win32":
            node_root = os.path.dirname(node_exe)
        else:
            node_root = os.path.dirname(os.path.dirname(node_exe))
        candidates = [
            os.path.join(node_root, "lib", "node_modules", "npm", "bin", "npm-cli.js"),
            os.path.join(node_root, "node_modules", "npm", "bin", "npm-cli.js"),
        ]
        for candidate in candidates:
            if os.path.isfile(candidate):
                return candidate
        return None

    def node_bin_dir(self):
        """返回便携 Node 的 bin 目录 (用于加入 PATH 环境变量)"""
        node_exe = self.find_node_exe()
        if node_exe is None:
            return None
        return os.path.dirname(node_exe)

    def dsh_installed(self):
        """判断 dsh 是否已本地安装"""
        return os.path.isfile(os.path.join(DSH_DIR, DSH_BIN_JS))

    # ---------- 环境准备 ----------
    def prepare_python(self):
        """确保内置便携 Python 就绪, 缺失则自动下载 (供 start.bat 下次优先使用)
        返回 True 表示内置 Python 已就绪, False 表示下载失败(此时只做日志警示,
        不抛异常, 因为 dsh 服务本身由 Node 运行, 缺失内置 Python 不影响启动服务)。
        注意: 当前进程可能正由系统 Python 运行, 这里补齐的是"下次启动"用的内置解释器"""
        if self.find_python_exe() is not None:
            return True
        python_version = self.config.get("python_version", "3.10.20")
        python_release = self.config.get("python_release", "20260807")
        self.log("未检测到内置便携 Python, 开始自动下载 (版本 %s, 完整版自带 tkinter) ..."
                 % python_version)
        os.makedirs(PYTHON_DIR, exist_ok=True)
        archive_name = PYTHON_ARCHIVE_TEMPLATE.format(
            version=python_version, release=python_release)
        archive_path = os.path.join(RUNTIME_DIR, archive_name)
        # 依次尝试 国内镜像 -> GitHub 加速代理 -> 官方 (自动模式), 或仅尝试指定源。
        # 重点避坑 (2026-08-17): python 的国内源是 mirror.nju.edu.cn, 在部分机器/网络上
        # 会 SSL 握手失败 (实测 curl 退出码 35 / urllib 报 Errno 2), 而 Node/npm 的国内源
        # registry.npmmirror.com 是正常的。2026-11-12 补充: 用户反馈部分机器连 NJU 也一直
        # 失败 (0 字节/超时), 因此增加两个 GitHub 加速代理, 并**无条件**把官方 GitHub 源
        # 作为最后兜底 —— 即使 config.mirror="cn" 也要试 official, 避免"国内源失败就整体
        # 失败且无任何回退"。去重后确定源顺序。
        resolved_mirror, mirror_is_auto = self.resolve_mirror()
        if mirror_is_auto or resolved_mirror == "cn":
            source_order = ["cn", "proxy1", "proxy2", "official"]
        else:
            source_order = ["official"]
        source_order = list(dict.fromkeys(source_order))   # 去重, 保留顺序
        last_error = None
        for source in source_order:
            url = PYTHON_URL_TEMPLATE[source].format(
                release=python_release,
                archive=urllib.parse.quote(archive_name, safe=""))
            self.log("正在从 [%s] 下载便携 Python: %s" % (source, url))
            try:
                self.download_with_progress(url, archive_path)
                self.log("下载完成, 正在解压 ...")
                # python-build-standalone 的压缩包是 .tar.gz, 与 Node 的 zip 不同, 需用 tarfile
                with tarfile.open(archive_path, "r:gz") as tar_handle:
                    # Python >= 3.12 的 tarfile 才支持 filter 参数(默认 data, 防路径逃逸/净化元数据);
                    # 内置便携 Python 是 3.10 (不支持 filter), 而 start.bat 可能用系统 python 兜底。
                    # 按版本判断: 高版本显式传 filter 消除 3.14 的 DeprecationWarning, 低版本则省略,
                    # 避免在 3.10 上传 filter 报 TypeError。
                    if sys.version_info >= (3, 12):
                        tar_handle.extractall(PYTHON_DIR, filter="data")
                    else:
                        tar_handle.extractall(PYTHON_DIR)
                if os.path.exists(archive_path):
                    os.remove(archive_path)      # 清理压缩包
                python_exe = self.find_python_exe()
                if python_exe is not None:
                    self.log("内置便携 Python 就绪: %s" % python_exe)
                    return True
                raise RuntimeError("解压后未找到 python.exe")
            except Exception as error:
                last_error = error
                self.log("从 [%s] 下载失败: %s" % (source, error))
                if os.path.exists(archive_path):
                    os.remove(archive_path)
        self.log("便携 Python 自动下载失败: %s (可在 start.bat 里仍使用系统 Python, 或手动放入 runtime/python)"
                 % last_error)
        return False

    def detect_node_version(self, node_exe):
        """运行 node --version 读取实际版本号 (如 "24.22.1"), 读取失败返回 None"""
        try:
            completed = subprocess.run(
                [node_exe, "--version"],
                capture_output=True,
                text=True,
                timeout=20,
                creationflags=_SUBPROC_NO_WINDOW,
            )
        except Exception as error:
            self.log("读取 Node 版本失败: %s" % error)
            return None
        version_text = (completed.stdout or "").strip()
        if version_text.startswith("v"):
            version_text = version_text[1:]
        return version_text or None

    def cleanup_old_node_dirs(self, keep_version):
        """升级后清理 runtime/node 下其它版本的 Node 目录, 释放磁盘空间。
        只处理 node-v* 目录; 旧版本可能仍被占用 (删除失败), 此时只记日志, 不影响启动
        (find_node_exe 会优先选择版本号最高的目录)。"""
        keep_prefix = "node-v" + keep_version + "-"
        if not os.path.isdir(NODE_DIR):
            return
        for entry_name in os.listdir(NODE_DIR):
            if not entry_name.startswith("node-v"):
                continue
            if entry_name.startswith(keep_prefix):
                continue
            entry_path = os.path.join(NODE_DIR, entry_name)
            if not os.path.isdir(entry_path):
                continue
            try:
                shutil.rmtree(entry_path)
                self.log("已清理旧版 Node 目录: %s" % entry_name)
            except Exception as error:
                self.log("清理旧版 Node 目录失败 (可能被占用), 可稍后手动删除 %s: %s"
                         % (entry_name, error))

    def download_node(self, version):
        """下载并解压指定版本的便携 Node, 返回解压后的 node 可执行文件路径。
        解压目标是带版本号的子目录, 下载/解压失败不会破坏已有的可用 Node。"""
        os.makedirs(NODE_DIR, exist_ok=True)
        archive_name = "node-v%s-%s%s" % (version, NODE_PLATFORM, NODE_ARCHIVE_EXT)
        archive_path = os.path.join(NODE_DIR, archive_name)

        # 依次尝试 国内 -> 官方 (自动模式), 或仅尝试指定源
        source_order = ["cn", "official"] if self.resolve_mirror()[1] else [self.resolve_mirror()[0]]
        last_error = None
        for source in source_order:
            url = NODE_URL_TEMPLATE[source].format(
                version=version, platform=NODE_PLATFORM, ext=NODE_ARCHIVE_EXT)
            self.log("正在从 [%s] 下载 Node v%s: %s" % (source, version, url))
            try:
                self.download_with_progress(url, archive_path)
                self.log("下载完成, 正在解压 ...")
                self.extract_archive(archive_path, NODE_DIR)
                if os.path.exists(archive_path):
                    os.remove(archive_path)      # 清理压缩包
                node_exe = self.find_node_exe()
                if node_exe is None:
                    raise RuntimeError("解压后未找到 node 可执行文件")
                installed_version = self.detect_node_version(node_exe)
                if parse_version_tuple(installed_version) != parse_version_tuple(version):
                    raise RuntimeError("解压后的 Node 版本 v%s 与目标 v%s 不一致"
                                       % (installed_version, version))
                self.log("Node v%s 就绪: %s" % (installed_version, node_exe))
                return node_exe
            except Exception as error:
                last_error = error
                self.log("从 [%s] 下载失败: %s" % (source, error))
                if os.path.exists(archive_path):
                    os.remove(archive_path)

        raise RuntimeError("Node 下载失败: %s" % last_error)

    def prepare_node(self):
        """确保便携版 Node 就绪, 且版本不低于 config.node_version 与 dsh 的最低要求。
        dsh 0.2.3-alpha.2+ 的 engines 要求 Node 24.x >= 24.22.3 (26.x >= 26.13.1),
        旧绿色包里的 Node 24.22.1 / 22.x 会在启动时自动升级;
        升级失败只记日志并继续使用旧版本, 不阻断启动 (旧版 dsh 仍可运行)。"""
        node_exe = self.find_node_exe()
        configured_version_text = str(
            self.config.get("node_version", DEFAULT_CONFIG["node_version"])).strip()
        target_version_text = configured_version_text
        configured_version = parse_version_tuple(configured_version_text)
        minimum_version = parse_version_tuple(NODE_MIN_VERSION)
        # 老用户的 config.json 被更新程序保留 (不覆盖), 会一直写着 22.20.0;
        # 低于 dsh 最低要求时改用当前默认版本, 才能升级到本版本推荐的 Node。
        if configured_version is not None and minimum_version is not None \
                and configured_version < minimum_version:
            target_version_text = DEFAULT_CONFIG["node_version"]
            self.log("配置的 Node v%s 低于 dsh 要求 (>= v%s), 改用内置版本 v%s"
                     % (configured_version_text, NODE_MIN_VERSION, target_version_text))
            # 顺手把配置迁移到新版本, 避免每次启动都重复判断 (配置写盘失败只影响下次判断)
            self.config["node_version"] = target_version_text
            self.save_config()
        target_version = parse_version_tuple(target_version_text)

        if node_exe is not None:
            installed_version_text = self.detect_node_version(node_exe)
            installed_version = parse_version_tuple(installed_version_text)
            if installed_version is None or target_version is None:
                self.log("Node 已就绪: %s (版本识别失败, 跳过自动升级)" % node_exe)
                return node_exe
            if installed_version >= target_version:
                self.log("Node 已就绪: v%s (%s)" % (installed_version_text, node_exe))
                return node_exe
            self.log("内置 Node v%s 低于要求的 v%s, 开始自动升级 ..."
                     % (installed_version_text, target_version_text))
            try:
                upgraded_node_exe = self.download_node(target_version_text)
            except Exception as error:
                self.log("Node 自动升级失败, 继续使用旧版本 v%s: %s"
                         % (installed_version_text, error))
                return node_exe
            self.cleanup_old_node_dirs(target_version_text)
            return upgraded_node_exe

        self.log("未检测到便携版 Node, 开始自动下载 (版本 v%s) ..." % target_version_text)
        return self.download_node(target_version_text)

    def download_with_progress(self, url, target_path):
        """带进度提示的下载 (使用 urllib, 无第三方依赖)"""
        # 宽松 SSL 上下文, 避免个别镜像证书问题
        ssl_context = ssl.create_default_context()
        request = urllib.request.Request(url, headers={"User-Agent": "DSH-Launcher/1.0"})
        with urllib.request.urlopen(request, context=ssl_context, timeout=60) as response:
            total_size = int(response.headers.get("Content-Length", 0))
            downloaded = 0
            with open(target_path, "wb") as file_handle:
                while True:
                    chunk = response.read(1024 * 256)
                    if not chunk:
                        break
                    file_handle.write(chunk)
                    downloaded += len(chunk)
                    if total_size > 0:
                        percent = int(downloaded * 100 / total_size)
                        self.log("下载进度: %d%% (%d / %d KB)" % (
                            percent, downloaded // 1024, total_size // 1024))

    def extract_archive(self, archive_path, target_dir):
        """解压 zip 或 tar.gz 到目标目录"""
        if sys.platform == "win32":
            with zipfile.ZipFile(archive_path, "r") as zip_handle:
                zip_handle.extractall(target_dir)
        else:
            with tarfile.open(archive_path, "r:gz") as tar_handle:
                tar_handle.extractall(target_dir)

    def _stream_subprocess(self, command, cwd, env, timeout=None, log_prefix="",
                           heartbeat_interval=None):
        """以"实时逐行输出"方式运行子进程, 避免长时间无提示被误认为卡死.

        相比 subprocess.run 的一次性捕获 (装完才显示最后几行), 本方法在子进程
        运行时逐行把输出打到日志 (GUI 日志框 / 命令行终端), 让 npm/pnpm 安装
        与插件命令执行的进度实时可见, 也便于确认进程没有卡住或报错。
        返回 (退出码, 完整输出文本);
        timeout 超时则终止进程并抛 subprocess.TimeoutExpired (与 subprocess.run 一致)。
        log_prefix: 每行日志前附加的来源前缀, 如 "npm: " / "plugin: "。

        heartbeat_interval: 可选, 秒数 (如 15)。某些阶段子进程长时间只做本地 I/O
        (如 npm 抓完元数据后的 reify/安装链接阶段, http 日志级别没有任何网络请求
        输出), 日志会长时间静默、看着像卡死。开启后, 只要子进程仍在运行、且太久
        没有新输出, 就由本方法定时打一条"已运行 N 秒, 仍在执行"的心跳日志, 让用户
        确认没有卡住。默认 None = 不开启。
        """
        process = subprocess.Popen(
            command, cwd=cwd, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            creationflags=_SUBPROC_NO_WINDOW)
        collected_lines = []
        read_errors = []
        started_time = time.time()
        last_output_time = [started_time]
        alive_flag = [True]

        def read_output():
            """后台线程持续读取子进程输出: 逐行写日志并收集, 防止管道写满阻塞"""
            try:
                for line in process.stdout:
                    text = line.rstrip("\r\n")
                    if text.strip():
                        collected_lines.append(text)
                        self.log("%s%s" % (log_prefix, text))
                        last_output_time[0] = time.time()
            except Exception as error:
                read_errors.append(error)

        def heartbeat():
            """子进程仍在运行但长时间无新输出时, 定时打心跳, 避免被误判为卡死"""
            if not heartbeat_interval or heartbeat_interval <= 0:
                return
            while alive_flag[0] and process.poll() is None:
                time.sleep(max(1.0, float(heartbeat_interval)))
                if not alive_flag[0] or process.poll() is not None:
                    break
                # 仅在"确实静默超过间隔"时才打一条, 正常有输出时不打扰
                if time.time() - last_output_time[0] >= heartbeat_interval:
                    self.log("%s[进度] 已运行 %d 秒, 命令仍在执行 (暂无新输出, 请继续等待) ..."
                             % (log_prefix, int(time.time() - started_time)))
                    last_output_time[0] = time.time()   # 重置, 避免每轮重复刷屏

        reader_thread = threading.Thread(target=read_output, daemon=True)
        reader_thread.start()
        if heartbeat_interval and heartbeat_interval > 0:
            heartbeat_thread = threading.Thread(target=heartbeat, daemon=True)
            heartbeat_thread.start()
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise
        finally:
            alive_flag[0] = False   # 结束心跳线程
        # 极少数情况: 子进程派生的孙进程仍持有输出管道句柄, 导致管道未到 EOF,
        # 读取线程会一直阻塞; 这里限时等待, 不阻塞主流程 (输出内容已完整收集)。
        reader_thread.join(timeout=5)
        return process.returncode, "\n".join(collected_lines)

    def install_dsh(self, package_spec=None):
        """执行 dsh 的 npm 安装 (仅负责安装, 不判断是否已存在)
        package_spec: 默认为 self.config["dsh_package"] (即装 latest);
                     可传 "@deepseek-ai/dsh@<版本>" 或 "@deepseek-ai/dsh@next" 指定版本/标签。
        返回 True 表示安装成功; 供 prepare_dsh 首次安装与 update_dsh 更新时复用"""
        if package_spec is None:
            package_spec = self.config["dsh_package"]
        self.log("开始安装 %s ..." % package_spec)
        os.makedirs(DSH_DIR, exist_ok=True)
        self.ensure_runtime_dirs()

        # 优先用便携 Node 自带的 npm; 否则退回系统 node/npm
        npm_cli = self.find_npm_cli()
        node_exe = self.find_node_exe()
        # 通用安装参数: 所有缓存/配置都落在本地 runtime, 不写用户主目录
        install_options = [
            "--prefix", DSH_DIR,
            "--cache", NPM_CACHE_DIR,
            "--userconfig", NPM_USER_CONFIG,
            "--no-audit", "--no-fund",
            # 关键: 我们以"管道方式"运行 npm (非 TTY)。此时 npm 默认日志级别的下载
            # 过程输出会被抑制, 装完才丢一行汇总, 导致安装期间日志框毫无动静、像卡死。
            # http 级别会让每个包的 HTTP 下载完成时实时吐一行, 让进度可见; 又不会像
            # verbose 那样刷爆日志框/拖卡 GUI (下载并行, 每秒约几行, 平滑可控)。
            "--loglevel=http",
        ]
        # 组装一条 npm install 命令的小辅助 (registry 传 None 表示不带 --registry 参数)
        def build_install_command(registry=None):
            registry_args = ["--registry=%s" % registry] if registry else []
            if npm_cli is not None and node_exe is not None:
                self.log("使用便携 Node 自带的 npm 进行安装")
                return [node_exe, npm_cli, "install"] + install_options + registry_args + [package_spec]
            self.log("使用系统 npm 进行安装 (请确保已安装 Node.js)")
            return ["npm", "install"] + install_options + registry_args + [package_spec]

        # 根据镜像配置选择主源注册表 (cn=npmmirror / official=npmjs; auto 默认国内)。
        # auto 模式同样固定到主源, 保证走的源确定、且能对"国内镜像滞后"做官方源兜底
        # (与 Python 下载路径"国内源失败就到官方源, 绝不整体失败"同一理念)。
        mirror, _is_auto = self.resolve_mirror()
        primary_registry = NPM_REGISTRY[mirror]
        self.log("使用镜像源: %s" % primary_registry)
        command = build_install_command(primary_registry)

        env = self.build_env()
        self.log("正在安装 dsh (首次安装可能需要几分钟, 请耐心等待; npm 输出会实时显示, 请留意进度) ...")
        return_code, output_text = self._stream_subprocess(
            command, cwd=DSH_DIR, env=env, log_prefix="npm: ",
            # 60s 空闲心跳: npm 抓完元数据后的 reify/安装链接阶段是纯本地 I/O,
            # http 日志无网络输出会长时间静默, 心跳可让用户确认没卡死 (@see 需求 #59)。
            # 默认 60 秒一次即可, 太频繁会刷屏 (2026-08-20 用户: 15s 改 60s)。
            heartbeat_interval=60)

        # ---- 国内镜像滞后兜底 (2026-09-09, 优化源问题) ----
        # 若主源是 cn 且报"版本不存在 / 域名解析失败"类错误 (ETARGET / E404 /
        # ENOTFOUND / No matching version), 大概率是 npmmirror 未同步到目标 alpha
        # (prerelease 走得快, 镜像常滞后, 实测 0.1.5-alpha.2 就缺 dsh-base 版本),
        # 自动切官方源 https://registry.npmjs.org 重试一次, 再把失败抛给用户。
        need_fallback = (
            return_code != 0
            and primary_registry != NPM_REGISTRY["official"]
            and any(marker in output_text for marker in (
                "ETARGET", "E404", "ENOTFOUND", "No matching version")))
        if need_fallback:
            if self._v24_registry_reachable(NPM_REGISTRY["official"]):
                self.log("[提示] 主源 %s 未找到目标版本 (疑似镜像未同步, 改用官方源重试一次)" % primary_registry)
                command = build_install_command(NPM_REGISTRY["official"])
                return_code, output_text = self._stream_subprocess(
                    command, cwd=DSH_DIR, env=env, log_prefix="npm: ", heartbeat_interval=60)
            else:
                # v24(7): 官方源不可达时不再盲重试 —— 否则会挂满 600 秒才失败, 日志无输出
                self.log("[提示] 主源 %s 未找到目标版本, 但官方源 %s 当前连不上, "
                         "跳过官方源重试 (避免长时间无响应)。请稍后重试或换用其他网络。"
                         % (primary_registry, NPM_REGISTRY["official"]))

        if return_code != 0 or not self.dsh_installed():
            raise RuntimeError("dsh 安装失败, 请检查网络后重试 (详见上方 npm 输出)")

        self.log("dsh 安装成功 (版本: %s)" % self.dsh_version())
        # 统一重打全部官方文件补丁: dsh 重装会还原 node_modules 内文件, 补丁必须重打。
        # 7 个补丁各自幂等, 调用序列与说明见 _apply_all_patches。
        lan_api_patched = self._apply_all_patches()
        # Origin 兼容补丁 (Chrome 150+ 无端口 Origin 会让 /api 全 403) 失败时给出醒目提示,
        # 不让用户"装上才发现用不了" (2026-08-17, 避坑 #56)。
        if not lan_api_patched:
            self.log(i18n.t('warn.lan_api_not_patched'))
        return True

    def prepare_dsh(self, force=False, package_spec=None):
        """确保 dsh 已本地安装, 缺失则自动 npm install
        参数 force: True 时即使已安装也强制重装 (用于「更新」场景)
        参数 package_spec: 传给 install_dsh 的包规格 (默认 None 装 latest)"""
        if not force and self.dsh_installed():
            self.log("dsh 已就绪: %s" % os.path.join(DSH_DIR, DSH_BIN_JS))
            return True
        if force:
            self.log("检测到强制更新, 开始重装 dsh ...")
        else:
            self.log("未检测到 dsh, 开始自动安装 %s ..." % self.config["dsh_package"])
        return self.install_dsh(package_spec=package_spec)

    def dsh_latest_version(self):
        """查询 npm 上 @deepseek-ai/dsh 的 latest 标签版本号 (只读, 不改动本地)。
        用 dsh_npm_registry_json() 直接 HTTP GET, 比 node 子进程更轻更快。
        查询失败返回 None。"""
        registry_data = self.dsh_npm_registry_json()
        if not registry_data:
            return None
        latest = (registry_data.get("dist-tags") or {}).get("latest")
        if latest:
            self.log("npm 上最新版本 (latest): %s" % latest)
        else:
            self.log("npm registry 未找到 latest 标签")
        return latest

    def dsh_dist_tags(self):
        """查询 npm 上 @deepseek-ai/dsh 的 latest / next 两个 dist-tag, 同时带发布时间。
        返回 dict: {"latest": {"version": str, "published_at": "YYYY-MM-DD HH:MM"},
                    "next":   {"version": str, "published_at": "YYYY-MM-DD HH:MM"}};
        整体失败返回 None。(官方发布策略: 一般正式在 latest, 预发布在 next)"""
        registry_data = self.dsh_npm_registry_json()
        if not registry_data:
            return None
        tags = registry_data.get("dist-tags") or {}
        time_map = registry_data.get("time") or {}
        result = {}
        for tag_name in ("latest", "next"):
            version = tags.get(tag_name)
            if not version:
                continue
            published_iso = time_map.get(version, "")
            published_at = published_iso.replace("T", " ")[:16] if published_iso else ""
            result[tag_name] = {
                "version": version,
                "published_at": published_at,
            }
        self.log("npm dist-tags: latest=%s next=%s"
                 % (result.get("latest", {}).get("version"),
                    result.get("next", {}).get("version")))
        return result

    def dsh_npm_registry_json(self):
        """直接 HTTP GET npm registry JSON (不走 node 子进程, 更轻更快)。
        返回完整 dict (含 dist-tags / versions / time 等) 或 None。
        用于 dsh_dist_tags / dsh_npm_versions / dsh_latest_version 复用。
        自动跟随镜像配置 (auto 模式下走 cn 镜像, 官方源兜底)。"""
        package_name = self.config["dsh_package"]
        mirror, _is_auto = self.resolve_mirror()
        registry_root = NPM_REGISTRY[mirror]
        url = "%s/%s" % (registry_root, package_name)
        fallback_url = NPM_REGISTRY["official"] + "/" + package_name \
            if mirror != "official" else None
        last_error = None
        for try_url in (url, fallback_url):
            if not try_url:
                continue
            try:
                self.log("正在查询 npm registry: %s" % try_url)
                request = urllib.request.Request(
                    try_url,
                    headers={"User-Agent": "DSH-Launcher/%s" % GREEN_VERSION})
                with urllib.request.urlopen(request, timeout=30) as response:
                    data = json.loads(response.read().decode("utf-8"))
                if data.get("dist-tags") or data.get("time"):
                    return data
                self.log("npm registry 返回数据缺少 dist-tags/time, 尝试下一个源")
            except Exception as error:
                last_error = error
                self.log("npm registry 查询失败 [%s]: %s" % (try_url, error))
        self.log("npm registry 查询全部失败: %s" % last_error)
        return None

    def _dsh_tag_to_version(self, tag_name):
        """把官方 GitHub release tag 解析成版本号 (动态, 不写死标签)。
        兼容形态: dsh-v0.1.2-alpha.1 / v0.1.2-alpha.1 / 0.1.2-alpha.1;
        解析不出合法版本号返回 None (如 release 名字非版本形态)"""
        tag = (tag_name or "").strip()
        if not tag:
            return None
        lowered = tag.lower()
        if lowered.startswith("dsh-v"):
            tag = tag[5:]
        elif lowered.startswith("dsh"):
            tag = tag[3:]
        if tag.startswith("v"):
            tag = tag[1:]
        if not tag or not re.match(r"^[\w.+-]+$", tag):
            return None
        return tag

    def dsh_github_releases(self, max_pages=5):
        """动态拉取官方 GitHub Releases 的**所有 tag** (分页, 不写死 latest/next)。
        官方发布策略: 正式/预发布都发在 GitHub Releases (tag 形如 dsh-v<version>),
        但**不一定同步发布到 npm** —— 本函数只负责列出所有 tag 及其发布说明,
        该版本是否已在 npm 可安装由 dsh_npm_versions() 另行判断。
        返回 list[dict] (按发布时间倒序, 最新在前):
        [{version, tag_name, prerelease, published_at, body}, ...];
        整体失败 (网络/解析) 返回 None"""
        owner = "deepseek-ai"
        repo = "deepseek-harness"
        all_releases = []
        page = 1
        try:
            while page <= max_pages:
                api_url = ("https://api.github.com/repos/%s/%s/releases"
                           "?per_page=100&page=%d" % (owner, repo, page))
                request = urllib.request.Request(
                    api_url, headers={"User-Agent": "DSH-Launcher/%s" % GREEN_VERSION})
                with urllib.request.urlopen(request, timeout=25) as response:
                    batch = json.loads(response.read().decode("utf-8"))
                if not batch:
                    break
                all_releases.extend(batch)
                if len(batch) < 100:
                    break
                page += 1
        except Exception as error:
            self.log("GitHub Releases 拉取失败: %s" % error)
            return None
        results = []
        for release in all_releases:
            tag_name = release.get("tag_name") or ""
            version = self._dsh_tag_to_version(tag_name)
            if not version:
                continue
            body = (release.get("body") or "").strip()
            max_len = 4000
            if len(body) > max_len:
                body = body[:max_len] + "\n...(发布说明过长已省略)"
            results.append({
                "version": version,
                "tag_name": tag_name,
                "prerelease": bool(release.get("prerelease")),
                "published_at": (release.get("published_at") or "").replace("T", " ")[:16],
                "body": body,
            })
        self.log("GitHub Releases 动态检测到 %d 个 tag, 最新: %s"
                 % (len(results), results[0]["version"] if results else "无"))
        return results

    def dsh_npm_versions(self):
        """查询 npm 上 @deepseek-ai/dsh 的**全部已发布版本 + 发布时间**。
        用 dsh_npm_registry_json() 一次拿到 dist-tags/versions/time,
        比起 node 子进程跑 npm view 更轻更快。
        返回 dict: {version_str: "YYYY-MM-DD HH:MM"} (只含真实版本号, 不含 modified);
        失败返回 None。调用方用 version in result 即可判断可安装,
        result.get(version) 可拿发布时间。"""
        registry_data = self.dsh_npm_registry_json()
        if not registry_data:
            return None
        time_map = registry_data.get("time") or {}
        result = {}
        # "time" 字段里除了各版本号, 还有 modified (包最后更新) 与 created (首次发布) 两个特殊 key
        for skip_key in ("modified", "created"):
            time_map.pop(skip_key, None)
        for version_key, iso_ts in time_map.items():
            if not isinstance(version_key, str) or not version_key.strip():
                continue
            published_at = iso_ts.replace("T", " ")[:16] if iso_ts else ""
            result[version_key] = published_at
        latest = sorted(result.keys())[-1] if result else "无"
        self.log("npm 已发布版本 %d 个, 最新: %s" % (len(result), latest))
        return result

    def dsh_version_notes(self, version):
        """获取 @deepseek-ai/dsh@<version> 的更新说明, 供「确认升级」对话框展示
        (需求 #57)。
        官方在 GitHub Releases 发布每个版本并带发布说明 (release note body,
        tag 形如 dsh-v0.1.0-rc.X), 这是**更新描述的正确来源**; 而 npm readme 为空。
        因此: 1) 优先从 GitHub Releases 拉该版本的发布说明;
        2) 网络失败时才回退到 npm registry 元数据拼装 (描述/发布时间/主页)。
        返回 str; 两个来源均失败返回 None"""
        package_name = self.config["dsh_package"]
        self.log("正在获取 %s@%s 的更新说明 ..." % (package_name, version))

        # 1) 优先: GitHub Releases 的发布说明 (官方带 body)
        github_notes = self.dsh_version_notes_from_github(version)
        if github_notes:
            return github_notes
        self.log("GitHub 未取到 %s 的发布说明, 回退 npm 元数据" % version)

        # 2) 回退: npm registry 元数据拼装
        mirror, _is_auto = self.resolve_mirror()
        registry_root = NPM_REGISTRY[mirror]
        metadata_url = "%s/%s" % (registry_root, package_name)
        try:
            request = urllib.request.Request(
                metadata_url, headers={"User-Agent": "DSH-Launcher/%s" % GREEN_VERSION})
            with urllib.request.urlopen(request, timeout=30) as response:
                data = json.loads(response.read().decode("utf-8"))
        except Exception as error:
            self.log("获取版本元数据失败: %s" % error)
            return None
        description = data.get("description") or ""
        homepage = data.get("homepage") or ""
        publish_time = (data.get("time") or {}).get(version) or ""
        readme = data.get("readme") or ""
        lines = []
        if description:
            lines.append("描述: %s" % description)
        if publish_time:
            lines.append("发布时间: %s" % publish_time)
        if homepage:
            lines.append("主页: %s" % homepage)
        if readme:
            lines.append("说明:")
            max_len = 2000
            if len(readme) > max_len:
                readme = readme[:max_len] + "\n...(README 过长已省略)"
            lines.append(readme)
        else:
            lines.append("(未能获取该版本的发布说明, 可到主页查看官方文档。)")
        return "\n".join(lines)

    def dsh_version_notes_from_github(self, version):
        """从官方 GitHub Releases 读取指定版本 (tag 形如 dsh-v<version>) 的
        发布说明 (release body)。批量拉最近 Releases 再按 tag/name 匹配 version,
        避免硬编码 tag 前缀导致误判; 返回 str 或 None (含无权限/网络失败)"""
        owner = "deepseek-ai"
        repo = "deepseek-harness"
        api_url = ("https://api.github.com/repos/%s/%s/releases?per_page=30"
                   % (owner, repo))
        try:
            request = urllib.request.Request(
                api_url, headers={"User-Agent": "DSH-Launcher/%s" % GREEN_VERSION})
            with urllib.request.urlopen(request, timeout=25) as response:
                releases = json.loads(response.read().decode("utf-8"))
        except Exception as error:
            self.log("GitHub Releases 访问失败: %s" % error)
            return None
        target = version.lstrip("v")
        for release in releases:
            tag = self._dsh_tag_to_version(release.get("tag_name") or "")
            name = (release.get("name") or "").lstrip("v")
            if target in (tag, name):
                body = release.get("body") or ""
                if not body.strip():
                    self.log("版本 %s 的 GitHub Release body 为空" % version)
                    return None
                # 发布说明只取前段, 避免弹窗过长
                max_len = 6000
                if len(body) > max_len:
                    body = body[:max_len] + "\n...(正文过长已省略)"
                return body.strip()
        self.log("GitHub Releases 中未找到版本 %s" % version)
        return None

    def backup_dsh(self):
        """把当前已安装的 dsh 目录备份到统一备份目录 BACKUP_DIR/dsh-<版本>-<时间戳> 下。

        (2026-11-29 优化) 备份方式改为「同卷重命名」优先:
        runtime\\dsh -> runtime\\backup\\dsh-<版本>-<时间戳> 只是一次目录元数据操作,
        秒级完成 (旧实现 shutil.copytree 全量复制含 node_modules, 实测约 5 分 25 秒,
        完全违背「打开即用」目标)。仅当重命名不可行 (跨卷 / 文件被占用等) 才退回
        全量复制, 行为与旧版一致。

        重要语义变化: 重命名成功后 runtime\\dsh 已不存在 (被整体移走), 调用方在后续
        安装失败时必须调用 rollback_dsh_from_backup() 把它移回来, 否则本机会没有
        可用的 dsh。是否发生移动记录在 self._dsh_backup_moved。

        返回备份目录绝对路径; 若当前未安装 dsh 返回 None"""
        self._dsh_backup_moved = False
        if not self.dsh_installed():
            return None
        version = self.dsh_version()
        os.makedirs(BACKUP_DIR, exist_ok=True)
        stamp = time.strftime("%Y%m%d%H%M%S")
        backup_dir = os.path.join(BACKUP_DIR, "dsh-%s-%s" % (version, stamp))
        if os.path.exists(backup_dir):
            backup_dir = os.path.join(
                BACKUP_DIR, "dsh-%s-%s-%d" % (version, stamp, os.getpid()))
        started_at = time.time()
        self.log("正在备份旧版本 dsh (%s) ..." % version)
        try:
            os.rename(DSH_DIR, backup_dir)
            self._dsh_backup_moved = True
            self.log("备份完成 (同卷重命名, 用时 %.2f 秒): %s"
                     % (time.time() - started_at, backup_dir))
            return backup_dir
        except Exception as rename_error:
            self.log("[提示] 重命名备份不可用 (%s), 改为全量复制备份 "
                     "(较慢, 请稍候) ..." % rename_error)
            if os.path.isdir(backup_dir):
                shutil.rmtree(backup_dir, ignore_errors=True)
        try:
            shutil.copytree(DSH_DIR, backup_dir)
            self.log("备份完成 (全量复制, 用时 %.1f 秒): %s"
                     % (time.time() - started_at, backup_dir))
            return backup_dir
        except Exception as error:
            self.log("备份失败: %s" % error)
            return None

    def rollback_dsh_from_backup(self, backup_dir):
        """把备份目录移回为 runtime\\dsh, 使服务恢复到升级前可启动的状态。

        用于升级失败 (npm 安装失败 / 新版本装完起不来) 时的可靠回滚:
        1) 尽力停掉可能残留的服务进程, 释放 dsh 目录内文件句柄;
        2) 把安装失败的残骸整体挪到 BACKUP_DIR/failed-<时间戳> (不直接删除, 便于排查);
        3) 把备份目录移回 runtime\\dsh (跨卷等重命名失败时退回全量复制);
        4) 校验 dsh 入口文件存在, 返回 True 表示回滚成功且旧版本可被正常启动。
        """
        if not backup_dir or not os.path.isdir(backup_dir):
            self.log("[回滚] 备份目录不存在, 无法回滚: %s" % backup_dir)
            return False
        started_at = time.time()
        try:
            self.stop_server()
        except Exception as error:
            self.log("[回滚] 停止服务时出现异常 (忽略并继续): %s" % error)
        # 1) 残骸挪走 (挪不动再直接删)
        if os.path.exists(DSH_DIR):
            failed_dir = os.path.join(
                BACKUP_DIR, "failed-%s" % time.strftime("%Y%m%d%H%M%S"))
            try:
                os.rename(DSH_DIR, failed_dir)
                self.log("[回滚] 安装失败的新版本已挪到: %s" % failed_dir)
            except Exception as error:
                self.log("[回滚] 挪走安装失败目录失败 (%s), 改为直接删除" % error)
                try:
                    shutil.rmtree(DSH_DIR)
                except Exception as delete_error:
                    self.log("[回滚] 删除安装失败目录也失败: %s" % delete_error)
                    return False
        # 2) 备份移回
        try:
            os.rename(backup_dir, DSH_DIR)
            self.log("[回滚] 备份已移回: %s" % DSH_DIR)
        except Exception as error:
            self.log("[回滚] 备份移回失败 (%s), 改为全量复制恢复" % error)
            try:
                shutil.copytree(backup_dir, DSH_DIR)
                shutil.rmtree(backup_dir, ignore_errors=True)
            except Exception as copy_error:
                self.log("[回滚] 全量复制恢复失败: %s" % copy_error)
                return False
        # 3) 校验旧版本可用
        rolled_back = self.dsh_installed()
        if rolled_back:
            self.log("[回滚] 成功, 已恢复旧版本 dsh (%s), 用时 %.1f 秒"
                     % (self.dsh_version(), time.time() - started_at))
        else:
            self.log("[回滚] 备份已移回但入口文件校验失败, 请手动重新安装环境")
        return rolled_back

    def _prune_old_dsh_backups(self, keep=1):
        """升级成功后按轮转策略清理历史备份: 只保留最近 keep 份 dsh-* 版本备份
        与最近 1 份 failed-* 失败残骸, 其余删除, 避免备份目录无限膨胀。
        返回删除的条目数。"""
        removed = 0
        try:
            if not os.path.isdir(BACKUP_DIR):
                return 0
            version_backups = []
            failed_backups = []
            for entry in os.listdir(BACKUP_DIR):
                full_path = os.path.join(BACKUP_DIR, entry)
                if not os.path.isdir(full_path):
                    continue
                if entry.startswith("dsh-"):
                    version_backups.append(full_path)
                elif entry.startswith("failed-"):
                    failed_backups.append(full_path)
            version_backups.sort(key=lambda path: os.path.getmtime(path), reverse=True)
            failed_backups.sort(key=lambda path: os.path.getmtime(path), reverse=True)
            for path in version_backups[max(0, int(keep)):]:
                shutil.rmtree(path, ignore_errors=True)
                removed += 1
            for path in failed_backups[1:]:
                shutil.rmtree(path, ignore_errors=True)
                removed += 1
            if removed:
                self.log("已按轮转策略清理 %d 份过期备份 (保留最近 %d 份版本备份)"
                         % (removed, max(1, int(keep))))
        except Exception as error:
            self.log("[提示] 清理过期备份失败 (不影响升级结果): %s" % error)
        return removed

    def update_dsh(self, target_version=None):
        """更新 dsh 到目标版本: 按配置先备份旧版 (默认开启), 再强制重装指定版本
        target_version: None 时装 latest (与旧行为一致); 否则装 target_version 对应版本。
        返回更新后的版本号; 失败抛出异常"""
        if target_version is None:
            latest = self.dsh_latest_version()
            if latest is None:
                raise RuntimeError("无法获取最新版本号, 更新已取消")
            package_spec = self.config["dsh_package"]
            self.log("当前版本: %s, 将更新到 latest: %s"
                     % (self.dsh_version(), latest))
        else:
            package_spec = "%s@%s" % (self.config["dsh_package"], target_version)
            self.log("当前版本: %s, 将更新到指定版本: %s"
                     % (self.dsh_version(), target_version))
        # 升级前自动备份 (可在「常规设置」关闭)。
        # 开启时: 备份失败会取消更新, 避免无备份状态下覆盖导致无法回退;
        # 关闭时: 直接覆盖安装, 出问题将无法回退旧版 (由用户自行承担)。
        auto_backup = bool(self.config.get("auto_backup_on_dsh_upgrade", True))
        backup_dir = None
        upgrade_started_at = time.time()
        backup_seconds = 0.0
        install_seconds = 0.0
        heal_seconds = 0.0
        if auto_backup:
            backup_started_at = time.time()
            backup_dir = self.backup_dsh()
            backup_seconds = time.time() - backup_started_at
            if backup_dir is None:
                raise RuntimeError(
                    "备份旧版本失败, 已取消更新 (避免数据丢失)。"
                    "如确认不需要备份, 可在「常规设置」取消勾选"
                    "「升级 DSH 前自动备份」后重试")
        else:
            self.log("[提示] 已关闭升级前自动备份, 直接覆盖安装 (出问题将无法回退旧版)")
        # 备份完成 (或已关闭备份) 后, 强制重装目标版本 (prepare_dsh 的 force 会跳过已存在检查)
        install_started_at = time.time()
        install_error = None
        installed = False
        try:
            installed = self.prepare_dsh(force=True, package_spec=package_spec)
        except Exception as error:
            installed = False
            install_error = error
        install_seconds = time.time() - install_started_at
        if not installed:
            # 升级失败: 若旧版本是被重命名移走的 (runtime\dsh 已不存在), 必须回滚,
            # 否则本机会处于「没有可用 dsh」的状态, 网页版直接打不开。
            rolled_back = False
            if backup_dir is not None:
                rolled_back = self.rollback_dsh_from_backup(backup_dir)
            failure_text = str(install_error) if install_error else "dsh 重装失败"
            self.log("升级失败 (备份 %.1f 秒, 安装 %.1f 秒): %s"
                     % (backup_seconds, install_seconds, failure_text))
            if backup_dir is not None and rolled_back:
                raise RuntimeError("%s; 已自动回滚到升级前的旧版本, 可正常继续使用"
                                   % failure_text)
            if backup_dir is not None:
                raise RuntimeError("%s; 回滚失败, 请在启动器里点「重新安装环境」修复"
                                   % failure_text)
            raise RuntimeError("%s, 更新已取消" % failure_text)
        # ---- 升级后自愈 (2026-08-31, 需求): 新核心可能与旧插件/依赖不兼容, 自动修复 ----
        # 先清理不兼容 bundle, 再补齐/同步依赖, 最后重建依赖树并冒烟验证启动;
        # 任一步失败只记警告, 不阻断"更新已成功"的返回 (用户仍可手动重启服务排查)。
        try:
            heal_started_at = time.time()
            self._heal_after_core_upgrade()
            heal_seconds = time.time() - heal_started_at
        except Exception as error:
            heal_seconds = time.time() - heal_started_at
            self.log("[警告] dsh 升级后自愈失败 (可手动重启服务或重新安装环境): %s" % error)
        self.log("更新完成, 当前版本: %s" % self.dsh_version())
        if backup_dir is not None:
            self.log("旧版本备份在: %s" % backup_dir)
            # 升级成功后才按轮转策略清理过期备份 (失败时备份要留着做回滚)
            self._prune_old_dsh_backups(keep=1)
        self.log("升级耗时统计: 备份 %.1f 秒%s, 安装 %.1f 秒, 自愈 %.1f 秒, 合计 %.1f 秒"
                 % (backup_seconds,
                    " (同卷重命名)" if getattr(self, "_dsh_backup_moved", False) else "",
                    install_seconds, heal_seconds, time.time() - upgrade_started_at))
        return self.dsh_version()

    # ---------- 升级后自愈 (dsh 核心升级 -> profile 依赖/插件兼容性自动修复) ----------
    # 背景: dsh 升级后旧插件可能与新版核心不兼容 (模块导出被删、peer 依赖因
    # pnpm-workspace.yaml 的 autoInstallPeers: false 未自动安装等), 任一关键插件
    # 加载失败会让整个插件树起不来 (2026-08-31 实测 0.1.2-alpha.2, 见 DEV_NOTES 避坑 45)。
    # 以下是根治项: update_dsh 成功后自动走一遍"移除不兼容 -> 修复依赖 -> 重建 -> 冒烟验证"。
    def _heal_after_core_upgrade(self, profile=DEFAULT_PROFILE):
        """dsh 核心升级后的整体自愈流程 (按顺序执行):
        1) _remove_incompatible_bundles   移除已知黑名单/历史启动日志定位到的不兼容 bundle;
        2) _heal_profile_dependencies     补齐宿主核心的 peer 依赖 + 把插件声明的核心依赖
                                          同步到宿主已装版本;
        3) _rebuild_dependency_tree       用便携 pnpm 强制重建 profile 依赖树 (联网下载);
        4) _smoke_verify_core_upgrade     独立子进程冒烟启动验证; 起不来则从日志定位不兼容
                                          bundle 移除后重建重试 (最多 2 轮)。
        异常语义: 步骤 3 (依赖树重建) 失败会直接抛异常 (3 失败则 4 已无意义)。步骤 1/2/4
        的异常保护均只是局部的 (读日志 / 文件读写 / 单轮验证各自 try), 并非整体兜底 ——
        它们抛出未预期异常时会中断自愈流程并上抛给调用方。"""
        self.log("--- dsh 升级后自愈开始 (profile: %s) ---" % profile)
        removed = self._remove_incompatible_bundles(profile)
        if removed:
            self.log("已自动移除与新版核心不兼容的 bundle: %s" % ", ".join(removed))
        changed = self._heal_profile_dependencies(profile)
        if changed:
            self.log("已把 profile 及其插件依赖同步到新版核心 (需重建依赖树生效)")
        # 无论是否有改动都强制重建一次, 保证 node_modules 与新版核心完全一致
        self._rebuild_dependency_tree(profile)
        boot_ok = self._smoke_verify_core_upgrade(profile)
        if boot_ok:
            self.log("--- dsh 升级后自愈完成: 冒烟启动验证通过 ---")
        else:
            self.log("[警告] 升级后冒烟启动仍失败, 请查看 %s 日志或点击「重新安装环境」手动修复"
                     % LOG_FILE)

    def _host_core_versions(self):
        """扫描宿主核心 runtime/dsh/node_modules 下已安装包的版本, 返回 {包名: 版本}。
        同时覆盖 @deepseek-ai 作用域包与顶层非作用域包 (如 dsh-invariants)。
        供自愈逻辑把 profile 及其插件依赖同步到新版核心的版本。"""
        version_map = {}
        modules_root = os.path.join(DSH_DIR, "node_modules")
        if not os.path.isdir(modules_root):
            return version_map
        # 非作用域包 (顶层目录本身就是一个包)
        for entry_name in os.listdir(modules_root):
            if entry_name.startswith("@"):
                continue
            package_json = os.path.join(modules_root, entry_name, "package.json")
            if os.path.isfile(package_json):
                try:
                    with open(package_json, "r", encoding="utf-8") as file_handle:
                        manifest = json.load(file_handle)
                    version_map[entry_name] = manifest.get("version", "")
                except Exception:
                    continue
        # 作用域包 @deepseek-ai/*
        scoped_root = os.path.join(modules_root, "@deepseek-ai")
        if os.path.isdir(scoped_root):
            for entry_name in os.listdir(scoped_root):
                package_json = os.path.join(scoped_root, entry_name, "package.json")
                if os.path.isfile(package_json):
                    try:
                        with open(package_json, "r", encoding="utf-8") as file_handle:
                            manifest = json.load(file_handle)
                        version_map["@deepseek-ai/%s" % entry_name] = manifest.get("version", "")
                    except Exception:
                        continue
        return version_map

    def _host_peer_dependencies(self):
        """收集宿主核心需要 profile 补装的 peerDependencies 包名集合。
        只收集「宿主核心所有 @deepseek-ai 包都依赖、且宿主自身无法闭环提供」的 peer。
        排除规则:
        1) peer 本身也是 @deepseek-ai/* — runtime 内部 peer 互相引用, 由 runtime 自己
           闭环解决, 不应泄漏到 profile (这是之前 package.json 被污染的根因之一);
        2) peer 在宿主 node_modules 里已存在 — runtime 自己能解决;
        3) peer 在宿主 dependencies / bundledDependencies 里声明 — runtime 自己装了。
        这些情况下 profile 都不需要管。"""
        peer_names = set()
        scoped_root = os.path.join(DSH_DIR, "node_modules", "@deepseek-ai")
        runtime_modules_root = os.path.join(DSH_DIR, "node_modules")
        if not os.path.isdir(scoped_root):
            return peer_names
        # 先扫 runtime node_modules 里实际存在的包 (含作用域和非作用域)
        runtime_present = set()
        if os.path.isdir(runtime_modules_root):
            for entry_name in os.listdir(runtime_modules_root):
                runtime_present.add(entry_name)
        for entry_name in os.listdir(scoped_root):
            package_json = os.path.join(scoped_root, entry_name, "package.json")
            if not os.path.isfile(package_json):
                continue
            try:
                with open(package_json, "r", encoding="utf-8") as file_handle:
                    manifest = json.load(file_handle)
            except Exception:
                continue
            peers = manifest.get("peerDependencies") or {}
            for peer_name in peers:
                # 过滤规则 1: peer 是 @deepseek-ai/* — runtime 内部闭环, 跳过
                if peer_name.startswith("@deepseek-ai/"):
                    continue
                # 过滤规则 2: peer 在 runtime node_modules 里已存在 — runtime 自己解决
                if peer_name in runtime_present:
                    continue
                # 通过所有过滤, 这才是 profile 需要补的
                peer_names.add(peer_name)
        return peer_names

    @staticmethod
    def _strip_version_spec(spec):
        """去掉依赖版本说明里的范围操作符 (^ ~ > < = 及空格), 返回裸版本号。
        仅用于自愈时判断"声明的版本是否与宿主版本一致", 不参与真实解析。"""
        return re.sub(r"[^0-9A-Za-z.+-]", "", str(spec or "").strip())

    def _sync_manifest_core_deps(self, manifest, version_map, package_label, quiet=False):
        """把单个 package.json 里 dependencies 的 @deepseek-ai/* (及 dsh-invariants 等核心)
        依赖同步到宿主已装版本。声明版本与宿主一致时跳过; 不一致则改写成宿主精确版本。
        返回是否发生了改动。package_label 仅用于日志描述。
        quiet=True 时只做归一化不写日志 (给"比较两侧清单是否等价"用, 避免刷日志)。

        2026-11-04 (dsh 0.2.2-rc.1 适配): **peerDependencies 不再同步**。原因:
          - 宿主 dsh 系列是 prerelease 版本 (0.2.1-rc.5 / 0.2.2-rc.1 ...), semver
            规定 "带 prerelease 的版本只在范围里出现同一 major.minor.patch 的
            prerelease 比较器时才满足" —— 也就是说 `>=0.2.1-rc.5 <0.3.0`、`^0.2.1-rc.5`
            这些范围**都不能**匹配下一个 `0.2.2-rc.1`, 任何"诚实写范围"的写法都会被判不满足;
          - 若这里继续把 peer 改写为宿主精确版本, 插件源码会被永久钉死在当前宿主版本,
            宿主一升级就触发 ERESOLVE / 安装失败, 而且本函数会把我们改回的范围又覆盖成
            精确版本 (等于白改)。
          - 结论: 插件 peer 统一写 `"*"` (cordis/schemastery 这类有正式版的依赖写 `^x.y.z`),
            版本兼容交给宿主运行时; 这里只同步 dependencies (npm/pnpm 真实解析的字段)。"""
        changed = False
        for section_name in ("dependencies",):
            dependencies = manifest.get(section_name) or {}
            for package_name in list(dependencies.keys()):
                if package_name not in version_map:
                    continue
                host_version = version_map[package_name]
                if not host_version:
                    continue
                declared_spec = dependencies[package_name]
                if self._strip_version_spec(declared_spec) == self._strip_version_spec(host_version):
                    continue
                dependencies[package_name] = host_version
                if not quiet:
                    self.log("同步 %s 的核心依赖 %s: %s -> %s"
                             % (package_label, package_name, declared_spec, host_version))
                changed = True
        return changed

    # ---------- profile writer lock 孤儿锁自愈 (2026-12-15) ----------
    # 背景: dsh-atomic-write 的 writer lock 靠锁文件里写入的 PID 判断持有者是否已退出。
    # 若锁文件是 0 字节 (进程在写入自己的 PID 之前就被杀掉/断电), 就不存在任何"可判定
    # 已退出"的 PID, 也无法合法接管 → 该文件永久卡住之后所有对 profile 的写入:
    # 保存设置 (POST /api/settings/mutate) 直接 writer lock 超时, pnpm 安装依赖失败,
    # 重启服务和重装插件都不会自愈。实测故障: profiles\web\package.json.lock 为 0 字节,
    # 导致「预览版说明」弹窗点「继续」一直报保存失败。
    # 处理: 启动服务 / 准备环境 / 升级冒烟验证 (含重试) 前统一清理, 幂等。

    def _lock_pid_alive(self, pid):
        """判断 PID 是否仍在运行。不用 os.kill —— 在 Windows 上 os.kill 对任意 PID
        会走 TerminateProcess, 可能误杀别人的进程。"""
        if not isinstance(pid, int) or pid <= 0:
            return False
        if pid == os.getpid():
            return True
        if sys.platform == "win32":
            import ctypes
            kernel32 = ctypes.windll.kernel32
            process_query_limited_information = 0x1000
            still_active = 259
            handle = kernel32.OpenProcess(
                process_query_limited_information, False, pid)
            if not handle:
                return False          # 打不开 = PID 不存在 (ERROR_INVALID_PARAMETER)
            try:
                exit_code = ctypes.c_ulong()
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return False
                return exit_code.value == still_active
            finally:
                kernel32.CloseHandle(handle)
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def _orphan_lock_reason(self, lock_path):
        """判定某把 writer lock 是否为孤儿锁; 是则返回原因描述, 健康则返回 None。
        判为孤儿的条件 (满足任一):
          1) 0 字节空锁 (且创建已超过 60 秒, 避开另一进程刚建文件还没写 PID 的瞬间);
          2) 内容里找不到合法 PID (无法靠 PID 判定持有者, 永远解锁不了);
          3) 锁里记录的 PID 已不存在 (持有者进程已退出, 没人会再来释放)。
        除以上三种外一律不动, 避免误删真正的活锁。"""
        try:
            stat_result = os.stat(lock_path)
        except OSError:
            return None
        try:
            with open(lock_path, "rb") as file_handle:
                raw = file_handle.read(4096)
        except OSError:
            return None
        text = raw.decode("utf-8", "ignore").strip()
        if not text:
            if time.time() - stat_result.st_mtime < 60:
                return None
            return "0 字节空锁"
        match = re.search(r"-?\d+", text)
        if not match:
            return "锁内容无合法 PID (%r)" % text[:40]
        try:
            pid = int(match.group(0))
        except ValueError:
            return "锁内容无合法 PID (%r)" % text[:40]
        if pid <= 0:
            return "锁内容无合法 PID (%r)" % text[:40]
        if self._lock_pid_alive(pid):
            return None
        return "持有者 PID %d 已退出" % pid

    def heal_profile_writer_locks(self, reason="启动前"):
        """清理 DSH_HOME 及各 profile 目录下残留的孤儿 writer lock (*.lock)。
        幂等: 锁健康时什么都不做。返回被清理的锁文件路径列表。单个失败只记日志,
        绝不抛出 —— 清理失败不应该阻断启动。"""
        removed = []
        try:
            home_dir = DSH_HOME_DIR
        except Exception:
            return removed
        base = os.path.join(home_dir, "profiles")
        candidate_dirs = [home_dir, base]
        if os.path.isdir(base):
            try:
                for name in sorted(os.listdir(base)):
                    each_dir = os.path.join(base, name)
                    if os.path.isdir(each_dir):
                        candidate_dirs.append(each_dir)
            except OSError:
                pass
        for directory in candidate_dirs:
            if not os.path.isdir(directory):
                continue
            try:
                names = sorted(os.listdir(directory))
            except OSError:
                continue
            for name in names:
                if not name.endswith(".lock"):
                    continue
                lock_path = os.path.join(directory, name)
                if not os.path.isfile(lock_path):
                    continue
                try:
                    orphan_reason = self._orphan_lock_reason(lock_path)
                except Exception:
                    orphan_reason = None
                if not orphan_reason:
                    continue
                try:
                    os.remove(lock_path)
                except OSError as error:
                    self.log("[锁自愈] 清理失败 (%s): %s" % (orphan_reason, error))
                    continue
                removed.append(lock_path)
                self.log("[锁自愈] %s 清理孤儿 writer lock: %s (%s)"
                         % (reason, lock_path, orphan_reason))
        return removed

    def _clean_profile_manifest(self, profile=DEFAULT_PROFILE):
        """清洗 profile package.json 里被污染的依赖 (防线):
        自愈逻辑的副作用: runtime 内部的 @deepseek-ai/* 包被错误地写入 profile 的
        dependencies, 导致 package.json 膨胀到 100+ 个依赖 (96 个都是不该在这的
        内部包)。本方法在其他自愈步骤之前执行, 把污染依赖删掉, 只保留真正的
        本地插件 (file:) 和用户主动通过 pnpm add 安装的外部插件。
        删除判定 (同时满足):
        1) 名字是黑名单前缀 (@deepseek-ai/* / cordis* / schemastery / node-addon*)
           或 是 dsh-* 前缀的顶层包 (runtime 的 dsh-xxx 内部模块, 不是插件);
        2) 不是 file: 本地插件 (本地插件在 plugins/ 目录下, 以 file: 协议声明)。
        其他名字不在这个黑名单里的依赖 (如 dsh-ollama, dsh-archive-purge 等) 一律保留,
        即使它们碰巧也在 runtime 里有同名——因为可能是用户装了不同版本的。"""
        manifest = self.read_profile_manifest(profile)
        if manifest is None:
            return False
        dependencies = manifest.get("dependencies") or {}
        if not dependencies:
            return False
        version_map = self._host_core_versions()
        removed_packages = []
        for package_name in list(dependencies.keys()):
            spec = str(dependencies[package_name] or "")
            # file: 本地插件永远保留
            if spec.startswith("file:"):
                continue
            # 清洗判定: 属于黑名单前缀之一
            # 对于 dsh-* 非 scoped 顶层包, 还要额外检查:
            #   runtime 里是否有对应的 scoped 版 (@deepseek-ai/dsh-*)
            #   或 version_map 里有精确名
            is_runtime_internal = (
                package_name.startswith("@deepseek-ai/")
                or package_name.startswith("cordis")
                or package_name.startswith("schemastery")
                or package_name.startswith("node-addon-")
                or (
                    package_name.startswith("dsh-")
                    and (
                        package_name in version_map
                        or "@deepseek-ai/%s" % package_name in version_map
                    )
                )
            )
            if not is_runtime_internal:
                continue
            del dependencies[package_name]
            removed_packages.append(package_name)
        if removed_packages:
            self.log("[清洗] 发现并移除 %d 个被污染的 runtime 内部依赖: %s"
                     % (len(removed_packages), ", ".join(removed_packages[:10])
                        + (" ..." if len(removed_packages) > 10 else "")))
            self.write_profile_manifest(profile, manifest)
            return True
        return False

    def _heal_profile_dependencies(self, profile=DEFAULT_PROFILE):
        """升级 dsh 后自动修复 profile 依赖 (自愈第二步):
        0) 先清洗 package.json 里被污染的 runtime 内部依赖 (防线, 必须最先执行);
        1) 补充宿主核心声明的 peer 依赖到 profile 的 dependencies (autoInstallPeers: false
           下 pnpm 不会自动装, 缺了会导致插件 import 宿主核心时报 not in cache);
        2) 把 profile 自身及 file: 本地插件 package.json 里的 @deepseek-ai/* 核心依赖
           同步到宿主已装版本 (避免插件钉在旧版核心上导致模块导出不匹配)。
        返回是否发生了改动 (改动后调用方需重建依赖树)。"""
        # ---- 0) 先清洗污染的 runtime 内部依赖 ----
        # 这是最关键的防线: 如果 package.json 已被污染 (96 个 @deepseek-ai/* 内部包),
        # 必须在做任何"补 peer"之前先清掉, 否则补 peer 会叠加在污染之上越补越多。
        self._clean_profile_manifest(profile)
        manifest = self.read_profile_manifest(profile)
        if manifest is None:
            self.log("[自愈] 未找到 profile 配置, 跳过依赖修复: %s" % profile)
            return False
        version_map = self._host_core_versions()
        changed = False
        # 1) 补 peer 依赖: 宿主核心声明了、但 profile 没显式声明的, 一律补成宿主精确版本
        dependencies = manifest.setdefault("dependencies", {})
        for peer_name in self._host_peer_dependencies():
            if peer_name in dependencies:
                continue
            if peer_name not in version_map:
                continue
            dependencies[peer_name] = version_map[peer_name]
            self.log("补充缺失的 peer 依赖 %s: %s (宿主核心自动安装依赖链)"
                     % (peer_name, version_map[peer_name]))
            changed = True
        # 2) 同步 profile 自身的核心依赖版本到宿主
        if self._sync_manifest_core_deps(manifest, version_map, "profile %s" % profile):
            changed = True
        # 3) 同步 file: 本地插件声明的核心依赖版本到宿主
        for package_spec in list(dependencies.values()):
            plugin_dir = self._resolve_file_dependency_dir(package_spec)
            if plugin_dir is None:
                continue
            plugin_package_json = os.path.join(plugin_dir, "package.json")
            if not os.path.isfile(plugin_package_json):
                continue
            try:
                with open(plugin_package_json, "r", encoding="utf-8") as file_handle:
                    plugin_manifest = json.load(file_handle)
            except Exception as error:
                self.log("[自愈] 读取插件配置失败, 跳过: %s (%s)" % (plugin_dir, error))
                continue
            plugin_name = plugin_manifest.get("name") or os.path.basename(plugin_dir)
            if self._sync_manifest_core_deps(plugin_manifest, version_map, "插件 %s" % plugin_name):
                changed = True
                try:
                    with open(plugin_package_json, "w", encoding="utf-8") as file_handle:
                        json.dump(plugin_manifest, file_handle, ensure_ascii=False, indent=2)
                        file_handle.write("\n")
                except Exception as error:
                    self.log("[自愈] 写回插件配置失败: %s (%s)" % (plugin_dir, error))
        if changed:
            self.write_profile_manifest(profile, manifest)
        return changed

    @staticmethod
    def _resolve_file_dependency_dir(package_spec):
        """解析 profile 依赖里 file: 本地依赖指向的目录; 非 file: 依赖返回 None。
        仅用于定位绿色版自带插件源码目录 (更新其 package.json 里的核心依赖版本)。"""
        spec = str(package_spec or "").strip()
        if not spec.startswith("file:"):
            return None
        plugin_dir = spec[len("file:"):].strip()
        if not plugin_dir:
            return None
        # Windows 下 "file:D:/..." 或 "file:/D:/..." 都能被 os.path 归一化
        plugin_dir = os.path.normpath(plugin_dir)
        return plugin_dir if os.path.isdir(plugin_dir) else None

    def _extract_bundle_from_log(self, log_text, profile=DEFAULT_PROFILE):
        """从启动失败日志里定位"与核心不兼容的 bundle 插件"包名。
        判定条件 (都满足才算): 日志含不兼容关键字 (UPGRADE_INCOMPATIBLE_LOG_KEYWORDS);
        且该包当前在 profile 的 bundles 列表里、且是 dependencies 里声明的插件
        (内置 bundle 如 @deepseek-ai/dsh-base 不在 dependencies 中, 永不误删)。

        候选提取分两级, 精确匹配优先 (避免误伤 import 语句里的包名):
          1) 精确模式: typert-loader 错误消息里直接写的触发插件名
             - "<包> invocation" / "typert-loader: <包>"
             - 这是 v0.1.6+ typert-loader 新增的硬校验错误, 插件树加载阶段直接报错
          2) 兜底模式: node_modules/<包>/ 路径匹配
             - 适用于 module not found / SyntaxError 等老错误类型
             - 注意: 代码 import 语句里也会出现 node_modules/xxx 路径, 可能误伤
             - 只在精确模式没命中时才尝试

        返回包名或 None。"""
        if not log_text:
            return None
        if not any(keyword in log_text for keyword in UPGRADE_INCOMPATIBLE_LOG_KEYWORDS):
            return None
        manifest = self.read_profile_manifest(profile)
        if manifest is None:
            return None
        dependencies = set(manifest.get("dependencies") or {})
        bundles = set((manifest.get("dsh") or {}).get("profile", {}).get("bundles") or [])

        def _match_in(candidates):
            for pkg in candidates:
                if pkg in bundles and pkg in dependencies:
                    return pkg
            return None

        # 一级: 精确模式 (typert-loader 错误消息)
        exact_patterns = [
            r"\b([A-Za-z0-9_.-]+)\s+invocation\b",
            r"typert-loader:\s*([A-Za-z0-9_.-]+)\b",
        ]
        for pat in exact_patterns:
            candidates = re.findall(pat, log_text)
            hit = _match_in(candidates)
            if hit:
                return hit

        # 二级: 兜底模式 (node_modules 路径匹配, 避免了 import 误伤但需要 bundles+deps 双门禁)
        path_candidates = re.findall(
            r"node_modules[/\\](?:@deepseek-ai[/\\])?([A-Za-z0-9_.-]+)[/\\]", log_text)
        return _match_in(path_candidates)

    def _diagnose_framework_failure(self, log_text, profile=DEFAULT_PROFILE):
        """从启动失败日志里识别"框架级故障" (vs "单个插件不兼容")。

        框架级故障特征:
          - 日志含 "plugin tree failed to load" + "entries did not activate"
          - 多个 bundle 都在 "waiting for services: XXX" (相同的缺失服务名)
          - 缺失的服务 (如 webServer, workspaceRegistry) 应该由 runtime 里的
            profile 级 core bundle 提供 (不是用户插件能提供的)

        这种故障的修复方式不是"移除不兼容插件", 而是"确保 core bundles 存在"——
        也就是 DSH v0.1.2-alpha.3 自动注入机制失效后, profile 缺了 core 层。

        返回 (is_framework_failure: bool, missing_services: list[str], suggestion: str)。
        is_framework_failure=True 时调用方应先尝试 _ensure_core_bundles() 再重试。"""
        if not log_text:
            return False, [], ""

        # 检查核心特征
        has_plugin_tree_fail = "plugin tree failed to load" in log_text or \
                               "entries did not activate" in log_text
        has_waiting_services = "waiting for services" in log_text or \
                               "waiting for service" in log_text

        if not (has_plugin_tree_fail and has_waiting_services):
            return False, [], ""

        # 提取等待的服务名: 匹配 "waiting for services: a, b" 或 "waiting for service: x"
        # 注意日志里可能是单数 service 或复数 services, 后面跟一个或多个逗号分隔的服务名
        waiting_pattern = re.findall(
            r"waiting for services?:\s*([a-zA-Z0-9_, \t]+?)(?=\)|$)", log_text)
        if not waiting_pattern:
            return False, [], ""

        # 收集所有等待的服务 (去重 + 保持顺序)
        all_services = []
        seen = set()
        # 日志里 "waiting for services: webServer, workspaceRegistry" 可能被逗号分开
        for raw in waiting_pattern:
            for svc in raw.split(","):
                svc_clean = svc.strip()
                if svc_clean and svc_clean not in seen:
                    all_services.append(svc_clean)
                    seen.add(svc_clean)

        if not all_services:
            return False, [], ""

        # 判断: 这些服务里有没有"应该由 runtime core bundle 提供的服务"?
        # 常见 core 服务清单 (不是用户插件能提供的):
        CORE_SERVICE_NAMES = {
            "webServer", "webStartup", "workspaceRegistry",
            "session", "llm", "timer", "gateway",
            "deepseekLlmApiExtensions", "typert",
        }
        missing_core_services = [s for s in all_services if s in CORE_SERVICE_NAMES]

        if missing_core_services:
            suggestion = ("检测到框架级故障: 多个 bundle 等待核心服务 %s, "
                          "应尝试确保 core bundles 存在后重试"
                          % ", ".join(missing_core_services))
            return True, missing_core_services, suggestion

        # 如果全是非核心服务, 可能真的是用户插件问题 (但罕见)
        return True, all_services, ""

    def _remove_incompatible_bundles(self, profile=DEFAULT_PROFILE, extra_names=None):
        """升级 dsh 后自动移除与新版核心不兼容的 bundle 插件 (自愈第一步)。
        来源:
        1) 黑名单 UPGRADE_INCOMPATIBLE_BUNDLES (已知不兼容, 如 dshmarket);
        2) extra_names 参数 (冒烟验证从探针日志动态定位到的不兼容 bundle);
        3) 最近一次启动日志 (server.log 尾部) 里能定位到的不兼容 bundle (覆盖已发生过
           的失败)。
        移除方式: 从 dsh.profile.bundles 移除, 并从 dependencies 移除 (若仍在);
        若该包还出现在 disabled 列表则一并清掉, 避免残留。
        返回被移除的包名列表。"""
        manifest = self.read_profile_manifest(profile)
        if manifest is None:
            return []
        dependencies = manifest.get("dependencies") or {}
        profile_section = (manifest.get("dsh") or {}).get("profile") or {}
        bundles = profile_section.get("bundles") or []
        disabled = profile_section.get("disabled") or []
        removed = []
        # 来源 1: 黑名单
        incompatible_names = set(UPGRADE_INCOMPATIBLE_BUNDLES)
        # 来源 2: 显式传入 (冒烟验证定位到的不兼容 bundle)
        if extra_names:
            incompatible_names.update(extra_names)
        # 来源 3: 历史启动日志尾部 (只取最近一段, 避免旧错误干扰)
        try:
            if os.path.isfile(LOG_FILE):
                with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as file_handle:
                    log_tail = file_handle.readlines()[-300:]
                log_tail_text = "".join(log_tail)
                log_bundle = self._extract_bundle_from_log(log_tail_text, profile)
                if log_bundle:
                    incompatible_names.add(log_bundle)
        except Exception as error:
            self.log("[自愈] 读取启动日志失败, 仅按黑名单移除: %s" % error)
        for package_name in sorted(incompatible_names):
            if package_name in bundles:
                bundles.remove(package_name)
            if package_name in dependencies:
                del dependencies[package_name]
            if package_name in disabled:
                disabled.remove(package_name)
            if (package_name not in bundles and package_name not in dependencies):
                removed.append(package_name)
        if removed:
            profile_section["bundles"] = bundles
            manifest["dependencies"] = dependencies
            profile_section["disabled"] = disabled
            self.write_profile_manifest(profile, manifest)
            for package_name in removed:
                self.log("已移除不兼容 bundle 并清理依赖/停用残留: %s" % package_name)
        return removed

    def _rebuild_dependency_tree(self, profile=DEFAULT_PROFILE):
        """用便携 pnpm 在 profile 目录重建依赖树 (自愈第三步)。
        先做增量 install (--no-frozen-lockfile 让锁文件随 package.json 更新, 使前面的
        依赖修复真正落到 node_modules); 仅当增量失败才升级为 --force 全量重建, 避免每次
        自愈都做一次昂贵的逐包 store 校验与全量重导入。失败抛异常 (调用方捕获提示)。"""
        node_exe = self.find_node_exe()
        if node_exe is None:
            raise RuntimeError("未找到便携 Node, 无法重建 profile 依赖 (请先安装环境)")
        if not self.pnpm_installed():
            self.install_pnpm()
        profile_dir = os.path.join(DSH_HOME_DIR, "profiles", profile)
        # ---- 前置清洗: 如果 package.json 已被污染, 先清掉 runtime 内部依赖 ----
        # 双保险: 即使不经过升级流程, 用户手动点"重建依赖树"也会触发清洗。
        # 清完再 strip BOM / allowBuilds / pnpm install, 避免污染被固化到 node_modules。
        self._clean_profile_manifest(profile)
        # 复用既有经验: 先清 BOM、补 pnpm 原生依赖 allowBuilds, 避免装到一半报错
        self.strip_bom_from_profile_packages(profile)
        self.ensure_pnpm_native_allowbuilds(profile)
        # ---- 2026-11-29 性能修复: 不再无条件 --force 全量重建 ----
        # 旧实现每次都执行 `pnpm install --force`: pnpm 随后会逐包重新校验 store 并
        # 全量重导入 node_modules (实测同一台机器上冷态单次 258 秒、热态 9 秒, 方差
        # 20 倍以上), 而增量 install 具备同样的"补齐缺失/纠正错版"语义 (实测 12 秒)。
        # 另外 auto 镜像时不显式传 --registry, pnpm 会回落到默认 registry.npmjs.org,
        # 本机单次请求约 5.6 秒 (npmmirror 仅 0.14 秒), 冷态下载会被放大到分钟级。
        # 因此改为阶梯执行: 增量修复 -> 清理后重试 -> 仍失败才 --force 全量重建,
        # 保证"自愈后可正常跑"的语义不变, 只是把不必要的工作量省掉。
        mirror, is_auto = self.resolve_mirror()
        incremental_args = ["install", "--no-frozen-lockfile", "--prefer-offline"]
        full_rebuild_args = ["install", "--force", "--no-frozen-lockfile"]
        mirror_lag_markers = ("ETARGET", "E404", "ENOTFOUND", "No matching version")
        rebuild_started = time.time()

        def run_once(args, registry=None):
            """执行一次 pnpm install, 返回 (退出码, 输出文本)"""
            command = [self.find_pnpm_exe()] + list(args)
            # v24(7): 官方源不通时不再让 pnpm 干等 600 秒, 5 秒 HTTP 探测后直接落国内镜像
            command.append("--registry=%s"
                           % self._v24_resolve_registry(registry or NPM_REGISTRY[mirror]))
            try:
                return self._stream_subprocess(
                    command, cwd=profile_dir, env=self.build_env(),
                    timeout=600, log_prefix="pnpm: ")
            except subprocess.TimeoutExpired:
                raise RuntimeError("重建 profile 依赖树超时 (超过 10 分钟), 请检查网络后重试")

        def repair_attempt(args):
            """先跑一次; 失败后清 BOM / 补两类放行再重试一次 (幂等)"""
            exit_code, output = run_once(args)
            if exit_code != 0:
                # 失败后清一遍本次新装包的 BOM、补两类放行 (git 源 prepare + 原生依赖 ignore),
                # 再重试一次 (幂等)。两类拦截分别用各自方法处理, 互不干扰。
                self.strip_bom_from_profile_packages(profile)
                self.auto_allow_git_build(profile, output)
                self.auto_approve_ignored_builds(profile, output)
                exit_code, output = run_once(args)
            return exit_code, output

        self.log("正在重建 profile 依赖树: %s (增量修复, 失败才全量重建) ..." % profile_dir)
        install_mode = "增量修复"
        exit_code, output = repair_attempt(incremental_args)
        if exit_code != 0:
            self.log("[提示] 增量修复未通过, 改为全量重建依赖树 (--force, 会多花几分钟) ...")
            install_mode = "全量重建"
            exit_code, output = repair_attempt(full_rebuild_args)
        # ---- 国内镜像滞后兜底 (2026-09-09, 与 install_dsh 同一策略) ----
        # pnpm 走的源也可能因镜像未同步到目标版本而报"版本不存在/域名解析失败"
        # (ETARGET/E404/ENOTFOUND/No matching version), 自动切官方源再试一次。
        primary_registry = NPM_REGISTRY[mirror]
        if (exit_code != 0
                and primary_registry != NPM_REGISTRY["official"]
                and any(marker in output for marker in mirror_lag_markers)):
            self.log("[提示] 来源 %s 未找到目标版本 (疑似镜像未同步, 改用官方源重试一次)" % primary_registry)
            install_mode = "官方源重试"
            exit_code, output = run_once(full_rebuild_args, registry=NPM_REGISTRY["official"])
        if exit_code != 0:
            raise RuntimeError("重建 profile 依赖树失败, 请检查网络后重试 (详见上方 pnpm 输出)")
        self.log("依赖树重建阶段耗时: %.1f 秒 (模式: %s)"
                 % (time.time() - rebuild_started, install_mode))
        # 与 run_plugin_command 一致: pnpm 非 0 退出时官方 reconcile 会跳过, 这里兜底对齐
        try:
            self.reconcile_bundles(profile)
        except Exception as error:
            self.log("[警告] 重建后同步编排层失败: %s" % error)
        self.log("profile 依赖树重建完成: %s" % profile)

    def _smoke_verify_core_upgrade(self, profile=DEFAULT_PROFILE, max_rounds=3):
        """升级后冒烟启动验证 (自愈第四步): 用独立子进程启动一次服务, 确认插件树能加载。
        启动成功判定: 在冒烟超时内服务端口被监听。
        若启动失败, 按优先级尝试自动修复:
          1) **框架级故障诊断**: 日志含 "all entries waiting for services: webServer"
             等特征时, 自动调 _ensure_core_bundles() 确保 core bundles 存在后重试;
             这是 DSH v0.1.2-alpha.3 自动注入机制失效后的主要故障模式。
          2) **不兼容插件诊断**: 原有逻辑, 从日志提取不兼容 bundle, 移除后重试。
        最多 max_rounds 轮 (框架修复算一轮, 插件移除算一轮)。
        返回 True 表示最终验证通过。"""
        if self.is_server_running():
            self.log("[自愈] 服务正在运行, 跳过冒烟验证 (请重启服务使新版核心生效)")
            return True
        port = int(self.config.get("dsh_port", 3080))
        command = self.build_server_command()
        probe_log = os.path.join(RUNTIME_DIR, "tmp", "boot_smoke.log")
        os.makedirs(os.path.dirname(probe_log), exist_ok=True)
        for round_index in range(1, max_rounds + 1):
            self.log("[自愈] 冒烟启动验证 (第 %d/%d 轮) ..." % (round_index, max_rounds))
            process = None
            # 每轮重试前再清一次: 上一轮失败可能留下孤儿锁, 不清会持续卡死重试
            self.heal_profile_writer_locks("冒烟重试前")
            try:
                with open(probe_log, "w", encoding="utf-8") as log_handle:
                    creation_flags = 0
                    if sys.platform == "win32":
                        creation_flags = subprocess.CREATE_NO_WINDOW
                    process = subprocess.Popen(
                        command, cwd=DSH_DIR, env=self.build_env(),
                        stdout=log_handle, stderr=subprocess.STDOUT,
                        creationflags=creation_flags,
                    )
                boot_deadline = time.time() + 30
                boot_success = False
                while time.time() < boot_deadline:
                    if self.port_open(port):
                        boot_success = True
                        break
                    if process.poll() is not None:
                        break   # 进程提前退出 = 插件树加载失败
                    time.sleep(1)
                if boot_success:
                    self.log("[自愈] 冒烟启动验证通过: 服务端口 %d 已就绪" % port)
                    return True
                # 启动失败: 读探针日志, 按优先级尝试两种诊断
                log_text = ""
                try:
                    with open(probe_log, "r", encoding="utf-8", errors="replace") as file_handle:
                        log_text = file_handle.read()
                except OSError:
                    pass

                # 诊断路径 1: 框架级故障 (优先 —— 这是 DSH 版本升级的高频故障模式)
                is_framework_failure, missing_services, suggestion = \
                    self._diagnose_framework_failure(log_text, profile)
                if is_framework_failure:
                    self.log("[自愈] %s" % suggestion)
                    # 框架级故障的修复: 确保 core bundles 存在 + reconcile
                    core_changed = False
                    try:
                        core_changed, _ = self._ensure_core_bundles(profile)
                    except Exception as error:
                        self.log("[自愈] _ensure_core_bundles 异常 (不阻断): %s" % error)
                    try:
                        bundle_changed = self.reconcile_bundles(profile)[0]
                        if bundle_changed and not core_changed:
                            core_changed = True
                    except Exception as error:
                        self.log("[自愈] reconcile_bundles 异常 (不阻断): %s" % error)
                    if core_changed:
                        self.log("[自愈] 已尝试修复 core bundles, 重试启动 (轮 %d/%d) ..."
                                 % (round_index, max_rounds))
                        self._rebuild_dependency_tree(profile)
                        continue   # 进入下一轮重试
                    else:
                        self.log("[自愈] core bundles 未修复任何东西, 框架级诊断无效, 放弃本轮")
                        # 框架诊断无效, 也不能再试插件移除了, 直接走失败
                        self.log("[自愈] 冒烟启动失败且无法自动修复, 日志: %s" % probe_log)
                        return False

                # 诊断路径 2: 不兼容插件 (原有逻辑)
                incompatible_bundle = self._extract_bundle_from_log(log_text, profile)
                if incompatible_bundle:
                    self.log("[自愈] 冒烟启动失败, 定位到不兼容 bundle: %s" % incompatible_bundle)
                    self._remove_incompatible_bundles(profile, extra_names=[incompatible_bundle])
                    self._rebuild_dependency_tree(profile)
                    continue  # 进入下一轮重试

                # 两种诊断都无效
                self.log("[自愈] 冒烟启动失败且无法自动定位原因, 日志: %s" % probe_log)
                return False
            except Exception as error:
                self.log("[自愈] 冒烟启动验证出错: %s" % error)
                return False
            finally:
                if process is not None and process.poll() is None:
                    try:
                        process.kill()
                        process.wait(timeout=5)
                    except Exception:
                        pass
        self.log("[自愈] 冒烟启动验证重试 %d 轮仍失败, 请查看 %s 日志" % (max_rounds, probe_log))
        return False

    def verify_environment_integrity(self, profile=DEFAULT_PROFILE):
        """安装环境时同步执行依赖完整性检查与自动修复 (幂等)。

        这是「安装环境」按钮点击时触发的通用检查流程, 与升级自愈流程不同:
        - 升级自愈 (_heal_after_core_upgrade) 只在 dsh 版本变更后跑一次, 且会强制重建 + 冒烟验证
        - 本函数每次安装环境都跑, 但只在发现问题时才执行修复, 已好的项直接跳过

        检查清单 (按优先级):
        1) package.json 污染检查: runtime 内部包被误写入 → 调用 _clean_profile_manifest()
        2) package.json 与 node_modules 一致性: 锁文件/元数据缺失或声明的依赖在
           node_modules 里找不到 → 需要 pnpm install 重建
        3) peer 依赖补齐: 宿主核心需要的 peer, profile 没声明 → 写入 package.json 后重建
        4) 核心版本同步: profile 声明的 @deepseek-ai/* 版本落后于宿主 → 同步版本

        所有 package.json 改动合并后一次性 pnpm install, 避免多次联网下载。
        返回三元组 (problems_found, problems_fixed, problems_unfixed), 供调用方记录日志。
        如果 profile 目录根本不存在, 返回 (0, 0, 0) —— 首次安装, 不算问题。"""
        profile_dir = os.path.join(DSH_HOME_DIR, "profiles", profile)
        manifest_path = os.path.join(profile_dir, "package.json")
        node_modules_dir = os.path.join(profile_dir, "node_modules")
        modules_yaml = os.path.join(node_modules_dir, ".modules.yaml")
        lockfile_path = os.path.join(profile_dir, "pnpm-lock.yaml")

        problems_found = 0
        problems_fixed = 0
        problems_unfixed = 0
        need_rebuild = False

        # profile 目录或 package.json 不存在 → 首次安装, 跳过检查
        if not os.path.isfile(manifest_path):
            self.log("[环境检查] profile %s 尚未初始化 (首次安装), 跳过完整性检查" % profile)
            return (0, 0, 0)

        self.log("--- 环境完整性检查开始 (profile: %s) ---" % profile)

        # ---- 检查 1: package.json 污染 ----
        manifest = self.read_profile_manifest(profile)
        version_map = self._host_core_versions()
        if manifest is not None:
            dependencies = manifest.get("dependencies") or {}
            # 简单估算: 如果依赖数 > 50, 大概率被污染 (正常应该 < 20)
            if len(dependencies) > 50:
                problems_found += 1
                self.log("[环境检查] package.json 依赖数异常 (%d 个), 疑似被污染"
                         % len(dependencies))
            # 真正跑一次清洗 (即使依赖数不多, 也可能有零星污染)
            cleaned = self._clean_profile_manifest(profile)
            if cleaned:
                problems_found += 1
                need_rebuild = True

            # ---- 检查 1.5: core bundles 存在性 ----
            # DSH v0.1.2-alpha.3 起框架不再自动注入 core bundles, profile 必须在
            # dsh.profile.bundles 里显式声明 @deepseek-ai/dsh-base / dsh-web-app 等,
            # 否则所有依赖它们提供的服务 (webServer, workspaceRegistry 等) 的本地
            # 插件都无法激活, 启动时会报 "plugin tree failed to load: 8 entries
            # did not activate, waiting for services: webServer".
            try:
                core_changed, _ = self._ensure_core_bundles(profile)
                if core_changed:
                    problems_found += 1
                    # core bundles 主要是改 package.json, 不一定需要重建
                    # (它们在 runtime 里, 不是 profile 的普通依赖)
                    # 但如果之前 dependencies 里没这些包, 版本写入后可能需要 install
            except Exception as error:
                self.log("[环境检查] 补 core bundles 失败: %s" % error)

        # ---- 检查 2: node_modules 元数据一致性 ----
        # pnpm 安装后 node_modules/.modules.yaml 一定会存在, 它是 pnpm 的内部状态文件
        # 如果这个文件缺失 → 说明上次 install 被中断 / node_modules 被手动删过
        has_node_modules = os.path.isdir(node_modules_dir)
        has_modules_yaml = os.path.isfile(modules_yaml)
        has_lockfile = os.path.isfile(lockfile_path)
        if has_lockfile and not has_node_modules:
            problems_found += 1
            self.log("[环境检查] pnpm-lock.yaml 存在但 node_modules 缺失 → 上次安装被中断")
            need_rebuild = True
        elif has_lockfile and has_node_modules and not has_modules_yaml:
            problems_found += 1
            self.log("[环境检查] node_modules 存在但 .modules.yaml 缺失 → 依赖树不完整")
            need_rebuild = True

        # ---- 检查 3: package.json 声明的依赖能否在 node_modules 中解析 ----
        # 只有 node_modules 基本存在时才查, 否则直接跳到重建
        if has_node_modules and has_modules_yaml:
            manifest = self.read_profile_manifest(profile)
            if manifest is not None:
                dependencies = manifest.get("dependencies") or {}
                missing_packages = []
                for package_name in dependencies:
                    if package_name.startswith("@"):
                        # 作用域包: node_modules/@scope/name
                        parts = package_name.split("/", 1)
                        pkg_dir = os.path.join(node_modules_dir, parts[0], parts[1])
                    else:
                        pkg_dir = os.path.join(node_modules_dir, package_name)
                    if not os.path.isdir(pkg_dir):
                        missing_packages.append(package_name)
                if missing_packages:
                    problems_found += 1
                    self.log("[环境检查] 声明的依赖在 node_modules 中找不到: %s"
                             % ", ".join(missing_packages[:8])
                             + (" ..." if len(missing_packages) > 8 else ""))
                    need_rebuild = True

        # ---- 检查 4: peer 依赖补齐 + 核心版本同步 ----
        # 复用 _heal_profile_dependencies 里的逻辑, 但只做 package.json 改动, 不重建
        if self.dsh_installed():
            manifest = self.read_profile_manifest(profile)
            if manifest is not None:
                changed = False
                dependencies = manifest.setdefault("dependencies", {})
                # 4a: peer 依赖补齐
                for peer_name in self._host_peer_dependencies():
                    if peer_name in dependencies:
                        continue
                    if peer_name not in version_map:
                        continue
                    dependencies[peer_name] = version_map[peer_name]
                    self.log("[环境检查] 补充缺失的 peer 依赖 %s: %s"
                             % (peer_name, version_map[peer_name]))
                    changed = True
                # 4b: 核心版本同步
                if self._sync_manifest_core_deps(manifest, version_map, "profile %s" % profile):
                    changed = True
                # 4c: file: 本地插件的核心版本同步
                for package_spec in list(dependencies.values()):
                    plugin_dir = self._resolve_file_dependency_dir(package_spec)
                    if plugin_dir is None:
                        continue
                    plugin_manifest_path = os.path.join(plugin_dir, "package.json")
                    if not os.path.isfile(plugin_manifest_path):
                        continue
                    try:
                        with open(plugin_manifest_path, "r", encoding="utf-8") as fh:
                            plugin_manifest = json.load(fh)
                    except Exception as error:
                        self.log("[环境检查] 读取插件配置失败, 跳过: %s (%s)"
                                 % (plugin_dir, error))
                        continue
                    plugin_name = plugin_manifest.get("name") or os.path.basename(plugin_dir)
                    if self._sync_manifest_core_deps(
                            plugin_manifest, version_map, "插件 %s" % plugin_name):
                        changed = True
                        try:
                            with open(plugin_manifest_path, "w", encoding="utf-8") as fh:
                                json.dump(plugin_manifest, fh, ensure_ascii=False, indent=2)
                                fh.write("\n")
                        except Exception as error:
                            self.log("[环境检查] 写回插件配置失败: %s (%s)"
                                     % (plugin_dir, error))
                if changed:
                    problems_found += 1
                    self.write_profile_manifest(profile, manifest)
                    need_rebuild = True

        # ---- 一次性重建依赖树 ----
        if need_rebuild:
            self.log("[环境检查] 发现 %d 个问题, 开始重建 profile 依赖树 ..." % problems_found)
            try:
                self._rebuild_dependency_tree(profile)
                problems_fixed += problems_found
                self.log("[环境检查] 依赖修复完成, 共修复 %d 个问题" % problems_found)
            except Exception as error:
                problems_unfixed += problems_found
                self.log("[环境检查] 依赖重建失败, 未修复 %d 个问题: %s"
                         % (problems_found, error))
        else:
            self.log("[环境检查] profile 依赖完整性良好, 无需修复 ✅")

        self.log("--- 环境完整性检查结束 (发现=%d 修复=%d 未修复=%d) ---"
                 % (problems_found, problems_fixed, problems_unfixed))
        return (problems_found, problems_fixed, problems_unfixed)

    def cleanup_update_files(self):
        """清空「清理更新缓存」按钮覆盖的全部本地缓存 (见 CLEANABLE_CACHE_DIRS):
        更新暂存 runtime/update、npm 下载缓存、pnpm 内容寻址存储 (含旧版
        runtime/pnpm-home/store 落点)、pip 下载缓存。
        这些都是可安全重建的下载缓存/升级暂存, 删除不影响已装版本、插件、会话与登录状态;
        需要时 npm/pnpm/pip 会自动重新下载。被占用的文件跳过 (不报错)。
        返回删除的文件/目录项数"""
        removed_count = 0
        for cache_dir, cache_label in CLEANABLE_CACHE_DIRS:
            if not os.path.isdir(cache_dir):
                self.log("%s 目录不存在, 无需清理: %s" % (cache_label, cache_dir))
                continue
            removed_in_dir = self._clear_directory_contents(cache_dir)
            removed_count += removed_in_dir
            self.log("已清理 %s: %s (删除 %d 项)"
                     % (cache_label, cache_dir, removed_in_dir))
        return removed_count

    def cleanup_backup_files(self):
        """清空统一备份目录 (runtime/backup) 与旧版散落在 runtime 根的 dsh-backup-* 目录
        (v1.0.x 时代的旧布局, 一并归入"备份"概念清理, 避免残留)。返回删除的文件/目录项数"""
        removed_count = 0
        if os.path.isdir(BACKUP_DIR):
            removed_count += self._clear_directory_contents(BACKUP_DIR)
        # 兼容旧布局: 清理 runtime 根下散落的 dsh-backup-* 目录 (新版本已统一进 BACKUP_DIR)
        if os.path.isdir(RUNTIME_DIR):
            for name in os.listdir(RUNTIME_DIR):
                if name.startswith("dsh-backup-"):
                    legacy_path = os.path.join(RUNTIME_DIR, name)
                    if os.path.isdir(legacy_path):
                        shutil.rmtree(legacy_path, ignore_errors=True)
                        removed_count += 1
        self.log("已清理版本备份目录: %s (删除 %d 项)" % (BACKUP_DIR, removed_count))
        return removed_count

    def _clear_directory_contents(self, target_dir):
        """清空目录内容 (保留目录本身), 返回删除的文件/目录项数。
        被占用的文件 (如更新程序运行中) 忽略不报错, 不阻断其余清理"""
        removed_count = 0
        for name in os.listdir(target_dir):
            entry_path = os.path.join(target_dir, name)
            try:
                if os.path.isdir(entry_path) and not os.path.islink(entry_path):
                    shutil.rmtree(entry_path, ignore_errors=True)
                else:
                    os.remove(entry_path)
                removed_count += 1
            except OSError:
                pass   # 文件被占用等, 跳过不阻断
        return removed_count

    def dsh_version(self):
        """读取已安装 dsh 的版本号"""
        try:
            package_path = os.path.join(DSH_DIR, "node_modules",
                                        "@deepseek-ai", "dsh", "package.json")
            with open(package_path, "r", encoding="utf-8") as file_handle:
                info = json.load(file_handle)
            return info.get("version", "未知")
        except Exception:
            return "未知"

    # ---------- 绿色版外围更新通道 (自更新, 与官方核心更新完全独立) ----------
    # 官方核心更新(update_dsh)动 runtime/dsh/ 目录; 本通道只更新项目根目录的外围文件
    # (launcher.py / DSH_Launcher.exe / 插件源码 / 文档等), 绝不触碰 runtime/(用户数据
    # 与已装环境) 与用户自定义的 config.json。两通道互不干扰、互不依赖。
    def _is_frozen(self):
        """判断当前是否以 exe 方式运行 (PyInstaller onefile)"""
        return getattr(sys, "frozen", False)

    # pre-release 标签优先级: alpha < beta < pre < rc < 无标记(正式版)
    # 值越大越新, 正式版统一用 3 (比所有 pre-release 都新)
    _VERSION_PRECEDENCE = {
        "alpha": 0, "a": 0,
        "beta": 1, "b": 1,
        "pre": 2, "preview": 2,
        "rc": 2, "c": 2,
    }

    def _green_version_tuple(self, version_text):
        """把 'v1.2.3-alpha.5' 之类的 semver 拆成可比较的元组.

        正确处理 pre-release 标签优先级: alpha < beta < rc < 无标记(正式版).
        返回格式: (major, minor, patch, pre_rank, pre_number)
        其中 pre_rank=3 表示正式版 (无 pre-release), 比所有 pre-release 都新.
        """
        text = (version_text or "").lstrip("v").strip()

        # 分离 main (major.minor.patch) 和 pre-release (-alpha.5 / -rc.1)
        if "-" in text:
            main_text, pre_text = text.split("-", 1)
        else:
            main_text, pre_text = text, None

        # main 部分: major.minor.patch, 补零到 3 段
        main_parts = [int(x) for x in main_text.split(".") if x.isdigit()]
        while len(main_parts) < 3:
            main_parts.append(0)
        major, minor, patch = main_parts[0], main_parts[1], main_parts[2]

        if pre_text:
            # pre-release 部分: alpha.5 / rc.1 / beta 等
            match = re.match(r"([a-zA-Z]+)\.?(\d*)", pre_text)
            if match:
                pre_type = match.group(1).lower()
                pre_num = int(match.group(2)) if match.group(2) else 0
                pre_rank = self._VERSION_PRECEDENCE.get(pre_type, 0)
            else:
                pre_rank = 0
                pre_num = 0
            return (major, minor, patch, pre_rank, pre_num)
        else:
            # 正式版: pre_rank=3 表示比所有 pre-release 都新
            return (major, minor, patch, 3, 0)

    def _green_version_greater(self, left, right):
        """判断 left 版本是否大于 right 版本 (正确处理 semver pre-release 优先级)"""
        return self._green_version_tuple(left) > self._green_version_tuple(right)

    def green_local_version(self):
        """当前绿色版本地版本号: 以 GREEN_VERSION 常量为准 (唯一来源)。

        仅当用户在 config.json 里显式写了 "green_version" 字段时才覆盖
        (直接读原始配置文件判断, 不读合并后的默认值, 避免默认值干扰版本比较)"""
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as file_handle:
                saved_config = json.load(file_handle)
            configured = saved_config.get("green_version") or ""
        except Exception:
            configured = ""
        if configured and str(configured).strip():
            return str(configured).strip()
        return GREEN_VERSION

    def green_latest_release(self):
        """查询本绿色版最新版本信息 (只读, 不改动本地)。

        通道优先级跟随下载源设置 (config.mirror) 分流 (用户需求 2026-08-20):
        - 官方源 (official)      : GitHub API -> 国内镜像 -> Gitee 兜底
        - 国内源 / 自动 (cn/auto) : Gitee 优先 (发布版 zip 直连) -> GitHub API ->
                                   国内镜像 兜底 (国内玩家默认走 Gitee 更快更稳)
        (Gitee 没有 Release 时从 master 分支 launcher.py 提取 GREEN_VERSION 当版本号,
        下载源是整仓 zip)。全部失败返回 None。
        返回 dict: tag_name / name / body / published_at / assets / source
        (source = "github" 或 "gitee"/"gitee_release", 供界面区分更新来源与手动提示地址)"""
        mirror, _is_auto = self.resolve_mirror()
        prefer_gitee = (mirror == "cn")   # auto 默认先试国内, 与 cn 同样优先 Gitee
        if prefer_gitee:
            # ---- 国内源/自动: 先试 Gitee (发布版 zip 直连, 国内快) ----
            gitee_info = self.green_gitee_latest()
            if gitee_info is not None:
                return gitee_info
            self.log("Gitee 优先通道不可用, 回退 GitHub 官方通道 ...")
        # ---- GitHub 官方通道 (含国内镜像) ----
        url_list = [GREEN_RELEASE_API, GREEN_RELEASE_MIRROR]
        ssl_context = ssl.create_default_context()
        for url in url_list:
            try:
                self.log("正在查询绿色版最新 Release: %s" % url)
                request = urllib.request.Request(
                    url, headers={"User-Agent": "DSH-Launcher/%s" % GREEN_VERSION})
                with urllib.request.urlopen(request, context=ssl_context, timeout=30) as response:
                    release_info = json.loads(response.read().decode("utf-8"))
                if release_info.get("tag_name"):
                    self.log("最新 Release: %s (发布时间: %s)" % (
                        release_info.get("tag_name"), release_info.get("published_at") or "未知"))
                    release_info["source"] = "github"
                    return release_info
                self.log("该地址返回的 Release 为空: %s" % url)
            except Exception as error:
                self.log("查询 Release 失败 [%s]: %s" % (url, error))
        if prefer_gitee:
            # 国内源/自动: Gitee 已先试过失败, 这里 GitHub 也失败 -> 整体不可达
            self.log("Gitee 与 GitHub Release 通道全部不可达, 无法获取最新版本")
            return None
        # 官方源: GitHub 与国内镜像都不可达 -> 自动切换 Gitee 整仓快照兜底
        self.log("GitHub Release 通道全部不可达, 自动切换 Gitee 镜像源 ...")
        return self.green_gitee_latest()

    def green_all_releases(self):
            """拉取本绿色版 **所有** GitHub Releases + Gitee Releases 列表
            (优先 GitHub, Gitee 作为兜底补充, 不重复收录)。
            返回 list[dict] (按版本从新到旧排序), 每项结构兼容 green_latest_release():
              {tag_name, name, body, published_at, assets, source, prerelease, version}
            整体失败 (GitHub + Gitee 都不可达) 返回 None。
            设计原则 (对齐官方 dsh ask_update):
              - 不过滤新旧, 用户可以降级;
              - installable (green_find_zip_asset 是否找到 zip) 在 UI 层判定,
                这里只负责把所有 tag 拉回来。"""
            ssl_context = ssl.create_default_context()
            mirror, _is_auto = self.resolve_mirror()
            prefer_gitee = (mirror == "cn")
            # ---- GitHub Releases 优先 ----
            github_list = []
            try:
                url = ("https://api.github.com/repos/%s/releases"
                       "?per_page=100" % GITHUB_REPO)
                self.log("正在查询绿色版全部 Release: %s" % url)
                request = urllib.request.Request(
                    url, headers={"User-Agent": "DSH-Launcher/%s" % GREEN_VERSION})
                with urllib.request.urlopen(request, context=ssl_context, timeout=30) as resp:
                    github_list = json.loads(resp.read().decode("utf-8"))
                self.log("GitHub Releases 拉到 %d 条" % len(github_list))
            except Exception as error:
                self.log("GitHub 全量 Release 查询失败: %s" % error)
            # ---- Gitee 兜底 (GitHub 部分拿到或全拿不到都补一下) ----
            gitee_list = []
            try:
                self.log("正在查询 Gitee 全部 Release: %s" % GITEE_RELEASES_API)
                request = urllib.request.Request(
                    GITEE_RELEASES_API + "?per_page=100",
                    headers={"User-Agent": "DSH-Launcher/%s" % GREEN_VERSION})
                with urllib.request.urlopen(request, context=ssl_context, timeout=30) as resp:
                    raw = json.loads(resp.read().decode("utf-8"))
                if isinstance(raw, list):
                    gitee_list = raw
                    self.log("Gitee Releases 拉到 %d 条" % len(gitee_list))
            except Exception as error:
                self.log("Gitee 全量 Release 查询失败: %s" % error)
            if not github_list and not gitee_list:
                self.log("GitHub 与 Gitee Releases 全量查询均失败")
                return None

            def _github_to_item(rel):
                version = self.green_release_version(rel)
                if not version:
                    return None
                body = (rel.get("body") or "").strip()
                if len(body) > 4000:
                    body = body[:4000] + "\n...(发布说明过长已省略)"
                # GitHub release 自带 assets, 不用再补; published_at 已是 ISO
                return {
                    "tag_name": rel.get("tag_name") or ("v" + version),
                    "name": rel.get("name") or ("v" + version),
                    "body": body,
                    "published_at": (rel.get("published_at") or "").replace("T", " ")[:16],
                    "assets": rel.get("assets") or [],
                    "prerelease": bool(rel.get("prerelease")),
                    "source": "github",
                    "version": version,
                }

            def _gitee_to_item(rel):
                version = self.green_release_version(rel)
                if not version:
                    return None
                # 只认手动上传 zip (browser_download_url 含 /releases/download/),
                # 自动生成的 archive zip 走 JS 挑战页拿不到真实二进制 —— 与 _gitee_release_latest 对齐
                raw_assets = rel.get("assets") or rel.get("attachments") or []
                real_zip_assets = []
                for att in raw_assets:
                    a_name = att.get("name") or ""
                    dl_url = att.get("browser_download_url") or att.get("url") or ""
                    if (a_name.lower().endswith(".zip")
                            and dl_url and "/releases/download/" in dl_url):
                        real_zip_assets.append({
                            "name": a_name,
                            "browser_download_url": dl_url,
                            "size": att.get("size") or 0,
                        })
                if not real_zip_assets:
                    return None
                body = (rel.get("body") or "").strip()
                if len(body) > 4000:
                    body = body[:4000] + "\\n...(发布说明过长已省略)"
                return {
                    "tag_name": rel.get("tag_name") or ("v" + version),
                    "name": rel.get("name") or ("v" + version),
                    "body": body,
                    "published_at": (rel.get("created_at") or rel.get("published_at") or "").replace("T", " ")[:16],
                    "assets": real_zip_assets,
                    "prerelease": bool(rel.get("prerelease")),
                    "source": "gitee_release",
                    "version": version,
                }

            # ---- 合并: 按 version 分桶, 同版本多源合并 ----
            bucket = {}
            def _add(rel_list, to_item_fn):
                for rel in rel_list:
                    item = to_item_fn(rel)
                    if item is None:
                        continue
                    ver = item["version"]
                    src = item["source"]
                    if src in bucket.setdefault(ver, {}):
                        continue
                    bucket[ver][src] = item

            _add(github_list, _github_to_item)
            _add(gitee_list, _gitee_to_item)
            self.log("GitHub + Gitee Release 按版本分桶后 %d 个版本" % len(bucket))

            merged = []
            for ver, sources in bucket.items():
                primary = (sources.get("github")
                           or sources.get("gitee_release")
                           or sources.get("gitee"))
                if primary is None:
                    continue
                merged.append({
                    "version": ver,
                    "prerelease": primary.get("prerelease", False),
                    "published_at": primary.get("published_at") or "",
                    "sources": sources,
                    "tag_name": primary.get("tag_name"),
                    "name": primary.get("name"),
                    "body": primary.get("body"),
                    "assets": primary.get("assets"),
                    "source": primary.get("source"),
                })

            def _sort_key(item):
                t = self._green_version_tuple(item["version"])
                if t is None:
                    t = (0, 0, 0, 0)
                return (-t[0], -t[1], -t[2], 0 if t[3] is None else 1)
            merged.sort(key=_sort_key)
            self.log("绿色版全量 Release 合并后 %d 条, 最新: %s"
                     % (len(merged), merged[0]["version"] if merged else "无"))
            return merged
    def green_gitee_latest(self):
        """Gitee 兜底通道, 两级策略:
        1. Gitee Release 优先: GET GITEE_RELEASES_API (公开读无需令牌), 取最新带 .zip
           附件的发布版, 附件下载走 releases/download/<tag>/<file> 直连 (2026-08-18 已实测
           返回真实 zip, 不走 archive 挑战页)。返回 source="gitee_release"。
        2. 无 Release/无附件回退整仓快照: 读 master 分支 launcher.py 的 GREEN_VERSION
           当版本号, 下载源 = git 协议克隆整仓 (green_gitee_clone_tree)。
        返回与 green_latest_release 相同的 dict 结构; 全部失败返回 None"""
        # ---- 1. 优先查 Gitee Release (有 zip 附件则直接下载) ----
        release_info = self._gitee_release_latest()
        if release_info is not None:
            return release_info
        # ---- 2. 回退: 整仓快照 (git 协议克隆) ----
        try:
            self.log("Gitee 无可用 Release, 回退整仓快照: 读取 %s" % GITEE_RAW_LAUNCHER_URL)
            ssl_context = ssl.create_default_context()
            request = urllib.request.Request(
                GITEE_RAW_LAUNCHER_URL,
                headers={"User-Agent": "DSH-Launcher/%s" % GREEN_VERSION})
            with urllib.request.urlopen(request, context=ssl_context, timeout=30) as response:
                source_text = response.read().decode("utf-8", errors="replace")
            version_match = re.search(r'GREEN_VERSION\s*=\s*"([\d.]+)"', source_text)
            if not version_match:
                self.log("Gitee 源码里未找到 GREEN_VERSION, 无法判断版本")
                return None
            version = version_match.group(1)
            self.log("Gitee 镜像源最新版本: v%s (整仓快照)" % version)
            return {
                "tag_name": "v%s" % version,
                "name": "Gitee 整仓快照 v%s" % version,
                "body": "来自 Gitee 整仓快照 (GitHub 连不通且 Gitee 无 Release 时的兜底镜像源)。",
                "published_at": "",
                "assets": [{
                    "name": "DeepSeekHarnessGreen-%s.zip" % GITEE_BRANCH,
                    "browser_download_url": GITEE_ARCHIVE_URL,
                    "size": 0,   # 整仓 zip 无法预知大小, 传 0 跳过大小校验
                }],
                "source": "gitee",
            }
        except Exception as error:
            self.log("查询 Gitee 镜像源失败: %s" % error)
            return None

    def _gitee_release_latest(self):
        """查询 Gitee 发布版列表, 返回"最新且带 .zip 附件"的 release 信息。
        Gitee release 附件 (browser_download_url = releases/download/<tag>/<file>)
        已实测可直连下载 (不走 archive 挑战页), 上传需仓库主人在 Gitee 网页/API 操作。
        返回 dict (source="gitee_release", assets 含真实 zip 直连地址); 无可用返回 None"""
        try:
            self.log("正在查询 Gitee 发布版: %s" % GITEE_RELEASES_API)
            ssl_context = ssl.create_default_context()
            request = urllib.request.Request(
                # 带 per_page=100: Gitee /releases 默认每页 20 且按创建时间升序(旧->新),
                # 若发布数量超过默认页, 最新的会被截断, 必须拉全再自行降序。
                GITEE_RELEASES_API + "?per_page=100",
                headers={"User-Agent": "DSH-Launcher/%s" % GREEN_VERSION})
            with urllib.request.urlopen(request, context=ssl_context, timeout=30) as response:
                release_list = json.loads(response.read().decode("utf-8"))
            if not isinstance(release_list, list) or not release_list:
                self.log("Gitee 暂无发布版 (返回空列表)")
                return None
            # Gitee /releases 按创建时间升序(旧->新)返回, 直接顺序遍历会命中最早的
            # "带 zip 的发布"(如 v1.0.9), 导致明明有新版本却报"已是最新"。
            # 这里按 created_at 降序(新->旧)取第一个带可用 zip 的发布, 才符合"最新"语义。
            release_list = sorted(
                release_list,
                key=lambda rel: (rel.get("created_at") or ""),
                reverse=True)
            for item in release_list:
                tag_name = item.get("tag_name") or ""
                assets = item.get("assets") or []
                zip_asset = None
                for asset in assets:
                    asset_name = asset.get("name") or ""
                    download_url = asset.get("browser_download_url") or ""
                    # 只认"手动上传的附件" (releases/download/... 直连可下, 2026-08-18 实测);
                    # Gitee 自动生成的 tag 源码包 (archive/refs/tags/...zip) 会走挑战页,
                    # 拿不到真实 zip, 必须跳过
                    if (asset_name.lower().endswith(".zip")
                            and download_url
                            and "/releases/download/" in download_url):
                        zip_asset = asset
                        break
                if not zip_asset:
                    self.log("跳过 Gitee 发布版 %s (无手动上传的 zip 附件)" % (tag_name or "未知"))
                    continue
                self.log("Gitee 发布版最新版本: %s (附件 %s, 直连下载)"
                         % (tag_name, zip_asset.get("name")))
                return {
                    "tag_name": tag_name,
                    "name": item.get("name") or tag_name,
                    "body": item.get("body") or "来自 Gitee 发布版 (国内源优先时的首选镜像, 与 GitHub 发货内容一致)。",
                    "published_at": item.get("created_at") or "",
                    "assets": [{
                        "name": zip_asset.get("name"),
                        "browser_download_url": zip_asset.get("browser_download_url"),
                        "size": 0,   # Gitee 附件不返回大小, 传 0 跳过大小校验
                    }],
                    "source": "gitee_release",
                }
            self.log("Gitee 发布版列表无可用 zip 附件")
            return None
        except Exception as error:
            self.log("查询 Gitee 发布版失败: %s" % error)
            return None

    # ------------------------------------------------------------------
    # Gitee 整仓快照下载: git 智能 HTTP 协议克隆 (绕过 archive JS 挑战页)
    # ------------------------------------------------------------------
    def green_gitee_clone_tree(self, dest_dir):
        """通过 git 智能 HTTP 协议克隆 Gitee 仓库分支到 dest_dir。
        背景 (2026-08-18): Gitee 的 archive zip 地址 (repository/archive/master.zip)
        会返回带 JS 轮询的挑战页 (window._info / window._paths), 纯 urllib 拿不到
        真实 zip (checkURL 验证信息会过期)。改用 git 协议端点:
            1. GET  /<repo>.git/info/refs?service=git-upload-pack   取分支 head sha
            2. POST /<repo>.git/git-upload-pack                     取 pack 数据
            3. 解析 pack 对象 (含 REF_DELTA / OFS_DELTA 还原), 按 tree 落盘
        等价于下载整仓快照, 且只依赖标准库 (hashlib/struct/zlib/urllib)。
        返回落盘的文件数; 失败抛异常, 由调用方统一提示手动下载地址。
        本方法为只读远端操作, 不改动程序目录 (dest_dir 由调用方传入)"""
        # ---- 1. 取分支 head sha ----
        info_refs_url = ("https://gitee.com/%s.git/info/refs?service=git-upload-pack"
                         % GITEE_REPO)
        self.log("正在通过 git 协议获取 Gitee 仓库分支信息: %s" % info_refs_url)
        refs_data = self._gitee_http_get(info_refs_url)
        head_sha = self._gitee_refs_head_sha(refs_data, GITEE_BRANCH)
        if not head_sha:
            raise RuntimeError("Gitee 仓库未找到分支 %s" % GITEE_BRANCH)
        self.log("Gitee 分支 %s 最新提交: %s" % (GITEE_BRANCH, head_sha))
        # ---- 2. 拉取 pack ----
        upload_pack_url = "https://gitee.com/%s.git/git-upload-pack" % GITEE_REPO
        self.log("正在从 Gitee 拉取仓库数据 (pack) ...")
        pack_data = self._gitee_fetch_pack(upload_pack_url, head_sha)
        self.log("已获取 pack 数据 %.1f MB, 正在解析对象 ..." % (len(pack_data) / 1024.0 / 1024.0))
        # ---- 3. 解析对象 + checkout 落盘 ----
        file_count = self._gitee_checkout(head_sha, pack_data, dest_dir)
        self.log("Gitee 整仓克隆完成: 落盘 %d 个文件到 %s" % (file_count, dest_dir))
        return file_count

    def _gitee_http_get(self, url):
        """GET 请求 (git 协议端点), 返回响应字节; 失败抛异常"""
        ssl_context = ssl.create_default_context()
        request = urllib.request.Request(
            url, headers={"User-Agent": "DSH-Launcher/%s (git-upload-pack)"
                           % GREEN_VERSION})
        with urllib.request.urlopen(request, context=ssl_context, timeout=60) as response:
            return response.read()

    def _gitee_http_post_pack(self, url, payload):
        """POST git-upload-pack 请求, 返回响应字节; 失败抛异常"""
        ssl_context = ssl.create_default_context()
        request = urllib.request.Request(
            url, data=payload,
            headers={"User-Agent": "DSH-Launcher/%s (git-upload-pack)" % GREEN_VERSION,
                     "Content-Type": "application/x-git-upload-pack-request"})
        with urllib.request.urlopen(request, context=ssl_context, timeout=120) as response:
            return response.read()

    def _gitee_refs_head_sha(self, refs_data, branch_name):
        """解析 /info/refs 的 pkt-line 响应, 返回指定分支的 head sha (十六进制串);
        找不到返回空串"""
        lines, _ = self._gitee_pkt_lines(refs_data)
        for line in lines:
            text = line.decode("utf-8", "replace")
            if ("refs/heads/%s" % branch_name) in text:
                return text.split(" ", 1)[0].strip()
        return ""

    def _gitee_pkt_lines(self, data):
        """解析 pkt-line 流: 每行 = [4字节hex长度][内容(含结尾换行)]; 长度含 4 字节长度头。
        返回 (行内容列表, 解析结束位置)"""
        lines = []
        position = 0
        while position + 4 <= len(data):
            length = int(data[position:position + 4], 16)
            if length == 0:      # flush 空行
                position += 4
                continue
            position += 4
            lines.append(data[position:position + length - 4])
            position += length - 4
        return lines, position

    def _gitee_fetch_pack(self, upload_pack_url, head_sha):
        """构造 git upload-pack 请求体 (want + done), 拉取 pack 数据
        (响应里 NAK 之后的 PACK 段)"""
        want_line = ("want %s\n" % head_sha).encode("utf-8")
        # pkt-line: [4字节hex长度][内容]; 长度 = 4 + 内容字节数
        payload = b"%04x%s00000009done\n" % (len(want_line) + 4, want_line)
        response = self._gitee_http_post_pack(upload_pack_url, payload)
        pack_start = response.find(b"PACK")
        if pack_start < 0:
            raise RuntimeError("git 响应里没有 PACK 数据: %s" % response[:200])
        return response[pack_start:]

    def _gitee_parse_object_header(self, data, position):
        """读取 pack 对象头: 返回 (type, size, 内容起始位置)"""
        byte_value = data[position]
        position += 1
        object_type = (byte_value >> 4) & 7
        size = byte_value & 15
        shift = 4
        while byte_value & 0x80:
            byte_value = data[position]
            position += 1
            size |= (byte_value & 0x7F) << shift
            shift += 7
        return object_type, size, position

    def _gitee_read_varint_size(self, data, position):
        """git 对象头的大小字段 / delta 源目标大小: 小端 7bit 分组, 高位置续位。
        返回 (size, 读取后的新位置)"""
        shift = 0
        size = 0
        while True:
            byte_value = data[position]
            position += 1
            size |= (byte_value & 0x7F) << shift
            shift += 7
            if not byte_value & 0x80:
                break
        return size, position

    def _gitee_read_ofs_delta_offset(self, data, position):
        """ofs-delta 的负偏移编码: 大端 7bit 分组。返回 (offset, 读取后的新位置)"""
        offset = 0
        while True:
            byte_value = data[position]
            position += 1
            offset = (offset << 7) | (byte_value & 0x7F)
            if not byte_value & 0x80:
                break
        return offset, position

    def _gitee_object_hash(self, object_type_name, content):
        """计算 git 对象 sha1: sha1("<type> <size>\\0<content>")"""
        header = ("%s %d\0" % (object_type_name, len(content))).encode("ascii")
        return hashlib.sha1(header + content).digest()

    def _gitee_type_name(self, object_type):
        """pack 对象类型号 -> 类型名 (delta 还原后沿用基对象类型)"""
        return {1: "commit", 2: "tree", 3: "blob", 4: "tag"}.get(object_type, "blob")

    def _gitee_apply_delta(self, base_data, delta_data):
        """解 delta 指令流, 返回重建后的对象内容"""
        position = 0
        source_size, position = self._gitee_read_varint_size(delta_data, position)
        target_size, position = self._gitee_read_varint_size(delta_data, position)
        result = bytearray()
        while position < len(delta_data):
            opcode = delta_data[position]
            position += 1
            if opcode & 0x80:      # copy 指令: 从 base 复制
                copy_offset = 0
                copy_size = 0
                shift = 0
                for index in range(4):
                    if opcode & (1 << index):
                        copy_offset |= delta_data[position] << (index * 8)
                        position += 1
                for index in range(3):
                    if opcode & (0x10 << index):
                        copy_size |= delta_data[position] << (index * 8)
                        position += 1
                if copy_size == 0:
                    copy_size = 0x10000
                result.extend(base_data[copy_offset:copy_offset + copy_size])
            elif opcode:           # 插入指令: 字面量
                result.extend(delta_data[position:position + opcode])
                position += opcode
            else:
                raise RuntimeError("delta 指令流非法: opcode=0")
        return bytes(result)

    def _gitee_parse_pack(self, pack_data):
        """解析 pack 数据: 返回 raw_objects 列表, 每项 (type, payload, start_position)。
        payload 含义 (按类型区分):
            - 普通对象 (commit/tree/blob/tag): 解压后的完整内容
            - REF_DELTA (type 7): (base_sha20, delta解压数据)  前置 20 字节未压缩
            - OFS_DELTA (type 6): (offset, delta解压数据)      前置 varint 未压缩
        位置推进用 zlib 流实际消耗字节数 (zlib 流末尾后的剩余在 unused_data)"""
        if pack_data[:4] != b"PACK":
            raise RuntimeError("非法 pack 头")
        version, count = struct.unpack(">II", pack_data[4:12])
        if version not in (2, 3):
            raise RuntimeError("不支持的 pack 版本 %d" % version)
        position = 12
        raw_objects = []
        for index in range(count):
            start_position = position
            try:
                object_type, size, position = self._gitee_parse_object_header(
                    pack_data, position)
            except IndexError:
                raise RuntimeError("对象 %d 头部越界 (pos=%d total=%d)" % (
                    index, start_position, len(pack_data)))
            try:
                if object_type == 7:      # OBJ_REF_DELTA
                    base_sha = pack_data[position:position + 20]
                    if len(base_sha) < 20:
                        raise RuntimeError("对象 %d REF_DELTA 的 base sha 越界" % index)
                    position += 20
                    decompressor = zlib.decompressobj()
                    delta_data = decompressor.decompress(pack_data[position:])
                    consumed = len(pack_data) - position - len(decompressor.unused_data)
                    if consumed <= 0:
                        raise RuntimeError("对象 %d REF_DELTA 未消耗数据" % index)
                    position += consumed
                    payload = (base_sha, delta_data)
                elif object_type == 6:    # OBJ_OFS_DELTA
                    offset, position = self._gitee_read_ofs_delta_offset(
                        pack_data, position)
                    decompressor = zlib.decompressobj()
                    delta_data = decompressor.decompress(pack_data[position:])
                    consumed = len(pack_data) - position - len(decompressor.unused_data)
                    if consumed <= 0:
                        raise RuntimeError("对象 %d OFS_DELTA 未消耗数据" % index)
                    position += consumed
                    payload = (offset, delta_data)
                else:                     # 普通对象 (commit/tree/blob/tag)
                    decompressor = zlib.decompressobj()
                    content = decompressor.decompress(pack_data[position:])
                    consumed = len(pack_data) - position - len(decompressor.unused_data)
                    if consumed <= 0:
                        raise RuntimeError("对象 %d 未消耗数据" % index)
                    position += consumed
                    payload = content
            except zlib.error as error:
                raise RuntimeError("对象 %d 解压失败 (%s): pos=%d" % (
                    index, error, position))
            raw_objects.append((object_type, payload, start_position))
        return raw_objects

    def _gitee_checkout(self, head_sha, pack_data, dest_dir):
        """解析 pack 全部对象 (含 delta 还原), 按 head commit 的 tree 落盘到 dest_dir。
        返回落盘文件数"""
        raw_objects = self._gitee_parse_pack(pack_data)
        objects_by_sha = {}     # 20字节sha -> (type, content)
        objects_by_index = {}   # pack内序号 -> (type, content)
        pending_ref_delta = []  # [(index, base_sha, delta_data)]
        for index, (object_type, payload, start_position) in enumerate(raw_objects):
            if object_type == 7:      # REF_DELTA: 基对象可能后置, 进待解队列
                base_sha, delta_data = payload
                pending_ref_delta.append((index, base_sha, delta_data))
            elif object_type == 6:    # OFS_DELTA: 负偏移相对本对象起始位置
                offset, delta_data = payload
                base_offset = start_position - offset
                base_index = None
                for index2, (_, _, obj_position) in enumerate(raw_objects):
                    if obj_position == base_offset:
                        base_index = index2
                        break
                if base_index is None:
                    raise RuntimeError("ofs-delta 基线对象未定位 (offset=%d)" % offset)
                base_type, base_content = objects_by_index[base_index]
                resolved = self._gitee_apply_delta(base_content, delta_data)
                objects_by_index[index] = (base_type, resolved)
                objects_by_sha[self._gitee_object_hash(
                    self._gitee_type_name(base_type), resolved)] = (base_type, resolved)
            else:                     # 普通对象
                content = payload
                objects_by_index[index] = (object_type, content)
                objects_by_sha[self._gitee_object_hash(
                    self._gitee_type_name(object_type), content)] = (object_type, content)
        # 解析 ref-delta (基对象可能后置, 循环直到全部解析或无法推进)
        while pending_ref_delta:
            progress = False
            remaining = []
            for index, base_sha, delta_data in pending_ref_delta:
                if base_sha in objects_by_sha:
                    base_type, base_content = objects_by_sha[base_sha]
                    resolved = self._gitee_apply_delta(base_content, delta_data)
                    objects_by_index[index] = (base_type, resolved)
                    objects_by_sha[self._gitee_object_hash(
                        self._gitee_type_name(base_type), resolved)] = (base_type, resolved)
                    progress = True
                else:
                    remaining.append((index, base_sha, delta_data))
            if not progress and remaining:
                raise RuntimeError("ref-delta 基对象缺失, 无法还原 (%d 个)" % len(remaining))
            pending_ref_delta = remaining
        # 定位 head commit -> 根 tree -> 递归落盘
        head_digest = bytes.fromhex(head_sha)
        if head_digest not in objects_by_sha:
            raise RuntimeError("pack 里未找到 head 提交对象")
        commit_type, commit_content = objects_by_sha[head_digest]
        commit_text = commit_content.decode("utf-8", "replace")
        tree_line = [line for line in commit_text.split("\n") if line.startswith("tree ")]
        if not tree_line:
            raise RuntimeError("head 提交对象里没有 tree 字段")
        tree_sha = bytes.fromhex(tree_line[0].split(" ", 1)[1].strip())
        file_count = [0]
        self._gitee_write_tree(objects_by_sha, tree_sha, dest_dir, file_count)
        return file_count[0]

    def _gitee_write_tree(self, objects_by_sha, tree_sha, base_path, file_count):
        """递归把 tree 对象落盘为文件 (跳过 submodule)"""
        tree_type, tree_content = objects_by_sha[tree_sha]
        position = 0
        while position < len(tree_content):
            space_index = tree_content.index(b" ", position)
            mode = tree_content[position:space_index].decode("ascii")
            position = space_index + 1
            null_index = tree_content.index(b"\0", position)
            name = tree_content[position:null_index].decode("utf-8", "replace")
            position = null_index + 1
            child_sha = tree_content[position:position + 20]
            position += 20
            child_path = os.path.join(base_path, name)
            if mode == "40000":      # 子目录
                os.makedirs(child_path, exist_ok=True)
                self._gitee_write_tree(objects_by_sha, child_sha, child_path, file_count)
            elif mode == "160000":   # submodule, 跳过
                continue
            else:                    # blob (100644 / 100755 / 120000 symlink)
                blob_type, blob_content = objects_by_sha[child_sha]
                os.makedirs(os.path.dirname(child_path), exist_ok=True)
                with open(child_path, "wb") as file_handle:
                    file_handle.write(blob_content)
                if mode == "100755":
                    try:
                        os.chmod(child_path, 0o755)
                    except OSError:
                        pass
                file_count[0] += 1

    def green_release_version(self, release_info):
        """从 Release 信息取版本号 (去掉 tag 的 v 前缀, 如 v1.0.1 -> 1.0.1)"""
        tag = release_info.get("tag_name") or ""
        return tag[1:] if tag.startswith("v") else tag

    def green_find_zip_asset(self, release_info):
        """从版本信息里匹配绿色版分发 zip 资产。
        - GitHub 通道: 匹配 GREEN_ZIP_PREFIX + .zip 前缀的 Release 资产
        - Gitee 通道 : 整仓快照/发布版 asset 名不含该前缀, 直接取唯一 .zip 资产
        (source 为 "gitee" 或 "gitee_release" 都按 Gitee 规则匹配)
        返回元组 (资产名, 下载URL, 文件大小), 找不到返回 None"""
        assets = release_info.get("assets") or []
        is_gitee = release_info.get("source") in ("gitee", "gitee_release")
        for asset in assets:
            asset_name = asset.get("name") or ""
            if is_gitee:
                if asset_name.lower().endswith(".zip"):
                    return (asset_name, asset.get("browser_download_url") or "",
                            asset.get("size") or 0)
                continue
            if asset_name.startswith(GREEN_ZIP_PREFIX) and asset_name.lower().endswith(".zip"):
                return (asset_name, asset.get("browser_download_url") or "",
                        asset.get("size") or 0)
        return None

    def download_green_update(self, download_url, target_path, expected_size):
        """下载绿色版分发 zip 到 target_path (带进度日志), 下载后校验文件大小。
        大小不符则删除并抛异常; 成功返回 True"""
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        if os.path.exists(target_path):
            os.remove(target_path)      # 清除不完整/旧的下载文件
        self.log("开始下载: %s" % download_url)
        self.download_with_progress(download_url, target_path)
        actual_size = os.path.getsize(target_path)
        if expected_size and actual_size != expected_size:
            os.remove(target_path)
            raise RuntimeError("下载文件大小校验失败 (期望 %d 字节, 实际 %d 字节), 已删除请重试"
                               % (expected_size, actual_size))
        self.log("下载完成: %s (%.1f MB)" % (target_path, actual_size / 1024.0 / 1024.0))
        return True

    def _safe_extract_zip(self, zip_path, target_dir):
        """安全解压 zip 到目标目录 (逐成员写出, 防止 zip-slip 路径穿越)"""
        with zipfile.ZipFile(zip_path, "r") as zip_handle:
            for member in zip_handle.infolist():
                normalized_name = os.path.normpath(member.filename)
                if os.path.isabs(normalized_name) or normalized_name.startswith(".."):
                    self.log("跳过不安全路径(防路径穿越): %s" % member.filename)
                    continue
                target_path = os.path.join(target_dir, normalized_name)
                if member.is_dir():
                    os.makedirs(target_path, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(target_path), exist_ok=True)
                with zip_handle.open(member) as source_handle:
                    with open(target_path, "wb") as target_handle:
                        shutil.copyfileobj(source_handle, target_handle)

    def _detect_zip_content_root(self, extracted_dir):
        """判断解压后内容的根目录: 若解压后只有一个顶层目录且其内含绿色版标志文件
        (launcher.py / start.bat / DSH_Launcher.exe), 说明 zip 是"压缩整个文件夹"形态,
        返回该层目录; 否则返回解压目录本身"""
        entries = [name for name in os.listdir(extracted_dir)
                   if not name.startswith(".")]
        if len(entries) == 1:
            candidate = os.path.join(extracted_dir, entries[0])
            if os.path.isdir(candidate):
                if (os.path.isfile(os.path.join(candidate, "launcher.py")) or
                        os.path.isfile(os.path.join(candidate, "start.bat")) or
                        os.path.isfile(os.path.join(candidate, "DSH_Launcher.exe"))):
                    return candidate
        return extracted_dir

    def _normalize_update_structure(self, content_root):
        """修正旧版错误 zip 的目录结构 (2026-08-16, 需求 #21):
        旧打包命令 Compress-Archive 传 "plugins\\dsh-xxx" 子路径, PowerShell 会把该目录
        直接打在 zip 根、丢掉 plugins/ / skills/ 前缀, 导致更新覆盖时插件错位拷到程序根目录。
        这里把 content_root 下"本应位于 plugins/ / skills/ 的已知目录"归位到正确位置,
        使 robocopy 覆盖落点正确; 若正确位置已存在同名目录则跳过 (以 zip 内正确结构为准)"""
        plugin_names = ("dsh-archive-purge", "dsh-file-browser", "dsh-session-rewind")
        skill_names = ("dsh-deploy-maintain",)
        for plugin_name in plugin_names:
            misplaced_path = os.path.join(content_root, plugin_name)
            correct_path = os.path.join(content_root, "plugins", plugin_name)
            if os.path.isdir(misplaced_path) and not os.path.isdir(correct_path):
                plugins_dir = os.path.join(content_root, "plugins")
                os.makedirs(plugins_dir, exist_ok=True)
                shutil.move(misplaced_path, correct_path)
                self.log("归位错位插件目录: %s -> plugins\\%s" % (plugin_name, plugin_name))
        for skill_name in skill_names:
            misplaced_path = os.path.join(content_root, skill_name)
            correct_path = os.path.join(content_root, "skills", skill_name)
            if os.path.isdir(misplaced_path) and not os.path.isdir(correct_path):
                skills_dir = os.path.join(content_root, "skills")
                os.makedirs(skills_dir, exist_ok=True)
                shutil.move(misplaced_path, correct_path)
                self.log("归位错位 skill 目录: %s -> skills\\%s" % (skill_name, skill_name))

    def prepare_update_content_root(self, release_info, target_dir):
        """按更新来源准备"新版内容根目录", 返回该目录路径 (供 prepare_green_update 覆盖)。
        - github       : 下载分发 zip -> 解压 -> 检测内容根目录 (带/不带外层文件夹均兼容)
        - gitee_release: Gitee 发布版 zip 附件直连下载 (releases/download/... 不走挑战页,
                         2026-08-18 实测), 流程与 github 相同
        - gitee        : 整仓快照 -> git 智能 HTTP 协议克隆到 target_dir
                         (Gitee 无 Release 时的兜底; archive zip 会返回 JS 挑战页拿不到
                         真实 zip, 必须走 git 协议端点, 见 green_gitee_clone_tree)
        失败抛异常, 由调用方统一提示手动下载地址。
        注: 当 source 为 github 且实际下载 zip 失败时 (查询可达但 releases/download
        走不通), 会自动切换 Gitee 镜像源重试同版本 (见下方 download_green_update
        try/except 段, 用户需求 2026-08-19)。"""
        source = release_info.get("source") or "github"
        # 先清空目标目录, 避免上一次更新尝试残留旧文件被带进覆盖
        if os.path.exists(target_dir):
            shutil.rmtree(target_dir, ignore_errors=True)
        os.makedirs(target_dir, exist_ok=True)
        if source == "gitee":
            self.log("更新来源为 Gitee 整仓快照, 正在通过 git 协议克隆整仓 ...")
            # green_gitee_clone_tree 直接克隆到 target_dir (无外层嵌套), 返回落盘文件数;
            # 内容根目录即 target_dir 本身
            self.green_gitee_clone_tree(target_dir)
            self.log("更新内容根目录: %s" % target_dir)
            return target_dir
        # GitHub 发布版: 下载 zip -> 解压 -> 检测内容根目录
        # (下面的下载失败自动切换 Gitee 镜像, 见 prepare_update_content_root 开头注释)
        asset = self.green_find_zip_asset(release_info)
        if asset is None:
            raise RuntimeError("未找到匹配的绿色版分发 zip 资产")
        asset_name, download_url, asset_size = asset
        target_path = os.path.join(GREEN_UPDATE_DIR, asset_name)
        try:
            self.download_green_update(download_url, target_path, asset_size)
        except Exception as download_error:
            # 钩子: 若已是 Gitee 来源再失败则直接抛 (避免递归切换)
            is_gitee_now = source in ("gitee", "gitee_release")
            if is_gitee_now:
                raise
            # ===== 用户需求 (2026-08-19): GitHub 下载失败 -> 自动替换 Gitee 重试 =====
            # 场景: 查询阶段 api.github.com 可达能查到最新版本号, 但实际下载 zip 时
            # releases/download 走不通 (不同网络路径), 导致一直卡在 GitHub 反复失败。
            # 这里在首次下载异常后自动改用 Gitee 镜像源重新拉取同版本 zip。
            self.log("GitHub 下载失败: %s, 自动切换 Gitee 镜像源重试同版本 ..."
                     % download_error)
            gitee_info = self.green_gitee_latest()
            if gitee_info is None:
                self.log("Gitee 镜像源不可用, 放弃自动切换 (回到原始报错)")
                raise download_error
            # 防降级: 只接受版本号 >= 本次想下载的版本, 避免 Gitee 落后时装回旧版
            try:
                want_version = self.green_release_version(release_info)
                gitee_version = self.green_release_version(gitee_info)
                if (want_version and gitee_version
                        and self._green_version_greater(want_version, gitee_version)):
                    self.log("Gitee 镜像源版本 v%s 低于目标 v%s, 放弃自动切换"
                             % (gitee_version, want_version))
                    raise download_error
            except Exception:
                pass  # 版本比对失败不阻断, 直接用 Gitee 结果
            gitee_asset = self.green_find_zip_asset(gitee_info)
            if gitee_asset is None:
                self.log("Gitee 镜像源无可用 zip 资产, 放弃自动切换")
                raise download_error
            gitee_name, gitee_url, gitee_size = gitee_asset
            asset_name, download_url, asset_size = (gitee_name, gitee_url, gitee_size)
            target_path = os.path.join(GREEN_UPDATE_DIR, asset_name)
            self.log("已切换 Gitee 镜像源, 开始下载: %s" % gitee_url)
            self.download_green_update(gitee_url, target_path, gitee_size)
            # 成功后把来源记为 Gitee, 供后续失败提示与覆盖来源保持一致
            release_info["source"] = "gitee_release"
        self._safe_extract_zip(target_path, target_dir)
        content_root = self._detect_zip_content_root(target_dir)
        self.log("更新内容根目录: %s" % content_root)
        return content_root

    def prepare_green_update(self, content_root, new_version="", manual_zip_url="",
                             source="github"):
        """准备覆盖安装: 校验内容根目录, 修正旧版错位目录结构, 生成 update_job.json
        (由独立更新程序 DSH_Update.exe 在启动器退出后执行覆盖; 任务文件里带上手动下载
        地址供失败时提示)。
        content_root: 新版内容根目录 (由 prepare_update_content_root 按来源准备:
            GitHub=zip 解压, Gitee=git 协议克隆整仓, 见 green_gitee_clone_tree)。
        source: 更新来源 ("github" 或 "gitee"), 决定失败时给用户的"手动发布页"地址。
        返回元组 (内容根目录, job 文件路径); 失败抛异常"""
        update_dir = GREEN_UPDATE_DIR
        os.makedirs(update_dir, exist_ok=True)
        # 1. 校验内容根目录 (zip 解压或 git 克隆的产物)
        if not os.path.isdir(content_root):
            raise RuntimeError("更新内容根目录不存在: %s" % content_root)
        # 2. 修正旧版错误 zip 的插件/skill 错位目录 (需求 #21)
        self._normalize_update_structure(content_root)
        # 3. 生成更新任务文件 (JSON), 由 DSH_Update.exe 读取执行
        if source in ("gitee", "gitee_release"):
            manual_release_page = GITEE_REPO_PAGE_URL   # Gitee 提示去仓库页 (含发布版入口)
        else:
            manual_release_page = "https://github.com/%s/releases/latest" % GITHUB_REPO
        job_path = os.path.join(update_dir, "update_job.json")
        job_data = {
            "base_dir": BASE_DIR,                       # 程序根目录 (覆盖目标)
            "content_root": content_root,               # 新版内容根目录 (来源)
            "backup_dir": os.path.join(update_dir, "backup"),  # 旧文件备份目录
            "relaunch_mode": "bat" if not self._is_frozen() else "exe",  # 重启入口形态
            "new_version": new_version,                 # 新版本号 (状态窗口显示)
            # 失败时给用户手动下载覆盖源文件的地址 (用户需求 2026-08-18)
            "manual_release_url": manual_release_page,
            "manual_zip_url": manual_zip_url,
        }
        with open(job_path, "w", encoding="utf-8") as file_handle:
            json.dump(job_data, file_handle, ensure_ascii=False, indent=2)
        self.log("更新任务文件已生成: %s" % job_path)
        return content_root, job_path

    def launch_update_agent(self, job_path):
        """以分离进程方式启动独立更新程序 (DSH_Update.exe, 兜底用内置 python 跑
        update_agent.py), 使其脱离启动器进程树: 启动器随后退出, 由更新程序在独立
        进程里完成 等本体退出 -> 备份 -> 覆盖 -> 重启, 失败时弹窗给出手动下载地址。

        之所以用独立更新程序而不是 bat/自覆盖: 运行中的 DSH_Launcher.exe 被 Windows
        锁定, 无法原地替换; 更新程序启动后先把自己复制到 runtime/tmp 再从副本运行,
        连 DSH_Update.exe 自身也能被新版覆盖。"""
        update_exe = os.path.join(BASE_DIR, "DSH_Update.exe")
        if os.path.isfile(update_exe):
            # 首选独立更新程序 (绿色版自带, 不依赖系统 python / cmd)
            command_line = [update_exe, "--apply", job_path]
        else:
            # 兜底: 用内置便携 python 直接跑 update_agent.py
            python_exe = self.find_python_exe()
            if python_exe is None:
                raise RuntimeError(
                    "程序目录缺少 DSH_Update.exe 且找不到内置 Python, 无法自动更新。"
                    "请到 GitHub Release 手动下载新版覆盖。")
            script_path = os.path.join(BASE_DIR, "update_agent.py")
            if not os.path.isfile(script_path):
                raise RuntimeError("程序目录缺少 update_agent.py, 无法自动更新。")
            command_line = [python_exe, script_path, "--apply", job_path]
        if sys.platform == "win32":
            creation_flags = (subprocess.DETACHED_PROCESS |
                              subprocess.CREATE_NEW_PROCESS_GROUP)
        else:
            # 非 Windows: 普通后台启动 (绿色便携主要面向 Windows, 这里做兜底)
            creation_flags = 0
        self.log("正在启动独立更新程序 (启动器即将退出) ...")
        subprocess.Popen(command_line, creationflags=creation_flags,
                         cwd=BASE_DIR, close_fds=True,
                         stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)

    def build_env(self):
        """构造运行环境: 把便携 Node 的 bin 目录与 pnpm 全局目录加入 PATH,
        并把 npm/pnpm/临时目录全部重定向到本地 runtime, 实现绿色便携"""
        env = dict(os.environ)
        path_entries = []
        node_bin = self.node_bin_dir()
        if node_bin:
            path_entries.append(node_bin)
        # pnpm 全局目录加入 PATH: dsh plugin 命令会用 shell 转发 pnpm,
        # 必须能在 PATH 里找到便携 pnpm.cmd, 否则报 pnpm not found
        path_entries.append(PNPM_HOME_DIR)
        env["PATH"] = os.pathsep.join(path_entries) + os.pathsep + env.get("PATH", "")
        # 所有数据 (会话/配置/存储) 都放在程序目录内, 保证绿色便携
        env["DSH_HOME"] = DSH_HOME_DIR
        # npm: 缓存 / 用户配置 / 禁止全局安装 → 本地 (避免写用户主目录 ~/.npm 等)
        env["npm_config_cache"] = NPM_CACHE_DIR
        env["npm_config_userconfig"] = NPM_USER_CONFIG
        env["npm_config_global"] = "false"
        env["npm_config_update_notifier"] = "false"
        env["npm_config_fund"] = "false"
        # pnpm: 全局 home → 本地 (dsh 的插件管理基于 pnpm)。
        # 内容寻址存储不要另指位置: 只设 PNPM_HOME 时 pnpm 11 会自动落到
        # <PNPM_HOME>\store, 与已装 node_modules 记录的 store 天然一致。
        # 另设 storeDir 会触发 ERR_PNPM_UNEXPECTED_STORE (v1.0.51 踩坑, 见
        # remove_profile_store_dir_override)。
        env["PNPM_HOME"] = PNPM_HOME_DIR
        # 临时目录 → 本地 (绿色便携, 默认 runtime/tmp; config.json 的 tmp_dir 可覆盖)
        tmp_dir = self.config.get("tmp_dir") or TMP_DIR
        env["TEMP"] = tmp_dir
        env["TMP"] = tmp_dir
        # v24(6): opencli 安装器 (@dsh-workbench/adapter-runtime) 的 toolchainNpmrcOf()
        # 默认把 @jackwener:registry 写成 registry.npmjs.org; 官方源在 Clash fake-ip
        # 且未开代理的网络下不可达, `pnpm add opencli` 会一直挂到超时, 表现为
        # 「安装 opencli 卡死」。该插件支持用 DSH_WB_OPENCLI_REGISTRY 覆盖源, 这里在
        # 进程环境层统一指到国内镜像。用户/系统显式设置过则一律尊重, 不覆盖。
        if not str(env.get("DSH_WB_OPENCLI_REGISTRY", "")).strip():
            env["DSH_WB_OPENCLI_REGISTRY"] = NPM_REGISTRY["cn"]
        return env

    def _apply_language_preference(self):
        """把启动器 config.json 的 language 写入 DSH profile 的 cordis.patch.yml。

        DSH v0.1.7+ (2026-09) 起, 插件配置持久化由 Cordis 框架直接写入
        profile 目录下的 cordis.patch.yml (每个插件一个 - id / name / config 条目),
        旧 settings.yaml 只在首次导入时读一次, 之后不再生效。
        本函数把 locale.preference 写成一个 id=locale 的 patch entry,
        DSH LocaleRuntime 启动时会从 Cordis 配置树自动读到。
        每次启动 DSH 前调用, 让 WebUI 以启动器语言为初始语言。
        """
        launcher_lang = self.config.get("language", "zh")
        if launcher_lang not in ("zh", "en"):
            launcher_lang = "zh"

        # cordis.patch.yml 路径: DSH_HOME_DIR/profiles/{DEFAULT_PROFILE}/cordis.patch.yml
        profile_dir_path = os.path.join(DSH_HOME_DIR, "profiles", DEFAULT_PROFILE)
        patch_yml_path = os.path.join(profile_dir_path, "cordis.patch.yml")
        os.makedirs(profile_dir_path, exist_ok=True)

        try:
            import yaml
        except ImportError:
            # PyInstaller 打包版可能没带 PyYAML; 内置 Python (start.bat) 已 pip install,
            # 但 EXE 模式下 PyInstaller 不会自动收集 yaml 子模块 (libyaml 等)。
            # 兜底: 记录日志后跳过, 不阻断启动流程。
            self.log("语言同步: PyYAML 未安装, 跳过 cordis.patch.yml 写入 (请在 PyInstaller 打包时 --collect-all yaml)")
            return

        # 读现有 patch 列表 + 保留文件前导注释 (PyYAML 会丢, 需要手动截取)
        leading_comments = ""   # 以 # 开头或空行的前导文本, 写回时拼在最前
        patch_entries = []
        if os.path.isfile(patch_yml_path):
            try:
                with open(patch_yml_path, "r", encoding="utf-8") as fh:
                    raw_text = fh.read()
                # 从第一个非注释/非空行开始切分 —— 切出来的就是 patch 列表正文
                first_data_index = 0
                for idx, line in enumerate(raw_text.splitlines(True)):
                    stripped = line.lstrip()
                    if stripped.startswith("#") or stripped == "":
                        first_data_index = idx + 1
                        continue
                    else:
                        break
                leading_comments = "".join(raw_text.splitlines(True)[:first_data_index])
                # 只有真的提取到了注释行, 才确保末尾有换行 (避免加出一个多余空行)
                if leading_comments and not leading_comments.endswith("\n"):
                    leading_comments += "\n"
                patch_entries = yaml.safe_load(raw_text) or []
                if not isinstance(patch_entries, list):
                    # 顶层不是 list, 放弃解析, 当作空列表重建
                    self.log("语言同步: cordis.patch.yml 顶层不是 list, 将重建 locale entry")
                    patch_entries = []
            except Exception as error:
                self.log("语言同步: 读 cordis.patch.yml 失败 (%s), 将重建 locale entry" % error)
                patch_entries = []

        # 找 id=locale 的 entry, 更新或追加
        found_entry = None
        for entry in patch_entries:
            if isinstance(entry, dict) and entry.get("id") == "locale":
                found_entry = entry
                break

        if found_entry is not None:
            found_entry.setdefault("config", {})["preference"] = launcher_lang
            action_label = "更新"
        else:
            patch_entries.append({
                "id": "locale",
                "config": {"preference": launcher_lang},
            })
            action_label = "新增"

        # 写回 YAML —— 先拼前导注释, 再 dump patch list (default_flow_style=False 块格式)
        try:
            dumped = yaml.dump(patch_entries, allow_unicode=True,
                               default_flow_style=False, sort_keys=False)
            # yaml.dump 末尾自带换行; leading_comments 也确保以 \n 结尾
            full_content = leading_comments + dumped
            with open(patch_yml_path, "w", encoding="utf-8") as fh:
                fh.write(full_content)
            self.log("语言同步: %s cordis.patch.yml locale.preference = %s" % (action_label, launcher_lang))
        except Exception as error:
            self.log("语言同步: 写 cordis.patch.yml 失败: %s" % error)

    def ensure_runtime_dirs(self):
        """确保 runtime 下的所有目录与本地配置文件存在"""
        tmp_dir = self.config.get("tmp_dir") or TMP_DIR
        workspace_path = self.resolve_default_workspace()
        for directory in (RUNTIME_DIR, NPM_CACHE_DIR, PNPM_HOME_DIR,
                          PNPM_STORE_DIR, tmp_dir, DSH_HOME_DIR, workspace_path):
            os.makedirs(directory, exist_ok=True)
        # 本地 npm 用户配置文件: 空文件即可, 用于阻断对用户主目录 ~/.npmrc 的读写
        if not os.path.exists(NPM_USER_CONFIG):
            with open(NPM_USER_CONFIG, "w", encoding="utf-8") as file_handle:
                file_handle.write("# local npm userconfig for DSH launcher\n")

    # ---------- 工作区自动解析 (解决 Windows ACL 临时目录冲突) ----------
    def _tmp_dir(self):
        """当前生效的临时根目录 (config.json 的 tmp_dir 优先, 否则默认 runtime/tmp)。"""
        return self.config.get("tmp_dir") or TMP_DIR

    def workspace_conflicts_with_tmp(self, workspace_path, tmp_dir=None):
        """判断某个工作区是否与临时根目录冲突。

        dsh 的 Windows ACL 沙箱要求临时根目录不能位于会话工作区内部, 否则
        该会话所有 shell 工具报: "Windows ACL temp root must be outside the workspace"。
        冲突判定: 临时目录是工作区的子路径(严格包含, 不含两者同路径)。
        路径无法归一化(如不同盘符)时按不冲突处理, 不阻断启动。
        """
        tmp_dir = tmp_dir or self._tmp_dir()
        workspace_abs = os.path.normcase(os.path.normpath(os.path.abspath(workspace_path)))
        tmp_abs = os.path.normcase(os.path.normpath(os.path.abspath(tmp_dir)))
        try:
            common = os.path.commonpath([workspace_abs, tmp_abs])
        except ValueError:
            return False   # 不同盘符等无法比较 → 视为不冲突
        return common == workspace_abs and tmp_abs != workspace_abs

    def resolve_default_workspace(self):
        """自动解析一个与临时目录不冲突的默认工作区路径 (不写死)。

        规则(按优先级):
          1) 用户 config.json 显式配置了 default_workspace → 直接使用;
             若它与临时目录冲突, 记警告并回退到自动解析结果。
          2) 程序根目录 BASE_DIR 本身与临时目录不冲突 → 直接用程序根目录。
          3) 冲突(即绿色便携默认形态: 程序根目录内含 runtime/tmp)
             → 取程序目录内不包含临时目录的子目录 BASE_DIR/workspace。
        返回: 解析出的工作区绝对路径。
        """
        configured = (self.config.get("default_workspace") or "").strip()
        if configured:
            if self.workspace_conflicts_with_tmp(configured):
                self.log("警告: 配置的默认工作区包含临时目录(%s), 已回退到自动解析"
                         % self._tmp_dir())
            else:
                return os.path.abspath(configured)
        if self.workspace_conflicts_with_tmp(BASE_DIR):
            return os.path.join(BASE_DIR, DEFAULT_WORKSPACE_SUBDIR)
        return BASE_DIR

    # ---------- 插件管理 (基于 dsh plugin 转发 pnpm) ----------
    def find_pnpm_exe(self):
        """返回便携 pnpm 的可执行文件路径 (Windows 为 pnpm.cmd, 其他平台为 pnpm)"""
        if sys.platform == "win32":
            return os.path.join(PNPM_HOME_DIR, "pnpm.cmd")
        return os.path.join(PNPM_HOME_DIR, "pnpm")

    def pnpm_installed(self):
        """判断便携 pnpm 是否已安装"""
        return os.path.isfile(self.find_pnpm_exe())

    def install_pnpm(self):
        """安装 pnpm 到便携 runtime (供 dsh plugin 命令转发使用)
        已安装则直接返回; 需要便携 Node 已就绪"""
        if self.pnpm_installed():
            self.log("pnpm 已就绪: %s" % self.find_pnpm_exe())
            return True
        npm_cli = self.find_npm_cli()
        node_exe = self.find_node_exe()
        if npm_cli is None or node_exe is None:
            raise RuntimeError("未找到便携 Node, 无法安装 pnpm (请先点击「安装环境」)")
        self.ensure_runtime_dirs()
        self.log("未检测到便携 pnpm, 开始自动安装 ...")
        # 用便携 npm 全局安装 pnpm, --prefix 使其落在本地 runtime/pnpm-home
        command = [node_exe, npm_cli, "install", "-g", "pnpm",
                   "--prefix", PNPM_HOME_DIR,
                   "--cache", NPM_CACHE_DIR,
                   "--userconfig", NPM_USER_CONFIG,
                   "--no-audit", "--no-fund"]
        mirror, is_auto = self.resolve_mirror()
        if not is_auto:
            resolved_registry = self._v24_resolve_registry(NPM_REGISTRY[mirror])
            command.append("--registry=%s" % resolved_registry)
            self.log("使用镜像源: %s" % resolved_registry)
        return_code, _output = self._stream_subprocess(
            command, cwd=DSH_DIR, env=self.build_env(),
            timeout=300, log_prefix="npm: ")
        if return_code != 0 or not self.pnpm_installed():
            raise RuntimeError("pnpm 安装失败, 请检查网络后重试 (详见上方 npm 输出)")
        self.log("pnpm 安装成功: %s" % self.find_pnpm_exe())
        return True

    def strip_bom_from_profile_packages(self, profile):
        """清除 profile 的 node_modules 下所有 package.json 开头的 UTF-8 BOM (U+FEFF).

        背景: 个别 npm 包(如 dsh-tool-vision)发布时 package.json 带了 UTF-8 BOM,
        dsh 内部用 JSON.parse 直接解析该文件时会报
        "SyntaxError: Unexpected token '\ufeff'" 而崩溃, 导致插件安装/移除失败。
        BOM 对 JSON 无任何语义, 剥掉后不影响任何 JSON 解析器。
        """
        profile_modules = os.path.join(DSH_HOME_DIR, "profiles", profile, "node_modules")
        if not os.path.isdir(profile_modules):
            return
        stripped_count = 0
        for root, _directories, files in os.walk(profile_modules):
            if "package.json" not in files:
                continue
            package_json_path = os.path.join(root, "package.json")
            try:
                with open(package_json_path, "rb") as file_handle:
                    head = file_handle.read(3)
                if head != b"\xef\xbb\xbf":
                    continue
                with open(package_json_path, "rb") as file_handle:
                    content = file_handle.read()
                with open(package_json_path, "wb") as file_handle:
                    file_handle.write(content[3:])
                stripped_count += 1
            except OSError:
                # 个别文件被占用或只读时忽略, 不阻断整个命令
                continue
        if stripped_count > 0:
            self.log("已清除 %d 个 package.json 的 UTF-8 BOM (修复 dsh JSON 解析崩溃)" % stripped_count)

    def run_plugin_command(self, profile, arguments):
        """执行 dsh plugin 命令 (转发给 profile 目录里的 pnpm), 返回 (退出码, 输出文本)
        会自动确保 pnpm 就绪; 找不到 node/dsh 时抛异常。
        特别处理: 个别 npm 包(package.json 带 UTF-8 BOM)会让 dsh 的 JSON.parse 崩溃,
        本方法在命令前先清一遍存量 BOM, 失败后清理本次新装的 BOM 并重试一次
        (见 strip_bom_from_profile_packages)。"""
        node_exe = self.find_node_exe()
        if node_exe is None:
            raise RuntimeError("未找到便携 Node, 请先安装环境")
        dsh_js = os.path.join(DSH_DIR, DSH_BIN_JS)
        if not os.path.isfile(dsh_js):
            raise RuntimeError("未找到 dsh 入口文件, 请先安装环境")
        if not self.pnpm_installed():
            self.install_pnpm()
        command = [node_exe, dsh_js, "plugin", "--profile", profile] + list(arguments)

        def execute_once():
            """实际执行一次 dsh 插件命令, 返回 (退出码, 输出文本)"""
            self.log("执行插件命令: dsh plugin --profile %s %s" % (profile, " ".join(arguments)))
            try:
                return self._stream_subprocess(
                    command, cwd=BASE_DIR, env=self.build_env(),
                    timeout=600, log_prefix="plugin: ")
            except subprocess.TimeoutExpired:
                raise RuntimeError("插件命令执行超时 (超过 10 分钟), 请检查网络后重试")

        # 先清一遍存量 package.json 的 BOM (历史遗留或重装时可能带 BOM)
        self.strip_bom_from_profile_packages(profile)
        # pnpm 11 strictDepBuilds (避坑 44): 提前补齐已预构建原生依赖的 false 声明,
        # 避免 ERR_PNPM_IGNORED_BUILDS 让安装以非 0 退出。绿色版分发不含 runtime/,
        # so 必须由启动器在本机自动化补丁, 新电脑无需手改 pnpm-workspace.yaml。
        self.ensure_pnpm_native_allowbuilds(profile)
        exit_code, output = execute_once()
        if exit_code != 0:
            # 本次 pnpm 刚下载的包可能带 BOM 导致 dsh JSON.parse 崩溃;
            # 清掉 BOM 后重试一次 (pnpm 幂等, 不重复下载, 很快完成)
            self.strip_bom_from_profile_packages(profile)
            # pnpm 11 两类构建拦截互补处理:
            #   - git 源插件 prepare 脚本 (ERR_PNPM_GIT_DEP_PREPARE_NOT_ALLOWED, 避坑 44)
            #     → 提取报错里的放行 key 写入 allowBuilds true (幂等);
            #   - 注册表原生依赖被忽略的构建脚本 (ERR_PNPM_IGNORED_BUILDS)
            #     → 把报错提示里的包名写入 allowBuilds false (幂等);
            # 无论是否发生写入都重试一次, 以保留原有 BOM 修复重试能力
            self.auto_allow_git_build(profile, output)
            self.auto_approve_ignored_builds(profile, output)
            exit_code, output = execute_once()
        # 无论 pnpm 退出码如何, 只要命令执行完就同步一次编排层:
        # 官方 reconcile 只在 pnpm exit 0 时运行, 且不识别 disabled 列表,
        # 这里兜底保证 bundles 始终与已安装依赖 + 停用状态一致。
        try:
            self.reconcile_bundles(profile)
        except Exception as error:
            self.log("同步编排层失败 (不影响插件命令结果): %s" % error)
        return exit_code, output

    # ---------- pnpm-workspace.yaml allowBuilds 自愈 (pnpm 11+) ----------
    # 背景: pnpm 11+ strictDepBuilds (见 DEV_NOTES 避坑 44) 默认拦 git 源插件
    # (如 dsh-market) 的 prepare 构建脚本 → ERR_PNPM_GIT_DEP_PREPARE_NOT_ALLOWED 中断;
    # 已预构建的原生依赖 (node-pty/ssh2 等) 则要显式声明 false 跳过重复构建, 否则报
    # ERR_PNPM_IGNORED_BUILDS 以非 0 退出。绿色版分发 zip 不含 runtime/, 因此必须由
    # 启动器在本机自动补齐, 新电脑无需手改 profile 的 pnpm-workspace.yaml。

    def _pnpm_workspace_yaml(self, profile):
        """返回 profile 的 pnpm-workspace.yaml 绝对路径"""
        return os.path.join(DSH_HOME_DIR, "profiles", profile, "pnpm-workspace.yaml")

    def _format_allow_build_key(self, each_key):
        """key 含冒号时自动加单引号包裹 (与现有 git 源 key 的写法一致),
        避免 YAML 把第一个冒号误判为 key 分隔。"""
        if ":" in each_key:
            return "'%s'" % each_key.replace("'", "''")
        return each_key

    def set_allow_builds(self, profile, entry_mapping):
        """把 {全key: bool} 合并写入 profile 的 pnpm-workspace.yaml 的 allowBuilds 节。
        幂等: 已存在的布尔声明 key 不动, 占位行/重复行/缺失项统一规范化; 返回是否发生了修改。
        key 含冒号 (如 git 源的 dshmarket@https://...) 时自动加单引号包裹,
        避免 YAML 把第一个冒号误判为 key 分隔。"""
        yaml_path = self._pnpm_workspace_yaml(profile)
        if not os.path.isfile(yaml_path):
            return False
        with open(yaml_path, "r", encoding="utf-8") as file_handle:
            text = file_handle.read()

        changed = False
        mapping = {}   # key -> {"line": str, "is_bool": bool}
        order = []     # [{"kind": "key", "key": str}, {"kind": "line", "line": str}, ...]

        allow_match = re.search(r"(?m)^allowBuilds:\s*\n((?:[ \t]+[^\n]*\n)*)", text)
        if allow_match:
            block = allow_match.group(1)
            for each_line in block.splitlines():
                if not each_line.strip():
                    order.append({"kind": "line", "line": each_line})
                    continue
                item_match = re.match(
                    r"[ \t]+(['\"]?)([^\n]*?)\1\s*:\s*(.+?)\s*$", each_line)
                if not item_match:
                    # 注释或其他非 key:value 行
                    order.append({"kind": "line", "line": each_line})
                    continue
                key = item_match.group(2)
                value = item_match.group(3).strip()
                is_bool = value in ("true", "false")

                if key in mapping:
                    # 重复 key → 去重
                    existing = mapping[key]
                    # 先从 order 里删掉旧的那条 key 条目
                    for idx, entry in enumerate(order):
                        if entry.get("kind") == "key" and entry.get("key") == key:
                            del order[idx]
                            break
                    if is_bool and not existing["is_bool"]:
                        # 新行是布尔 + 存量是占位 → 用新行替换
                        mapping[key] = {"line": each_line, "is_bool": True}
                        order.append({"kind": "key", "key": key})
                        changed = True
                    else:
                        # 新行是占位/非布尔 → 丢弃; 或两个都是布尔 → 保留先出现的那个
                        # 先出现的 mapping 还在, 需要重新加回 order
                        order.append({"kind": "key", "key": key})
                        changed = True
                else:
                    mapping[key] = {"line": each_line, "is_bool": is_bool}
                    order.append({"kind": "key", "key": key})

        # 合并 entry_mapping
        for each_key, each_value in entry_mapping.items():
            if each_key not in mapping:
                formatted_key = self._format_allow_build_key(each_key)
                target_line = "  %s: %s" % (formatted_key, "true" if each_value else "false")
                mapping[each_key] = {"line": target_line, "is_bool": True}
                order.append({"kind": "key", "key": each_key})
                changed = True
            elif not mapping[each_key]["is_bool"]:
                # 占位行 → 替换为目标布尔行
                formatted_key = self._format_allow_build_key(each_key)
                target_line = "  %s: %s" % (formatted_key, "true" if each_value else "false")
                mapping[each_key]["line"] = target_line
                mapping[each_key]["is_bool"] = True
                changed = True
            # 已是布尔 → 不动 (保留用户设置)

        # 写入阶段
        if allow_match is None and not mapping:
            # 没有 allowBuilds 节且无新条目可加
            return False
        if not changed:
            return False

        # 重建块
        new_block_lines = []
        for entry in order:
            if entry["kind"] == "key":
                new_block_lines.append(mapping[entry["key"]]["line"])
            else:
                new_block_lines.append(entry["line"])
        new_block = "\n".join(new_block_lines) + "\n"

        if allow_match:
            text = text[:allow_match.start(1)] + new_block + text[allow_match.end(1):]
        else:
            text = text.rstrip() + "\n\nallowBuilds:\n" + new_block

        with open(yaml_path, "w", encoding="utf-8") as file_handle:
            file_handle.write(text)
        return True

    def remove_profile_store_dir_override(self, profile):
        """移除 v1.0.51 写入 pnpm-workspace.yaml 的 storeDir 覆盖行, 返回是否修改。

        v1.0.51 把 storeDir 指到 runtime/pnpm-store, 但 profile 里既有 node_modules
        的 .modules.yaml 记录的是安装时的真实 store (runtime/pnpm-home/store/v11)。
        pnpm 11 发现当前 store 与记录不一致会报 ERR_PNPM_UNEXPECTED_STORE, 直接拒绝
        所有安装/卸载 (用户表现为插件装不上、卸不掉)。
        这里只删"等于旧版启动器写入值"的覆盖行, 用户自定义的其它 storeDir 保留;
        删掉后 pnpm 回到 PNPM_HOME 决定的默认 store, 与 node_modules 天然一致。"""
        yaml_path = self._pnpm_workspace_yaml(profile)
        if not os.path.isfile(yaml_path):
            return False
        with open(yaml_path, "r", encoding="utf-8") as file_handle:
            text = file_handle.read()
        override_value = PNPM_STORE_OVERRIDE_DIR.replace("\\", "/").lower()
        removed = False
        kept_lines = []
        for each_line in text.splitlines(True):
            line_match = re.match(r"^storeDir[ \t]*:[ \t]*(\S.*?)[ \t]*\r?\n?$", each_line)
            if line_match:
                current_value = line_match.group(1).strip().strip("'\"")
                if current_value.replace("\\", "/").rstrip("/").lower() == override_value.rstrip("/"):
                    removed = True
                    continue
            kept_lines.append(each_line)
        if not removed:
            return False
        with open(yaml_path, "w", encoding="utf-8") as file_handle:
            file_handle.write("".join(kept_lines))
        self.log("已移除 pnpm storeDir 覆盖, 恢复默认存储位置 (profile %s)" % profile)
        return True

    def remove_all_profiles_store_dir_override(self):
        """对所有已存在的 profile 移除旧版 storeDir 覆盖 (幂等, 服务启动前调用),
        修复 v1.0.51 升级用户"插件装不上/卸不掉"的问题。"""
        profiles_dir = os.path.join(DSH_HOME_DIR, "profiles")
        if not os.path.isdir(profiles_dir):
            return
        for profile in os.listdir(profiles_dir):
            if not os.path.isdir(os.path.join(profiles_dir, profile)):
                continue
            try:
                self.remove_profile_store_dir_override(profile)
            except Exception as error:
                self.log("[警告] 移除 profile %s 的 pnpm storeDir 覆盖失败: %s" % (profile, error))

    def ensure_pnpm_native_allowbuilds(self, profile):
        """首次装插件/装环境时幂等补齐已预构建原生依赖的 false 声明, 避免
        ERR_PNPM_IGNORED_BUILDS 让安装以非 0 退出 (避坑 44)。
        同一份 pnpm-workspace.yaml 里还负责移除旧版 storeDir 覆盖 (见
        remove_profile_store_dir_override), 避免 ERR_PNPM_UNEXPECTED_STORE。"""
        try:
            self.remove_profile_store_dir_override(profile)
        except Exception as error:
            self.log("[警告] 移除 pnpm storeDir 覆盖失败: %s" % error)
        entry_mapping = {}
        for package_name in ("cloudflared", "cpu-features", "koffi",
                             "node-pty", "protobufjs", "ssh2"):
            entry_mapping[package_name] = False
        try:
            if self.set_allow_builds(profile, entry_mapping):
                self.log("已为 profile %s 补充 pnpm allowBuilds 原生依赖跳过构建声明"
                         % profile)
        except Exception as error:
            self.log("[警告] 补充 pnpm allowBuilds 失败: %s" % error)

    def auto_approve_ignored_builds(self, profile, command_output):
        """检测 pnpm 的 ERR_PNPM_IGNORED_BUILDS, 把报错提示里"被忽略构建脚本"的
        注册表原生依赖 (如 koffi, 其发布包自带预编译产物) 按包名写入 allowBuilds
        false (幂等), 消除非 0 退出码, 返回是否发生写入。
        与 auto_allow_git_build 互补: 那个处理 git 源依赖的 prepare 构建拦截,
        本方法处理注册表里"有构建脚本但无需重复构建"的原生依赖。"""
        if "ERR_PNPM_IGNORED_BUILDS" not in command_output:
            return False
        match = re.search(r"Ignored build scripts:\s*([^\n]+)", command_output)
        if not match:
            return False
        package_names = set()
        for token in match.group(1).split(","):
            token = token.strip()
            if not token:
                continue
            # 去掉版本号后缀 (koffi@3.1.6 -> koffi), allowBuilds 用裸包名
            package_name = re.split(r"@", token, maxsplit=1)[0].strip()
            if package_name:
                package_names.add(package_name)
        if not package_names:
            return False
        self.log("检测到 pnpm 忽略构建脚本的原生依赖, 已按否写入 allowBuilds: %s"
                 % ", ".join(sorted(package_names)))
        return self.set_allow_builds(profile, {name: False for name in package_names})

    def auto_allow_git_build(self, profile, command_output):
        """检测安装失败输出里的 ERR_PNPM_GIT_DEP_PREPARE_NOT_ALLOWED, 提取 git 源插件的
        放行 key (形如 dshmarket@https://codeload.github.com/.../<commit>) 写入
        allowBuilds true (幂等), 返回是否发生了写入。key 含完整 commit hash,
        包名/版本/分支均不匹配 (见 DEV_NOTES 避坑 44)。"""
        if "ERR_PNPM_GIT_DEP_PREPARE_NOT_ALLOWED" not in command_output:
            return False
        key = None
        # 优先取 pnpm 报错里建议块给出的放行 key (name@commit-url: true)
        match = re.search(r"([A-Za-z0-9_.-]+@https?://\S+?):\s*true", command_output)
        if match:
            key = match.group(1)
        else:
            # 退一步: 用包名 + "fetched from \'<url>\'" 拼出 key
            url_match = re.search(r"fetched from\s+\"([^\"]+)\"", command_output)
            name_match = re.search(r"The git-hosted package\s+\"([^@\"]+)", command_output)
            if url_match and name_match:
                key = "%s@%s" % (name_match.group(1), url_match.group(1))
        if not key:
            return False
        changed = self.set_allow_builds(profile, {key: True})
        if changed:
            self.log("已放行 git 源插件构建脚本 (allowBuilds): %s" % key)
        return changed

    # ---------- profile 编排层 (dsh.profile.bundles) 同步 ----------
    # 背景: dsh plugin 命令内部会在 pnpm 成功 (退出码 0) 后自动把声明 dsh.bundle 的
    # 包写进 dsh.profile.bundles; 但 pnpm 遇到 ERR_PNPM_IGNORED_BUILDS (构建脚本被
    # 忽略的警告) 时以退出码 1 结束, 该 reconcile 会被跳过, 导致"包装上了但没生效"。
    # 这里由启动器兜底: 任何安装/移除/启停操作后都强制把 bundles 与已安装依赖对齐。
    def read_profile_manifest(self, profile=DEFAULT_PROFILE):
        """读取 profile 的 package.json, 不存在或解析失败返回 None"""
        package_json = os.path.join(DSH_HOME_DIR, "profiles", profile, "package.json")
        if not os.path.isfile(package_json):
            return None
        try:
            with open(package_json, "r", encoding="utf-8") as file_handle:
                return json.load(file_handle)
        except Exception as error:
            self.log("读取 profile 配置失败: %s" % error)
            return None

    def write_profile_manifest(self, profile, manifest):
        """写回 profile 的 package.json, 返回是否成功"""
        package_json = os.path.join(DSH_HOME_DIR, "profiles", profile, "package.json")
        try:
            with open(package_json, "w", encoding="utf-8") as file_handle:
                json.dump(manifest, file_handle, ensure_ascii=False, indent=2)
                file_handle.write("\n")
            return True
        except Exception as error:
            self.log("写回 profile 配置失败: %s" % error)
            return False

    def package_declares_bundle(self, package_name, profile=DEFAULT_PROFILE):
        """判断已安装的包是否声明了 dsh.bundle (即会成为 profile 编排层)。
        读取 node_modules 下该包的 package.json 的 dsh.bundle.patch 字段。"""
        module_dir = os.path.join(DSH_HOME_DIR, "profiles", profile,
                                  "node_modules", package_name)
        package_json = os.path.join(module_dir, "package.json")
        if not os.path.isfile(package_json):
            return False
        try:
            with open(package_json, "r", encoding="utf-8") as file_handle:
                manifest = json.load(file_handle)
            bundle = (manifest.get("dsh") or {}).get("bundle") or {}
            return bool(bundle.get("patch"))
        except Exception:
            return False

    def _detect_runtime_profile_core_bundles(self, profile=DEFAULT_PROFILE):
        """主动探测 runtime 里的 profile 级 core bundle, 并按 profile 名筛出需要的组合。

        这是对 REQUIRED_CORE_BUNDLES_BY_PROFILE 硬编码常量的自适应补充:
        - 先扫描 runtime/node_modules/@deepseek-ai/ 下所有有 cordis.patch.yml 的包;
        - 排除 client 侧包 (dsh-client-ui-xxx 等, 它们是 patch 不是 profile 层);
        - 从包的 description 推断它属于哪种 profile (web/headless/sdk/acp/base);
        - 按 profile 名匹配, 返回 [(profile 专用层), base 底座];

        返回 [core bundle 全名 (如 @deepseek-ai/dsh-base), ...], 空列表表示无法探测。
        """
        runtime_core_dir = os.path.join(DSH_DIR, "node_modules", "@deepseek-ai")
        if not os.path.isdir(runtime_core_dir):
            return []

        all_profile_bundles = []  # runtime 里所有 profile 级 core bundle
        for entry_name in os.listdir(runtime_core_dir):
            entry_path = os.path.join(runtime_core_dir, entry_name)
            patch_yml = os.path.join(entry_path, "cordis.patch.yml")
            pkg_json = os.path.join(entry_path, "package.json")
            if not os.path.isdir(entry_path) or not os.path.isfile(patch_yml):
                continue
            # 排除 client 侧包 (dsh-client-ui-xxx 等不是 profile 级)
            if entry_name.startswith("dsh-client-ui-"):
                continue
            # 有些 runtime 包也有 patch.yml 但不是 profile 级, 跳过明显非 profile 的
            # (host-*, gateway 等, 它们是 web-app 内部依赖, 不是独立 profile)
            if any(entry_name.startswith(prefix) for prefix in [
                "dsh-host-", "dsh-api-gateway", "dsh-sdk-minimal",
            ]):
                continue
            # 读 description 判断
            try:
                with open(pkg_json, "r", encoding="utf-8", errors="replace") as fh:
                    manifest = json.load(fh)
                description = (manifest.get("description") or "").lower()
            except Exception:
                description = ""

            # 识别各种 profile 类型
            is_base = "shared dsh core as a profile bundle" in description or "dsh-base" in entry_name
            is_web = "browser-surface" in description or ("web" in entry_name and "app" in entry_name)
            is_headless = "one-shot" in description or "headless" in entry_name
            is_sdk = ("sdk" in description and "minimal" not in description
                      and "sdk" in entry_name and "minimal" not in entry_name)
            is_acp = "acp" in description or "acp" in entry_name

            bundle_type = None
            if is_base:
                bundle_type = "base"
            elif is_web:
                bundle_type = "web"
            elif is_headless:
                bundle_type = "headless"
            elif is_sdk:
                bundle_type = "sdk"
            elif is_acp:
                bundle_type = "acp"
            else:
                continue   # 不认识的包跳过

            all_profile_bundles.append({
                "name": "@deepseek-ai/%s" % entry_name,
                "type": bundle_type,
            })

        if not all_profile_bundles:
            return []

        # 按 profile 名匹配: 所有 profile 都要 base + 对应的 profile 层
        type_to_bundle = {b["type"]: b["name"] for b in all_profile_bundles}
        required = []

        # 1) base 底座 (所有 profile 都要)
        if "base" in type_to_bundle:
            required.append(type_to_bundle["base"])

        # 2) profile 专用层
        profile_lower = profile.lower()
        # 尝试匹配 profile 名
        matched_profile_type = None
        for ptype in ["web", "headless", "sdk", "acp"]:
            if ptype in profile_lower and ptype in type_to_bundle:
                matched_profile_type = ptype
                break
        if matched_profile_type is None:
            # 兜底: 如果只有 base, 就只返回 base
            return required

        # 如果 profile 名匹配, 加专用层
        if matched_profile_type in type_to_bundle:
            required.append(type_to_bundle[matched_profile_type])

        return required

    def _ensure_core_bundles(self, profile=DEFAULT_PROFILE):
        """确保 profile 的 dsh.profile.bundles 包含必需的核心 bundle (幂等)。

        DSH v0.1.2-alpha.3 起框架不再自动注入 core bundles (如 @deepseek-ai/dsh-base,
        @deepseek-ai/dsh-web-app), 必须由 profile 的 bundles 列表显式声明。
        本函数负责:
        1) **先主动探测 runtime** 里的 profile 级 core bundle (自适应, 适合未来版本变化);
           探测失败/返回空 → 再用硬编码常量 REQUIRED_CORE_BUNDLES_BY_PROFILE 兜底。
        2) 检查 runtime 的 node_modules/@deepseek-ai/ 下确实存在这些包 (不存在则跳过,
           不强行写入 —— 避免 dsh-web-app 在 runtime 里缺失时导致 patch 加载失败);
        3) 把缺失的 core bundle 插入 bundles 列表最前端 (core 层是 patch 栈底层,
           必须在所有本地插件之前, 否则本地插件依赖的服务 (如 webServer) 不存在);

        注意: core bundles 只需要在 dsh.profile.bundles 数组里出现即可, 不需要写入
        dependencies —— 它们在 runtime 的 node_modules 里已经装好了 (框架自带),
        pnpm 不需要也不应该尝试安装它们。DSH 框架加载 bundle 时, 直接按名字在
        runtime/@deepseek-ai/ 下找对应的包, 不走 profile 的 node_modules。

        返回 (是否有变更, 完整 bundles 列表)。"""
        manifest = self.read_profile_manifest(profile)
        if manifest is None:
            return False, []

        # 1) 确定需要哪些 core bundles —— 优先主动探测, 失败再硬编码兜底
        required_cores = self._detect_runtime_profile_core_bundles(profile)
        if not required_cores:
            # 兜底: 用硬编码常量
            required_cores = list(REQUIRED_CORE_BUNDLES_BY_PROFILE.get(
                profile, _MINIMUM_CORE_BUNDLES))
            self.log("[core bundle] 主动探测无结果, 用硬编码常量: %s"
                     % ", ".join(required_cores))

        # 2) 检查 runtime 里实际存在哪些 —— 不存在的跳过 (core bundle 在 runtime 里不是普通
        #    依赖, 是框架自带的, 理论上应该全存在, 但万一 runtime 残缺就不要强行写进去)
        runtime_core_dir = os.path.join(DSH_DIR, "node_modules", "@deepseek-ai")
        available_cores = []
        missing_cores_in_runtime = []
        for core_name in required_cores:
            # core 包名格式: @deepseek-ai/dsh-base → 目录名就是 dsh-base
            pkg_dir_name = core_name.split("/", 1)[1] if "/" in core_name else core_name
            pkg_dir = os.path.join(runtime_core_dir, pkg_dir_name)
            if os.path.isdir(pkg_dir):
                available_cores.append(core_name)
            else:
                missing_cores_in_runtime.append(core_name)

        if missing_cores_in_runtime:
            self.log("[警告] core bundle 在 runtime 里找不到, 跳过: %s"
                     % ", ".join(missing_cores_in_runtime))

        if not available_cores:
            return False, []

        # 3) 检查 bundles 列表里缺失哪些 available_cores
        bundles = manifest.setdefault("dsh", {}).setdefault("profile", {}).setdefault("bundles", [])
        bundles_set = set(bundles)
        missing_cores_in_bundles = [c for c in available_cores if c not in bundles_set]

        if not missing_cores_in_bundles:
            return False, list(bundles)

        # 4) 把缺失的 core bundles 插到最前端 (保持 required_cores 里的顺序)
        #    先在 required_cores 里过滤出 bundles 里已有的和缺失的
        existing_core_in_bundles = [c for c in required_cores if c in bundles_set]
        # 找到 bundles 里第一个非 core 的位置 (在这之前插入)
        insert_at = 0
        for existing in existing_core_in_bundles:
            pos = bundles.index(existing)
            insert_at = max(insert_at, pos + 1)
        # 在 insert_at 处插入所有缺失的 cores, 保持它们在 required_cores 里的相对顺序
        # 但要确保 core 整体都在最底层 —— 如果已有 core 在 insert_at 前面, 我们不打乱它们
        for offset, new_core in enumerate(missing_cores_in_bundles):
            bundles.insert(insert_at + offset, new_core)

        self.log("已补 core bundles 到 dsh.profile.bundles: %s"
                 % ", ".join(missing_cores_in_bundles))

        # 注意: 不写 dependencies —— core bundles 在 runtime 里已装好,
        # profile 不需要 (也不应该) 自己 pnpm install 它们

        manifest["dsh"]["profile"]["bundles"] = bundles
        self.write_profile_manifest(profile, manifest)
        return True, list(bundles)

    def _prune_retired_bundles(self, profile=DEFAULT_PROFILE):
        """从 profile 的 dsh.profile.bundles 中移除官方已退役/合并的 bundle (幂等)。

        这些名字由旧版 dsh 写进 profile (例如 agent-team-web-profile 在 0.1.6 后合并进
        agent-team-profile), 新版安装里已不存在, 保留只会让每次启动打印
        "cannot resolve profile bundle ... skipping"。只改 bundles 列表, 不动 dependencies,
        不删除任何文件, 清理失败也不影响后续启动。返回是否发生变更。"""
        manifest = self.read_profile_manifest(profile)
        if manifest is None:
            return False
        bundles = manifest.get("dsh", {}).get("profile", {}).get("bundles")
        if not isinstance(bundles, list):
            return False
        removed_bundles = [name for name in bundles if name in RETIRED_OFFICIAL_BUNDLES]
        if not removed_bundles:
            return False
        manifest["dsh"]["profile"]["bundles"] = [
            name for name in bundles if name not in RETIRED_OFFICIAL_BUNDLES
        ]
        self.write_profile_manifest(profile, manifest)
        self.log("已清理官方已退役的 bundle: %s" % ", ".join(removed_bundles))
        return True

    def reconcile_bundles(self, profile=DEFAULT_PROFILE, removed=None):
        """把 dependencies 中声明 dsh.bundle 且未停用的包同步进 dsh.profile.bundles;
        停用的依赖包从 bundles 移除; removed 中列出的包 (本次移除操作的目标) 强制清除。

        DSH v0.1.2-alpha.3 起, 框架不再自动注入 core bundles (dsh-base / dsh-web-app 等),
        但本函数维护的"移除逻辑"只会移除 dependencies 里声明 bundle 的包 —— core bundle
        不在 dependencies 里, 所以 remove 分支不会碰它们 (符合注释里"永不触碰"的承诺)。
        但"补齐"逻辑只会从 dependencies 里扫描, core bundle 不在其中, 所以丢了也补不回来。
        解决: 开头先调 _ensure_core_bundles 把必需的 core bundle 注入 bundles 列表最前端,
        然后再做常规的本地插件 reconcile。

        返回 (是否有变更, 当前 bundles 列表)。"""
        # 前置: 确保 core bundles 存在 (v0.1.2-alpha.3+ 必需)
        core_changed = False
        try:
            core_changed, _ = self._ensure_core_bundles(profile)
        except Exception as error:
            self.log("[警告] 补 core bundles 失败 (不阻断): %s" % error)

        manifest = self.read_profile_manifest(profile)
        if manifest is None:
            return core_changed, []
        dependencies = manifest.get("dependencies") or {}
        profile_section = manifest.setdefault("dsh", {}).setdefault("profile", {})
        bundles = profile_section.get("bundles") or []
        disabled = set(profile_section.get("disabled") or [])
        removed = set(removed or [])
        changed = False
        # 新增/恢复: 声明 dsh.bundle 且未停用的依赖包
        for package_name in dependencies:
            if package_name in disabled:
                continue
            if package_name not in bundles and self.package_declares_bundle(package_name, profile):
                bundles.append(package_name)
                changed = True
        # 移除: 本次操作明确移除的包; 或仍在依赖中但已停用的包;
        # 或依赖中不再声明 bundle 的包 (更新后丢了声明)。内置 bundle 不在
        # dependencies 里, 不受影响。
        for package_name in list(bundles):
            in_dependencies = package_name in dependencies
            if package_name in removed:
                bundles.remove(package_name)
                changed = True
            elif in_dependencies and package_name in disabled:
                bundles.remove(package_name)
                changed = True
            elif in_dependencies and not self.package_declares_bundle(package_name, profile):
                bundles.remove(package_name)
                changed = True
        profile_section["bundles"] = bundles
        if changed or core_changed:
            self.write_profile_manifest(profile, manifest)
        return (changed or core_changed), list(bundles)

    def get_plugin_state(self, package_name, profile=DEFAULT_PROFILE):
        """返回插件当前状态: enabled / disabled / plain (非 bundle 依赖) / missing"""
        manifest = self.read_profile_manifest(profile)
        if manifest is None or package_name not in (manifest.get("dependencies") or {}):
            return "missing"
        if not self.package_declares_bundle(package_name, profile):
            return "plain"
        bundles = (manifest.get("dsh") or {}).get("profile", {}).get("bundles") or []
        disabled = (manifest.get("dsh") or {}).get("profile", {}).get("disabled") or []
        if package_name in bundles and package_name not in disabled:
            return "enabled"
        return "disabled"

    def set_plugin_enabled(self, package_name, profile=DEFAULT_PROFILE, enabled=True):
        """启用/停用一个已安装的 bundle 插件: 修改 dsh.profile.bundles 与停用列表。
        返回 True 表示成功; False 表示该包不是可启停的 bundle 插件。"""
        manifest = self.read_profile_manifest(profile)
        if manifest is None:
            return False
        if not self.package_declares_bundle(package_name, profile):
            return False
        profile_section = manifest.setdefault("dsh", {}).setdefault("profile", {})
        bundles = profile_section.get("bundles") or []
        disabled = profile_section.get("disabled") or []
        if enabled:
            if package_name in disabled:
                disabled.remove(package_name)
            if package_name not in bundles:
                bundles.append(package_name)
        else:
            if package_name in bundles:
                bundles.remove(package_name)
            if package_name not in disabled:
                disabled.append(package_name)
        profile_section["bundles"] = bundles
        profile_section["disabled"] = disabled
        return self.write_profile_manifest(profile, manifest)

    def install_plugin(self, package_spec, profile=DEFAULT_PROFILE):
        """安装插件到指定 profile (转发给 pnpm add), 失败抛异常。
        安装成功后自动把声明 dsh.bundle 的包同步进 dsh.profile.bundles,
        无需手动编辑 package.json。"""
        arguments = ["add", package_spec]
        mirror, is_auto = self.resolve_mirror()
        if not is_auto:
            arguments.append("--registry=%s"
                             % self._v24_resolve_registry(NPM_REGISTRY[mirror]))
        self.log("开始安装插件: %s (profile: %s) ..." % (package_spec, profile))
        before = self.list_installed_plugins(profile)
        exit_code, _output = self.run_plugin_command(profile, arguments)
        after = self.list_installed_plugins(profile)
        added = [name for name in after if name not in before]
        if exit_code != 0 and not added:
            # pnpm 非 0 且没有任何新依赖写入 -> 真失败
            raise RuntimeError("插件安装失败 (退出码 %s), 请查看上方日志" % exit_code)
        if exit_code != 0 and added:
            # pnpm 因 ERR_PNPM_IGNORED_BUILDS 等警告以非 0 退出, 但包实际已写入依赖
            self.log("pnpm 返回非 0 (可能是构建脚本忽略警告), 但已写入依赖: %s"
                     % ", ".join(added))
        changed, bundles = self.reconcile_bundles(profile)
        self.log("插件安装成功: %s" % package_spec)
        if changed:
            self.log("已自动同步编排层 (dsh.profile.bundles): %s" % ", ".join(bundles))
        return True

    def bundled_plugin_dirs(self):
        """返回程序目录 plugins/ 下所有内置插件目录 (含 package.json 的子目录)。
        内置插件 (dsh-archive-purge / dsh-session-rewind / dsh-file-browser /
        dsh-usage-stats / dsh-session-import) 以源码形式随绿色版一起发布, 需要时用 file: 本地安装。"""
        result = []
        plugins_root = os.path.join(BASE_DIR, "plugins")
        if not os.path.isdir(plugins_root):
            return result
        for entry_name in sorted(os.listdir(plugins_root)):
            entry_path = os.path.join(plugins_root, entry_name)
            if os.path.isfile(os.path.join(entry_path, "package.json")):
                result.append(entry_path)
        return result

    def _installed_plugin_ready(self, profile, package_name):
        """判断一个内置插件是否"真的已装好": node_modules 下存在真实的包目录。

        为什么不能只看 profile 的 dependencies (2026-10-27):
        `list_installed_plugins()` 只读 package.json 的 dependencies, 若用户手工删掉
        `node_modules/<包名>`, 或 pnpm 链接丢失, 旧逻辑会认为"已装 → 跳过安装",
        这台机器上的该插件就永远修不回来 (update_bundled_plugins 也只会记 not_installed)。
        这里额外确认副本存在 (含 package.json), 让 install_bundled_plugins 能自动补装。
        兼容 pnpm 布局: node_modules/<包名> 是符号链接, 先 realpath 再判断。"""
        module_dir = os.path.join(DSH_HOME_DIR, "profiles", profile,
                                  "node_modules", package_name)
        module_dir = os.path.realpath(module_dir)
        return os.path.isfile(os.path.join(module_dir, "package.json"))

    def install_bundled_plugins(self, profile=DEFAULT_PROFILE):
        """把程序目录 plugins/ 下所有内置插件批量装到指定 profile (已装的跳过)。
        返回 (本次新装列表, 已存在跳过列表, 失败列表); 单个失败不中断其余插件。
        安装环境后自动调用 (2026-08-17, 需求: 安装环境最后把所有计划内置插件都装上);
        插件管理窗口的「一键安装内置插件」按钮也复用本方法。

        跳过判定 = dependencies 里有 **且** node_modules 副本存在 (见
        `_installed_plugin_ready`): 清单里有但副本被删/装坏的插件会被自动补装,
        避免"这台机器的插件永远是坏的"。

        若插件 package.json 含 launcher.defaultDisabled=true, 安装成功后自动
        加入 dsh.profile.disabled 列表 (用户可在插件管理界面手动启用)。"""
        installed_now = []
        skipped = []
        failed = []
        already_installed = self.list_installed_plugins(profile)
        for folder in self.bundled_plugin_dirs():
            try:
                with open(os.path.join(folder, "package.json"), "r", encoding="utf-8") as file_handle:
                    manifest = json.load(file_handle)
            except Exception as error:
                failed.append(os.path.basename(folder))
                self.log("[警告] 读取内置插件 %s 的 package.json 失败: %s" % (folder, error))
                continue
            package_name = manifest.get("name") or ""
            if not package_name:
                failed.append(os.path.basename(folder))
                self.log("[警告] 内置插件 %s 缺少 name 字段, 已跳过" % folder)
                continue
            if package_name in already_installed and self._installed_plugin_ready(profile, package_name):
                skipped.append(package_name)
                continue
            if package_name in already_installed:
                # 清单里声明了但副本缺失 (用户手删 node_modules / 链接丢失): 重新装一次
                self.log("[插件] %s 在 package.json 里声明过但 node_modules 副本缺失, 自动补装"
                         % package_name)
            spec = "file:" + folder.replace("\\", "/")
            try:
                self.install_plugin(spec, profile)
                installed_now.append(package_name)
                # 检查插件是否声明了"默认停用"标记
                launcher_section = manifest.get("launcher") or {}
                if launcher_section.get("defaultDisabled"):
                    self.set_plugin_enabled(package_name, profile, enabled=False)
                    self.log("[插件] %s 已安装但按 launcher.defaultDisabled 标记默认停用"
                             % package_name)
            except Exception as error:
                failed.append(package_name)
                self.log("[警告] 内置插件 %s 安装失败: %s" % (package_name, error))
        # 预置社区插件 (presets.json, 2026-11-28 需求: 安装包自带插件市场与社区常用插件)。
        # 接入点选在本方法末尾: 「安装环境」(prepare_all) 与「绿色版更新后自动同步」
        # (run_post_update_bundled_sync) 两条路径都调用本方法, 一处接入两处生效。
        # 预置失败只写日志, 不并入下面的 failed 返回值 —— 避免离线机器每次启动都重试
        # 清单内所有包, 也不改变"内置插件失败"的提示语义。
        try:
            preset_new, _preset_skipped, preset_failed, preset_toggled = \
                self.install_preset_plugins(profile)
            if preset_new:
                self.log("预置插件已安装: %s" % ", ".join(preset_new))
            if preset_toggled:
                self.log("预置插件启用状态已同步: %s" % ", ".join(preset_toggled))
            if preset_failed:
                self.log("[警告] 预置插件安装失败: %s (可重试「安装环境」或手动安装)"
                         % ", ".join(preset_failed))
        except Exception as error:
            self.log("[警告] 预置插件处理异常 (不阻断内置插件安装): %s" % error)
        # 2026-11-30 需求: D版兄弟专属 —— 精简内置插件, 强制停用下列插件。
        # 放在预置同步之后执行, 保证「安装环境」或预置清单再次启用它们时也被纠正。
        try:
            self.enforce_builtin_disabled_plugins(profile)
        except Exception as error:
            self.log("[警告] 内置插件停用处理异常 (不阻断): %s" % error)
        return installed_now, skipped, failed

    # 2026-11-30 需求: D版兄弟专属精简清单 —— 小白用户用不到的四个内置插件。
    BUILTIN_DISABLED_PLUGINS = (
        "dsh-browser-cdp",     # cdp 浏览器
        "dsh-archive-purge",   # 清理归档
        "dsh-ollama",          # ollama 设置
        "dsh-memory",          # 祖宗记忆库
    )

    def enforce_builtin_disabled_plugins(self, profile=DEFAULT_PROFILE):
        """强制把精简清单里的插件移出 bundles 并写入 disabled (幂等, 不删除文件)。

        设计要点: 只改 profile 的启用状态, 不动 dependencies / node_modules,
        用户若想恢复, 在插件管理界面手动启用即可, 不会因缺包而报错。
        返回本次真正改动的包名列表。
        """
        manifest = self.read_profile_manifest(profile)
        if manifest is None:
            return []
        profile_section = manifest.setdefault("dsh", {}).setdefault("profile", {})
        bundles = profile_section.get("bundles") or []
        disabled = profile_section.get("disabled") or []
        changed = []
        for package_name in self.BUILTIN_DISABLED_PLUGINS:
            touched = False
            if package_name in bundles:
                bundles.remove(package_name)
                touched = True
            if package_name not in disabled:
                disabled.append(package_name)
                touched = True
            if touched:
                changed.append(package_name)
        if not changed:
            return []
        profile_section["bundles"] = bundles
        profile_section["disabled"] = disabled
        if self.write_profile_manifest(profile, manifest):
            self.log("[插件] 已按 D版兄弟专属精简清单停用: %s" % ", ".join(changed))
        return changed

    def preset_plugins_path(self):
        """预置插件清单路径: 程序根目录下的 presets.json (随包分发, 可直接编辑)。"""
        return os.path.join(BASE_DIR, "presets.json")

    @staticmethod
    def _preset_spec_package_name(spec):
        """从安装标识推断 npm 包名, 推断不出来时返回 None。

        可识别的写法: dshmarket / @scope/name / dshmarket@1.2.3 / @scope/name@1.2.3。
        无法推断的写法 (装完才知道真实包名): file: / github: / git+ / http(s):/ / link: /
        workspace: —— 调用方改用"安装前后依赖差异"反推。
        """
        text = (spec or "").strip()
        if not text:
            return None
        lowered = text.lower()
        for prefix in ("file:", "github:", "git+", "http://", "https://", "link:",
                       "workspace:", "npm:"):
            if lowered.startswith(prefix):
                return None
        if text.startswith("@"):
            slash = text.find("/")
            if slash < 0:
                return None
            version_at = text.find("@", slash)
            return text if version_at < 0 else text[:version_at]
        version_at = text.find("@")
        return text if version_at <= 0 else text[:version_at]

    def install_preset_plugins(self, profile=DEFAULT_PROFILE):
        """按程序根目录 presets.json 批量预装并启用社区插件 (联网从 npm 拉取)。

        清单格式 (两种都支持):
            {"plugins": [{"name": "dshmarket", "spec": "dshmarket", "enabled": true}, ...]}
            [{"spec": "dshmarket", "enabled": true}, ...]
        spec 是 pnpm add 的安装标识, 省略时用 name; enabled 省略视为 True。

        设计要点:
        1. 幂等: 已装且 node_modules 副本在位就跳过安装; 启用状态已符合就不写配置。
           因此「安装环境」反复执行、版本变化后自动同步, 都不会重复拉包。
        2. 单个插件失败只记日志, 继续处理其余插件, 也不影响内置插件安装流程。
        3. 全部条目处理完统一 reconcile_bundles 一次, 保证新装 bundle 被编排层识别。
        返回 (新装列表, 已装跳过列表, 失败列表, 启用状态变更列表) 供日志/界面汇总。
        """
        installed_now, skipped, failed, toggled = [], [], [], []
        manifest_path = self.preset_plugins_path()
        if not os.path.isfile(manifest_path):
            return installed_now, skipped, failed, toggled
        try:
            with open(manifest_path, "r", encoding="utf-8") as file_handle:
                data = json.load(file_handle)
        except Exception as error:
            self.log("[警告] 读取预置插件清单失败 (%s): %s" % (manifest_path, error))
            return installed_now, skipped, failed, toggled
        items = data.get("plugins") if isinstance(data, dict) else data
        if not isinstance(items, list) or not items:
            self.log("[警告] 预置插件清单为空或格式不正确: %s" % manifest_path)
            return installed_now, skipped, failed, toggled
        # 前置检查: 运行环境未就绪时一次性放弃, 避免逐个插件刷同一句报错
        if self.find_node_exe() is None or \
                not os.path.isfile(os.path.join(DSH_DIR, DSH_BIN_JS)):
            self.log("跳过预置插件安装: 运行环境尚未就绪 (需先完成「安装环境」)")
            return installed_now, skipped, failed, toggled
        known_packages = self.list_installed_plugins(profile)
        self.log("开始处理预置插件清单 (共 %d 个): %s" % (len(items), manifest_path))
        for item in items:
            if isinstance(item, str):
                item = {"spec": item}
            if not isinstance(item, dict):
                self.log("[警告] 预置插件清单条目格式不正确, 已跳过: %r" % (item,))
                continue
            spec = str(item.get("spec") or item.get("name") or "").strip()
            if not spec:
                self.log("[警告] 预置插件清单条目缺少 spec/name, 已跳过")
                continue
            want_enabled = item.get("enabled", True)
            want_enabled = True if want_enabled is None else bool(want_enabled)
            package_name = self._preset_spec_package_name(spec)
            # 1) 安装: 已装且副本在位 -> 跳过; 否则 pnpm add (失败只记日志)
            if package_name and package_name in known_packages and \
                    self._installed_plugin_ready(profile, package_name):
                skipped.append(package_name)
                self.log("[预置插件] %s 已安装, 跳过安装" % package_name)
            else:
                before_packages = set(known_packages)
                try:
                    self.install_plugin(spec, profile)
                except Exception as error:
                    failed.append(package_name or spec)
                    self.log("[警告] 预置插件 %s 安装失败 (不中断其余插件): %s"
                             % (spec, error))
                    continue
                known_packages = self.list_installed_plugins(profile)
                if package_name is None:
                    added = [name for name in known_packages
                             if name not in before_packages]
                    package_name = added[0] if added else None
                installed_now.append(package_name or spec)
            # 2) 启用状态: 与清单 enabled 不一致才写 (避免无谓改 package.json)
            if not package_name:
                self.log("[预置插件] %s 已安装但无法确定包名, 跳过启用设置" % spec)
                continue
            try:
                current_state = self.get_plugin_state(package_name, profile)
                if current_state == "missing":
                    self.log("[警告] 预置插件 %s 安装后未出现在依赖清单中, 跳过启用设置"
                             % package_name)
                    continue
                if current_state == "plain":
                    self.log("[提示] 预置插件 %s 未声明 dsh.bundle, 无需设置启用状态"
                             % package_name)
                    continue
                if (want_enabled and current_state == "enabled") or \
                        (not want_enabled and current_state == "disabled"):
                    continue
                if self.set_plugin_enabled(package_name, profile, enabled=want_enabled):
                    toggled.append("%s(%s)" % (package_name,
                                               "启用" if want_enabled else "停用"))
                    self.log("[预置插件] %s 已%s" % (package_name,
                                                    "启用" if want_enabled else "停用"))
                else:
                    self.log("[警告] 预置插件 %s 启用状态设置失败" % package_name)
            except Exception as error:
                self.log("[警告] 预置插件 %s 启用状态处理失败: %s"
                         % (package_name, error))
        # 3) 统一同步编排层一次: 新装的 bundle 插件要进 dsh.profile.bundles
        try:
            self.reconcile_bundles(profile)
        except Exception as error:
            self.log("[警告] 预置插件安装后同步编排层失败 (不阻断): %s" % error)
        return installed_now, skipped, failed, toggled

    def _plugin_tree_hashes(self, root):
        """收集目录内所有文件的相对路径 -> MD5, 返回 {相对路径: md5}。
        用于对比内置插件源码与 profile 内已安装副本是否一致。"""
        result = {}
        if not os.path.isdir(root):
            return result
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            for name in sorted(filenames):
                full_path = os.path.join(dirpath, name)
                relative = os.path.relpath(full_path, root)
                try:
                    with open(full_path, "rb") as file_handle:
                        result[relative] = hashlib.md5(file_handle.read()).hexdigest()
                except OSError:
                    result[relative] = "<unreadable>"
        return result

    def _load_plugin_manifest_file(self, plugin_dir):
        """读取某个插件目录下的 package.json, 失败返回 None (给清单比较用)"""
        manifest_path = os.path.join(plugin_dir, "package.json")
        try:
            with open(manifest_path, "r", encoding="utf-8") as file_handle:
                return json.load(file_handle)
        except (OSError, ValueError):
            return None

    def _plugin_manifests_match_after_core_sync(self, source_dir, installed_dir,
                                                host_version_map=None):
        """判断源码与已装副本的 package.json 是否"只在核心依赖版本上有差别"。

        背景 (2026-10-27 实测): 自愈流程 `_heal_profile_dependencies()` 会把本地插件
        package.json 里 `@deepseek-ai/*` 的核心依赖改写成宿主已装版本 (如 rc.3 → rc.4),
        而 `plugins/` 里随包分发的是发版时的旧版本号。若按原始哈希比对, 这两个文件会
        永远"不一致" → 每次同步都报"已更新", 还会把宿主版本改回旧版并反复重写文件。
        这里把两侧的核心依赖都归一化到宿主版本后再比较: 只有其它字段真的变了才算不同。
        host_version_map 可由调用方传入 (批量同步时只扫一次核心版本, 省重复扫盘)。
        返回 True 表示"除核心依赖版本外完全一致, 可视为同一份清单"。"""
        source_manifest = self._load_plugin_manifest_file(source_dir)
        installed_manifest = self._load_plugin_manifest_file(installed_dir)
        if source_manifest is None or installed_manifest is None:
            return False
        if host_version_map is None:
            host_version_map = self._host_core_versions()
        self._sync_manifest_core_deps(source_manifest, host_version_map, "", quiet=True)
        self._sync_manifest_core_deps(installed_manifest, host_version_map, "", quiet=True)
        # peerDependencies 已不再同步版本 (见 _sync_manifest_core_deps 的说明), 这里把
        # 两侧 peer 的版本写法统一成 "*" 再比较: 只关心"声明了哪些 peer", 不关心写的是
        # "*" 还是历史遗留的宿主精确版本, 避免每次同步都误判"有新版本"。
        for side_manifest in (source_manifest, installed_manifest):
            peer_dependencies = side_manifest.get("peerDependencies")
            if isinstance(peer_dependencies, dict):
                side_manifest["peerDependencies"] = {name: "*" for name in peer_dependencies}
        return source_manifest == installed_manifest

    def _normalize_installed_plugin_manifest(self, installed_dir, host_version_map=None):
        """把已装副本 package.json 的核心依赖重新对齐到宿主已装版本。

        镜像源码后必须调用: 随包源码里的核心依赖版本可能低于宿主 (发版时钉的旧版),
        直接留在已装副本里会让"自愈"成果被覆盖, 还会让下次比对永远不一致。
        返回是否发生了改动。"""
        manifest = self._load_plugin_manifest_file(installed_dir)
        if manifest is None:
            return False
        if host_version_map is None:
            host_version_map = self._host_core_versions()
        plugin_label = "已装插件 %s" % os.path.basename(os.path.normpath(installed_dir))
        if not self._sync_manifest_core_deps(manifest, host_version_map, plugin_label):
            return False
        manifest_path = os.path.join(installed_dir, "package.json")
        try:
            with open(manifest_path, "w", encoding="utf-8") as file_handle:
                json.dump(manifest, file_handle, ensure_ascii=False, indent=2)
                file_handle.write("\n")
        except OSError as error:
            self.log("[警告] 写回 %s 的 package.json 失败: %s" % (plugin_label, error))
            return False
        return True

    def update_bundled_plugins(self, profile=DEFAULT_PROFILE, package_names=None):
        """把已安装的内置插件一键更新为程序目录 plugins/ 的最新源码 (重装最新版)。

        背景: install_bundled_plugins() 对已安装的插件直接跳过, 而 profile 的
        node_modules 里是 file: 依赖的独立拷贝 (nodeLinker=hoisted, 并非指向
        plugins/ 源码的链接), 因此内置插件源码更新后, 已装副本不会自动同步 ——
        导致"别的电脑更新了插件, 这台机器还是旧版"(如用量统计的余额功能)。
        本方法逐文件对比源码与已装副本的哈希, 不一致时把源码镜像进已装副本
        (只写变化的文件, 避免重写被服务占用的未变化文件; 源码中已删除的陈旧
        文件一并清理), 实现一键同步最新版。

        package_names: 仅更新指定插件 (None = 更新全部已安装的内置插件)。

        返回 (updated, up_to_date, not_installed, failed):
          updated        已更新插件名列表
          up_to_date     已是最新、无需更新的插件名列表
          not_installed  未安装(或不在 node_modules)的内置插件名列表
          failed         [(插件名, 失败原因), ...]
        """
        updated, up_to_date, not_installed, failed = [], [], [], []
        installed = self.list_installed_plugins(profile)
        want = set(package_names or [])
        # 核心版本表整轮只扫一次 (每个插件比清单都要用, 重复扫盘没必要)
        host_version_map = self._host_core_versions()
        for folder in self.bundled_plugin_dirs():
            try:
                with open(os.path.join(folder, "package.json"), "r",
                          encoding="utf-8") as file_handle:
                    manifest = json.load(file_handle)
            except Exception as error:
                failed.append((os.path.basename(folder),
                               "读取 package.json 失败: %s" % error))
                continue
            package_name = manifest.get("name") or ""
            if not package_name:
                failed.append((os.path.basename(folder), "package.json 缺少 name 字段"))
                continue
            if want and package_name not in want:
                continue
            if package_name not in installed:
                not_installed.append(package_name)
                continue
            module_dir = os.path.join(DSH_HOME_DIR, "profiles", profile,
                                      "node_modules", package_name)
            module_dir = os.path.realpath(module_dir)  # 兼容符号链接布局, 写到真实目录
            if not os.path.isdir(module_dir):
                not_installed.append(package_name)
                continue
            try:
                source_hashes = self._plugin_tree_hashes(folder)
                installed_hashes = self._plugin_tree_hashes(module_dir)
                # package.json 的 @deepseek-ai/* 核心依赖版本会被自愈流程改成宿主版本,
                # 与随包源码天然不同; 这种"只差核心依赖版本"的差异不算源码更新,
                # 否则每次同步都报"已更新"还会把宿主版本改回旧版 (2026-10-27 实测)。
                if self._plugin_manifests_match_after_core_sync(folder, module_dir,
                                                               host_version_map):
                    source_hashes.pop("package.json", None)
                    installed_hashes.pop("package.json", None)
                if source_hashes == installed_hashes:
                    up_to_date.append(package_name)
                    continue
                # 镜像源码 -> 已装副本: 只写内容变化的文件 + 删除源码中已不存在的陈旧文件
                source_files = set(source_hashes.keys())
                installed_files = set(installed_hashes.keys())
                errors = []
                copied_manifest = False
                for relative in sorted(source_files):
                    if installed_hashes.get(relative) == source_hashes[relative]:
                        continue  # 内容一致, 不重写 (避免触碰被服务占用的未变化文件)
                    src_path = os.path.join(folder, relative)
                    dst_path = os.path.join(module_dir, relative)
                    try:
                        os.makedirs(os.path.dirname(dst_path), exist_ok=True)
                        shutil.copy2(src_path, dst_path)
                        if relative == "package.json":
                            copied_manifest = True
                    except OSError as error:
                        errors.append("%s: %s" % (relative, error))
                for relative in sorted(installed_files - source_files):
                    stale_path = os.path.join(module_dir, relative)
                    try:
                        if os.path.isfile(stale_path):
                            os.remove(stale_path)
                    except OSError as error:
                        errors.append("删除陈旧文件 %s: %s" % (relative, error))
                # 刚镜像过去的 package.json 里可能钉着发版时的旧核心版本, 立刻对齐回宿主版本
                if copied_manifest and self._normalize_installed_plugin_manifest(
                        module_dir, host_version_map):
                    self.log("已把内置插件 %s 的核心依赖重新对齐到宿主版本" % package_name)
                if errors:
                    failed.append((package_name, "; ".join(errors[:5])))
                    self.log("[警告] 内置插件 %s 更新不完整: %s"
                             % (package_name, "; ".join(errors)))
                else:
                    updated.append(package_name)
                    self.log("已把内置插件 %s 更新为 plugins/%s 最新源码"
                             % (package_name, package_name))
            except Exception as error:
                failed.append((package_name, str(error)))
                self.log("[警告] 内置插件 %s 更新失败: %s" % (package_name, error))
        return updated, up_to_date, not_installed, failed

    def mark_bundled_plugin_sync_pending(self):
        """写入"绿色版更新后需同步一次内置插件"标记 (由 run_post_update_bundled_sync 消费)。

        绿色版更新流程: 启动器写标记 -> 退出 -> 独立更新程序覆盖 -> 重启。
        标记放在 runtime/ 下 (更新程序不替换 runtime/), 重启后新启动器检测到
        标记即自动同步一次内置插件 (先补装新增的, 再把已装副本更新为最新源码)。

        2026-10-27 起标记只是触发条件之一: 另有 runtime/last_run_version.txt 记录
        上次同步成功的本体版本号, 版本号变化同样会触发同步 (覆盖手动解压覆盖更新的
        情形, 那种更新没有标记)。两者都在同步成功后才清除/写入。"""
        try:
            with open(os.path.join(RUNTIME_DIR, "pending_bundled_plugin_check"),
                      "w", encoding="utf-8") as file_handle:
                file_handle.write("green-update")
        except OSError:
            pass

    def read_last_run_version(self):
        """读取上次启动时记录的绿色版本体版本号 (缺失/损坏/未写过一律返回空串)。

        用途: 检测"用户更新了绿色版本体"这一事件, 作为内置插件自动同步的触发条件
        (见 bundled_sync_pending)。空串表示"本机还没有成功同步过任何一次"。"""
        try:
            with open(LAST_RUN_VERSION_FILE, "r", encoding="utf-8") as file_handle:
                return (file_handle.read() or "").strip()
        except OSError:
            return ""

    def write_last_run_version(self):
        """记录本次启动的本体版本号 (只在同步成功后才写, 失败留待下次启动重试)"""
        try:
            os.makedirs(RUNTIME_DIR, exist_ok=True)
            with open(LAST_RUN_VERSION_FILE, "w", encoding="utf-8") as file_handle:
                file_handle.write(GREEN_VERSION)
        except OSError as error:
            self.log("[警告] 记录绿色版版本号失败: %s" % error)

    def plugins_source_fingerprint(self):
        """计算 plugins/ 下全部内置插件源码的指纹 (相对路径 + 文件内容 MD5)。

        用途: 本体版本号没变、但插件源码被改动时, 也能发现"已装副本落后于源码"。
        返回 32 位十六进制字符串; 一个内置插件都没有时返回空串 (调用方按"不比对"处理)。
        13 个插件合计约 1MB, 启动时读一遍耗时可忽略; 内容哈希不受复制/改时间戳影响,
        比单看文件大小或修改时间更确定。"""
        digest = hashlib.md5()
        has_file = False
        for folder in self.bundled_plugin_dirs():
            for dirpath, dirnames, filenames in os.walk(folder):
                dirnames.sort()   # 固定遍历顺序, 保证同一份源码每次算出同一个指纹
                for name in sorted(filenames):
                    full_path = os.path.join(dirpath, name)
                    relative = os.path.relpath(full_path, BASE_DIR)
                    try:
                        with open(full_path, "rb") as file_handle:
                            body = file_handle.read()
                    except OSError:
                        body = b"<unreadable>"
                    digest.update(relative.encode("utf-8"))
                    digest.update(hashlib.md5(body).hexdigest().encode("utf-8"))
                    has_file = True
        if not has_file:
            return ""
        return digest.hexdigest()

    def read_plugins_source_fingerprint(self):
        """读取上次成功同步时记录的插件源码指纹 (缺失/损坏返回空串)。"""
        try:
            with open(PLUGIN_SOURCE_FINGERPRINT_FILE, "r", encoding="utf-8") as file_handle:
                return (file_handle.read() or "").strip()
        except OSError:
            return ""

    def write_plugins_source_fingerprint(self):
        """记录本次同步时的插件源码指纹 (只在同步成功后写)。"""
        try:
            os.makedirs(RUNTIME_DIR, exist_ok=True)
            with open(PLUGIN_SOURCE_FINGERPRINT_FILE, "w", encoding="utf-8") as file_handle:
                file_handle.write(self.plugins_source_fingerprint())
        except OSError as error:
            self.log("[警告] 记录内置插件源码指纹失败: %s" % error)

    def clear_bundled_sync_marker(self):
        """删除"绿色版更新后需同步"标记 (同步成功后才删, 失败保留以便下次重试)"""
        marker = os.path.join(RUNTIME_DIR, "pending_bundled_plugin_check")
        try:
            if os.path.isfile(marker):
                os.remove(marker)
        except OSError:
            pass

    def bundled_sync_pending(self):
        """判断本次启动是否需要自动同步一次内置插件, 返回 (是否需要, 上次记录版本号)。

        两个触发条件, 任一成立即需要:
          1) runtime/pending_bundled_plugin_check 标记存在 —— 走启动器内更新流程
             (更新前 mark_bundled_plugin_sync_pending() 写入, 更新程序保留 runtime/)。
          2) 上次启动记录的版本号与当前 GREEN_VERSION 不同 (没记录过也算不同) ——
             用户用其它方式换了本体 (手动解压覆盖 zip / 直接替换程序文件), 这类更新
             没有标记, 只能靠版本号发现。
        条件 2 是 2026-10-27 补上的: 此前只有标记一条路, 手动覆盖更新的用户永远不会
        触发自动同步, 表现为"更新完内置插件还是旧版, 也没有任何提示"。没记录过版本号
        也按"需要同步"处理, 使刚升级到本版本的机器立刻补一次同步 (同步完才写版本号)。
        条件 3 是 2026-11-06 补上的: 本体版本号不变、只改了 plugins/ 里某个插件的源码时,
        前两条都不成立 -> 已装副本永远不更新, 桌面端一直跑旧插件 (本次"观星插件改动
        不生效"就是这一类)。改为比对 plugins/ 源码指纹, 有差异就同步一次。"""
        marker = os.path.join(RUNTIME_DIR, "pending_bundled_plugin_check")
        previous_version = self.read_last_run_version()
        version_changed = previous_version != GREEN_VERSION
        source_fingerprint = self.plugins_source_fingerprint()
        recorded_fingerprint = self.read_plugins_source_fingerprint()
        fingerprint_changed = bool(source_fingerprint) and (source_fingerprint != recorded_fingerprint)
        return (os.path.isfile(marker) or version_changed or fingerprint_changed), previous_version

    def run_post_update_bundled_sync(self):
        """启动时自动同步一次内置插件 (幂等: 无标记且版本未变直接返回 None)。

        执行顺序: 先装"新增的内置插件"(以前版本没有、老用户机器上不存在的)
        → 再更新"已装但源码变了的"(老插件新源码同步). 两个阶段都有独立日志。
        GUI 启动与 --start 无界面启动都会调用, 保证更新后首次启动即完成同步。
        仅在两阶段都无失败时记录版本号并清除标记; 失败则保留, 下次启动自动重试。

        返回摘要字典 {new, updated, up_to_date, failed, previous} 供 GUI 弹提示;
        本函数不弹窗 (GUI 线程安全由调用方负责)。"""
        pending, previous_version = self.bundled_sync_pending()
        if not pending:
            return None
        newly_installed, updated, up_to_date, failed = [], [], [], []
        try:
            # 阶段 1: 装新增的内置插件 (以前版本没有, 老用户机器上不存在的)。
            newly_installed, _skipped, install_failed = self.install_bundled_plugins()
            # 阶段 2: 更新已装但源码变了的。
            updated, up_to_date, _not_installed, update_failed = self.update_bundled_plugins()
            failed = list(install_failed) + [name for (name, _reason) in update_failed]
            summary = []
            if newly_installed:
                summary.append("新装 %d 个: %s" % (len(newly_installed), ", ".join(newly_installed)))
            if updated:
                summary.append("更新 %d 个: %s" % (len(updated), ", ".join(updated)))
            if up_to_date:
                summary.append("其余 %d 个已是最新" % len(up_to_date))
            if failed:
                summary.append("失败: %s" % "; ".join(failed))
            if previous_version and previous_version != GREEN_VERSION:
                self.log("检测到绿色版本体版本变化 (%s → %s), 自动同步内置插件 → %s"
                         % (previous_version, GREEN_VERSION,
                            "；".join(summary) if summary else "(无可同步)"))
            elif previous_version == "":
                # 本机第一次做这项同步 (还没有版本记录): 日志里区分开, 便于排查
                self.log("首次检查内置插件 → "
                         + ("；".join(summary) if summary else "(无可同步)"))
            else:
                self.log("绿色版更新完成, 自动同步内置插件 → "
                         + ("；".join(summary) if summary else "(无可同步)"))
            if failed:
                self.log("[警告] 内置插件同步未全部完成, 保留待同步标记, 下次启动自动重试; "
                         "也可以打开「插件管理」点「一键安装内置插件」手动重试")
            else:
                self.write_last_run_version()
                self.write_plugins_source_fingerprint()
                self.clear_bundled_sync_marker()
        except Exception as error:
            failed = ["%s" % error]
            self.log("[警告] 绿色版更新后的内置插件自动同步失败: %s" % error)
        return {
            "new": newly_installed,
            "updated": updated,
            "up_to_date": up_to_date,
            "failed": failed,
            "previous": previous_version,
        }

    def remove_plugin(self, package_name, profile=DEFAULT_PROFILE):
        """从指定 profile 移除插件 (转发给 pnpm remove), 失败抛异常。
        移除后同步编排层, 把已卸载的包从 dsh.profile.bundles 清掉。"""
        self.log("开始移除插件: %s (profile: %s) ..." % (package_name, profile))
        exit_code, _output = self.run_plugin_command(profile, ["remove", package_name])
        if exit_code != 0:
            raise RuntimeError("插件移除失败 (退出码 %s), 请查看上方日志" % exit_code)
        changed, bundles = self.reconcile_bundles(profile, removed=[package_name])
        self.log("插件移除成功: %s" % package_name)
        if changed:
            self.log("已同步编排层 (dsh.profile.bundles): %s" % ", ".join(bundles))
        return True

    def list_installed_plugins(self, profile=DEFAULT_PROFILE):
        """读取 profile 的 package.json, 返回已安装插件字典 {包名: 版本}
        注意: 这是 dsh plugin 命令实际维护的插件清单 (dependencies 字段)"""
        package_json = os.path.join(DSH_HOME_DIR, "profiles", profile, "package.json")
        dependencies = {}
        if os.path.isfile(package_json):
            try:
                with open(package_json, "r", encoding="utf-8") as file_handle:
                    manifest = json.load(file_handle)
                dependencies = manifest.get("dependencies") or {}
            except Exception as error:
                self.log("读取 profile 插件清单失败: %s" % error)
        return dependencies

    def _query_npm_package_latest(self, package_name):
        """查单个 npm 包的 latest 版本 + 发布时间 (一次 HTTP GET, 并发安全)。
        返回 dict: {latest: str|None, published_at: str|None, known: bool}
        known=False 表示该包不在 npm registry (404), 通常是内置插件 / git 源 / 私有源。"""
        mirror, _is_auto = self.resolve_mirror()
        registry_root = NPM_REGISTRY.get(mirror) or NPM_REGISTRY["official"]
        url = "%s/%s" % (registry_root, package_name)
        fallback_url = (NPM_REGISTRY["official"] + "/" + package_name) \
            if mirror != "official" else None
        last_error = None
        for try_url in (url, fallback_url):
            if not try_url:
                continue
            try:
                request = urllib.request.Request(
                    try_url,
                    headers={"User-Agent": "DSH-Launcher/%s" % GREEN_VERSION})
                with urllib.request.urlopen(request, timeout=15) as response:
                    data = json.loads(response.read().decode("utf-8"))
                latest = (data.get("dist-tags") or {}).get("latest")
                time_map = data.get("time") or {}
                published_iso = time_map.get(latest, "") if latest else ""
                published_at = published_iso.replace("T", " ")[:16] if published_iso else ""
                return {"latest": latest, "published_at": published_at, "known": True}
            except urllib.error.HTTPError as error:
                # 404 = 该包不在 npm (内置插件 / git 源), 明确 known=False, 不重试
                if error.code == 404:
                    return {"latest": None, "published_at": None, "known": False}
                last_error = error
            except Exception as error:
                last_error = error
        self.log("npm registry 查询 %s 失败: %s" % (package_name, last_error))
        return {"latest": None, "published_at": None, "known": False}

    def check_plugin_updates(self, profile=DEFAULT_PROFILE, package_names=None):
        """检查已安装插件的 npm registry 是否有更新版本 (自动过滤内置插件)。

        内置插件 (程序目录 plugins/<name> 下有源码) 随绿色版一起更新,
        不走 npm registry —— 本函数用 bundled_plugin_dirs() 自动排除它们,
        只查 profile 里用户自己装的第三方插件。

        返回 list[dict], 每项: {name, installed, latest, published_at, has_update, known}
        known=False 表示该包不在 npm registry (第三方但 git 源/私有), has_update 一律 False。
        package_names=None 时查所有已安装第三方插件; 否则只查指定子集 (自动过滤内置)。
        用 ThreadPool 并发查询, 10+ 个插件通常 2-3 秒完成。"""
        installed = self.list_installed_plugins(profile)
        if not installed:
            return []
        # 取内置插件包名集合, 自动排除 (内置随绿色版走, 不走 npm update)
        bundled_dirs = self.bundled_plugin_dirs()
        bundled_names = {os.path.basename(folder) for folder in bundled_dirs}
        if package_names:
            # 调用方指定了子集, 也过滤掉内置
            names = [n for n in package_names if n not in bundled_names and n in installed]
        else:
            names = sorted(n for n in installed.keys() if n not in bundled_names)
        if not names:
            self.log("插件更新检查跳过: 全部是内置插件")
            return []

        def _query_one(name):
            result = self._query_npm_package_latest(name)
            current = installed.get(name, "")
            has_update = False
            if result["known"] and result["latest"] and current \
                    and self._green_version_tuple(result["latest"]) \
                    > self._green_version_tuple(current):
                has_update = True
            return {
                "name": name,
                "installed": current,
                "latest": result["latest"],
                "published_at": result["published_at"],
                "has_update": has_update,
                "known": result["known"],
            }

        results = []
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            for item in pool.map(_query_one, names):
                results.append(item)
        update_count = sum(1 for r in results if r["has_update"])
        self.log("插件更新检查完成: %d 个第三方包, %d 有更新" % (len(results), update_count))
        return results

    def update_plugins(self, package_names, profile=DEFAULT_PROFILE):
        """批量更新指定插件 (自动过滤内置)。逐包执行 dsh plugin add @<包>@latest,
        失败不阻断其他。返回 (成功列表, 失败列表)。"""
        bundled_dirs = self.bundled_plugin_dirs()
        bundled_names = {os.path.basename(folder) for folder in bundled_dirs}
        # 自动跳过内置 (内置靠 update_bundled_plugins 走)
        names = [n for n in package_names if n not in bundled_names]
        if not names:
            self.log("update_plugins: 全部是内置插件, 跳过")
            return [], []

        succeeded = []
        failed = []
        for package_name in package_names:
            self.log("更新插件: %s → latest ..." % package_name)
            try:
                exit_code, output = self.run_plugin_command(
                    profile, ["add", "%s@latest" % package_name])
                if exit_code != 0:
                    failed.append((package_name, "退出码 %d: %s" % (exit_code, output[-300:])))
                else:
                    succeeded.append(package_name)
                    self.log("插件更新成功: %s" % package_name)
            except Exception as error:
                failed.append((package_name, str(error)))
                self.log("插件更新异常 %s: %s" % (package_name, error))
        return succeeded, failed

    def classify_installed_plugin_compat(self, package_name, host_versions, profile=DEFAULT_PROFILE):
        """读取已安装插件在本地产物里的 package.json, best-effort 判定其与当前核心的兼容状态。
        纯本地读取、无网络; 返回 _classify_core_compat 的 result dict (status/detail)。
        作用域包 @deepseek-ai/... 的产物在 node_modules/@deepseek-ai/<子名>/package.json,
        其余在 node_modules/<包名>/package.json; 找不到产物或读取失败视为 unknown (2026-09-10)。"""
        # 作用域包 @scope/name 的目录形态是 node_modules/@scope/name
        manifest_path = os.path.join(
            DSH_HOME_DIR, "profiles", profile, "node_modules", *(package_name.split("/")))
        manifest_path = os.path.join(manifest_path, "package.json")
        manifest = None
        if os.path.isfile(manifest_path):
            try:
                with open(manifest_path, "r", encoding="utf-8") as file_handle:
                    manifest = json.load(file_handle)
            except Exception as error:
                self.log("读取已安装插件产物 manifest 失败 (%s): %s" % (package_name, error))
        return _classify_core_compat(manifest, host_versions)

    @staticmethod
    def _is_dsh_plugin_package(package):
        """判断一个 npm 包是否像可安装的 dsh 插件 (过滤无关的普通 npm 包)
        判断依据: 包名 / 关键词 / 描述 任一命中 dsh 相关特征"""
        name = (package.get("name") or "").lower()
        keywords = " ".join(package.get("keywords") or []).lower()
        description = (package.get("description") or "").lower()
        if "dsh" in name:
            return True
        if "dsh" in keywords or "dsh-plugin" in keywords or "deepseek-harness" in keywords:
            return True
        if "dsh" in description or "deepseek harness" in description \
                or "deepseek-harness" in description:
            return True
        return False

    def search_npm_plugins(self, keyword, size=100):
        """通过 npm 注册表 (国内镜像优先) 搜索 dsh 插件, 返回列表
        结果只保留与 dsh 相关的包 (见 _is_dsh_plugin_package), 每项:
        {name, version, description, url, source='npm'}; 搜索失败抛异常"""
        mirror, is_auto = self.resolve_mirror()
        # auto 模式同样国内优先 (官方 registry 在国内访问很慢)
        registry = NPM_REGISTRY["cn"] if mirror == "cn" or is_auto else NPM_REGISTRY["official"]
        encoded_keyword = urllib.parse.quote(keyword)
        url = "%s/-/v1/search?text=%s&size=%d" % (registry, encoded_keyword, size)
        self.log("正在搜索插件: %s" % url)
        request = urllib.request.Request(url, headers={"User-Agent": "DSH-Launcher/1.0"})
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.load(response)
        plugins = []
        for item in payload.get("objects", []):
            package = item.get("package", {})
            if not self._is_dsh_plugin_package(package):
                continue
            # 排除 DeepSeek 官方自带/内置插件: 它们都是 @deepseek-ai/* 作用域,
            # 不该作为"可搜索的第三方插件"列出来 (2026-09-10)
            package_name = package.get("name", "")
            if package_name.startswith("@deepseek-ai/"):
                continue
            plugins.append({
                "name": package_name,
                "version": package.get("version", ""),
                "description": (package.get("description") or "").strip(),
                "url": package.get("links", {}).get("npm", ""),
                "source": "npm",
            })
        self.log("搜索到 %d 个相关结果" % len(plugins))
        return plugins

    def fetch_github_topic_plugins(self, topic="dsh-plugin"):
        """抓取 GitHub 官方话题页第一页热门仓库 (按星标排序, 约 20 个), 返回列表
        每项: {name(owner/repo), version='GitHub', description, url, source='github'}
        页面结构变化或网络失败时抛异常"""
        url = "https://github.com/topics/%s" % topic
        self.log("正在抓取 GitHub 官方话题页: %s" % url)
        ssl_context = ssl.create_default_context()
        request = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        with urllib.request.urlopen(request, context=ssl_context, timeout=30) as response:
            html = response.read().decode("utf-8", "ignore")
        # 仓库条目链接形如 href="/owner/repo" 且 class 含 "Link text-bold wb-break-word"
        pattern = re.compile(
            r'href="/([^"/]+/[^"/]+)"[^>]*class="Link text-bold wb-break-word">([^<]+)</a>')
        plugins = []
        seen = set()
        for owner_repo, repo_name in pattern.findall(html):
            if owner_repo in seen:
                continue
            seen.add(owner_repo)
            plugins.append({
                "name": owner_repo,                       # 形如 owner/repo
                "version": "GitHub",
                "description": repo_name,
                "url": "https://github.com/%s" % owner_repo,
                "source": "github",
            })
        self.log("GitHub 官方话题页抓到 %d 个热门仓库" % len(plugins))
        return plugins

    def fetch_plugin_manifest(self, package_name):
        """抓取 npm 插件 @latest 的 manifest (dependencies/peerDependencies/version)。
        走当前镜像源 (与安装一致); 失败返回 None。供 npm 搜索结果兼容判定用 (2026-09-10)。"""
        mirror, _is_auto = self.resolve_mirror()
        registry_root = NPM_REGISTRY[mirror]
        # 作用域包 @xxx/yyy 里的 @ 必须保留原样: quote 默认会把 @ 编成 %40,
        # npmmirror 等镜像对 /%40xxx/yyy/latest 返回 404, 导致 scoped 插件拉不到
        # manifest (2026-09-10 实测)。safe="@/" 让 @ 与 / 都不编码。
        url = "%s/%s/latest" % (registry_root, urllib.parse.quote(package_name, safe="@/"))
        try:
            ssl_context = ssl.create_default_context()
            request = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
            with urllib.request.urlopen(request, context=ssl_context, timeout=8) as response:
                data = json.load(response)
            return data if isinstance(data, dict) else None
        except Exception as error:
            self.log("拉取插件 manifest 失败 (%s): %s" % (package_name, error))
            return None

    def enrich_npm_plugins(self, plugins, max_check=30):
        """为 **npm 源** 插件列表补齐"核心兼容状态" (2026-09-10, 用于搜索)。
        兼容判定需逐项额外抓 manifest (网络), 很难一次覆盖上百条, 故只实测前 max_check 个;
        其余(超量未测)与实测失败(拉取不到 manifest)统一标注"不明", 不再留空版本号。
        return 新的列表 (每项复制一份, 不改入参)。"""
        host_versions = self._host_core_versions()
        enriched = []
        checked = 0
        status_label = {
            "ok": i18n.t('plugin.compat_ok'),
            "warn": i18n.t('plugin.compat_warn'),
            "no_core_dep": i18n.t('plugin.compat_nocore'),
            "unknown": i18n.t('plugin.compat_unknown'),
        }
        for plugin in plugins:
            item = dict(plugin)
            if item.get("source") == "npm":
                status_key = "unknown"
                detail = ""
                if checked < max_check:
                    checked += 1
                    manifest = self.fetch_plugin_manifest(item["name"])
                    if manifest is not None:
                        result = _classify_core_compat(manifest, host_versions)
                        status_key = result["status"]
                        detail = result.get("detail", "")
                base_version = str(item.get("version") or "").lstrip("v")
                version_text = ("v%s" % base_version) if base_version else "latest"
                item["version"] = "%s [%s]" % (
                    version_text, status_label.get(status_key, status_label["unknown"]))
                if detail:
                    item["_compat_detail"] = detail
            enriched.append(item)
        return enriched

    def seed_default_workspace(self):
        """把自动解析出的安全默认工作区预置为 dsh 工作区 (绿色便携, 不写死)。

        背景: dsh 的 Windows ACL 沙箱要求临时根目录(runtime/tmp)不能位于
        会话工作区内部。若工作区是程序根目录, runtime/tmp 落在其内部, 所有
        shell 工具会报: "Windows ACL temp root must be outside the workspace"。
        解决: 不写死路径, 由 resolve_default_workspace() 自动判定——临时目录
        与程序根目录冲突时才预置程序目录内的 workspace 子目录, 不冲突时默认
        工作区直接用程序根目录本身。所有数据仍在程序目录内, 保持绿色便携。

        仅在服务未运行时调用(由 prepare_all 触发); 任何异常只记日志, 不阻断启动。
        """
        workspace_path = self.resolve_default_workspace()
        workspace_title = os.path.basename(workspace_path) or "workspace"
        storage_path = os.path.join(DSH_HOME_DIR, "storages", "workspace.json")
        try:
            if not os.path.isdir(workspace_path):
                return
            if not os.path.isfile(storage_path):
                return   # dsh 尚未初始化工作区注册表, 不做干预
            with open(storage_path, "r", encoding="utf-8") as file_handle:
                data = json.load(file_handle)
            tables = data.get("tables") if isinstance(data, dict) else None
            workspaces = tables.get("workspaces") if isinstance(tables, dict) else None
            if not isinstance(workspaces, dict):
                return   # 结构不符, 不干预
            target = os.path.normcase(os.path.normpath(workspace_path))
            for record in workspaces.values():
                if isinstance(record, dict) and \
                        os.path.normcase(os.path.normpath(record.get("path") or "")) == target:
                    return   # 已预置过
            import uuid
            new_id = str(uuid.uuid4())
            now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
            workspaces[new_id] = {
                "path": workspace_path,
                "title": workspace_title,
                "sessionIds": [],
                "createdAt": now,
                "updatedAt": now,
            }
            global_state = data.setdefault("global", {})
            if not isinstance(global_state, dict):
                return
            global_state.setdefault("workspaceIds", []).append(new_id)
            # 原子写回 (同目录临时文件 + 替换, 避免写坏)
            temp_path = storage_path + ".seed.tmp"
            with open(temp_path, "w", encoding="utf-8") as file_handle:
                json.dump(data, file_handle, ensure_ascii=False, indent=2)
            os.replace(temp_path, storage_path)
            self.log("已预置默认工作区: %s (在 dsh 界面左侧选择该工作区新建会话)" % workspace_path)
        except Exception as error:
            self.log("预置默认工作区失败(不影响启动): %s" % error)

    # ==================================================================
    # v24 运行时自愈补丁 (2026-12-14 固化)
    # 把本轮人工验证过的修复固化进安装包, 每次启动前幂等执行:
    #   1) pnpm 供应链校验白名单 (minimumReleaseAgeExclude) 兜底写入
    #   2) profile 级 registry 固化为国内镜像 (只动 profile/.npmrc, 不碰用户级)
    #   3) dshmarket 网关异常回落 (避免常见 403 "不受信任的地址")
    #   4) dsh-rewind conversationEvents 未注入异常兜底
    #   5) hyperframes-studio 注册壳检测 (不兼容时明确提示, 不静默等待)
    #   6) opencli toolchain registry 固化为国内镜像 (见 build_env 的
    #      DSH_WB_OPENCLI_REGISTRY 注入: 该插件的安装器默认写 registry.npmjs.org)
    #   7) 官方源可达性 HTTP 探测(5 秒): 不可达则自动用国内镜像, 不再等 pnpm 600 秒超时
    #   8) 用户级 ~/.npmrc 只读检测 (指向官方源且不可达时提示, 绝不自作主张改用户配置)
    # 全部幂等: 已打过补丁的文件直接跳过; 首次改写前统一备份为 *.v24bak
    # ==================================================================
    V24_RELEASE_AGE_EXCLUDES = (
        "@dsh-workbench/*",
        "@stardustlc/dsh-updates@0.2.12",
        "dsh-hyperframes@0.14.11",
        "@hyperframes/core@0.10.41",
        "@hyperframes/lint@0.10.41",
        "@hyperframes/parsers@0.10.41",
        "@hyperframes/player@0.10.41",
        "@hyperframes/sdk@0.10.41",
        "@hyperframes/share@0.10.41",
        "@hyperframes/studio-server@0.10.41",
        "@hyperframes/studio@0.10.41",
        "@hyperframes/shader-transitions@0.10.41",
    )
    V24_REGISTRY_LINE = "registry=https://registry.npmmirror.com/"
    V24_DSHMARKET_MARKER = "gate threw on"
    V24_REFUSE_UNADMITTED = r'''export function refuseUnadmitted(request, response) {
    const gate = requestGateSource();
    if (gate === undefined)
        return false;
    let status;
    try {
        status = gate(request);
    }
    catch (error) {
        // v24: 宿主 gate 抛异常不等于请求不可信. 先记录原因, 再回落到插件自带的
        // 同源防护; 回环部署继续可用, 而不是把宿主 bug 吞成一片 403.
        const reason = error instanceof Error ? `${error.name}: ${error.message}` : String(error);
        console.warn(`[dsh-market] gate threw on ${request.method ?? '?'} ${request.url ?? '?'}: ${reason} | host=${request.headers?.host} origin=${request.headers?.origin} site=${request.headers?.['sec-fetch-site']}`);
        if (sameOrigin(request))
            return false;
        status = 403;
    }
    if (status === undefined)
        return false;
    if (status !== 401 && status !== 503)
        console.warn(`[dsh-market] gate refused status=${status} on ${request.method ?? '?'} ${request.url ?? '?'} | host=${request.headers?.host} origin=${request.headers?.origin} site=${request.headers?.['sec-fetch-site']}`);
    sendJson(response, status, {
        error: status === 401
            ? '需要先登录 DSH：请重新打开 dsh web 启动时打印的那个网址。 / DSH login required: reopen the URL dsh web printed at startup.'
            : status === 503
                ? 'DSH 的登录检查尚未就绪或暂时出错，请稍后重试。 / DSH\'s login check is not ready or failed for now. Try again in a moment.'
                : '这个请求来自不受信任的地址，已拒绝。 / This request came from an untrusted origin and was refused.',
    });
    return true;
}'''

    def _v24_profile_dir(self, profile=DEFAULT_PROFILE):
        return os.path.join(DSH_HOME_DIR, "profiles", profile)

    def _v24_state_path(self):
        return os.path.join(RUNTIME_DIR, ".v24_hotfix_state.json")

    def _v24_state_load(self):
        try:
            with open(self._v24_state_path(), "r", encoding="utf-8") as handle:
                state = json.load(handle)
            return state if isinstance(state, dict) else {}
        except Exception:
            return {}

    def _v24_state_save(self, state):
        try:
            path = self._v24_state_path()
            parent = os.path.dirname(path)
            if parent and not os.path.isdir(parent):
                os.makedirs(parent, exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(state, handle, ensure_ascii=False, indent=2)
        except Exception:
            pass

    @staticmethod
    def _v24_read_text(path):
        try:
            with open(path, "r", encoding="utf-8", errors="surrogateescape") as handle:
                return handle.read()
        except Exception:
            return None

    @staticmethod
    def _v24_write_text(path, text):
        try:
            temp_path = path + ".v24tmp"
            with open(temp_path, "w", encoding="utf-8", errors="surrogateescape", newline="") as handle:
                handle.write(text)
            os.replace(temp_path, path)
            return True
        except Exception:
            return False

    def _v24_backup(self, path):
        backup = path + ".v24bak"
        if os.path.exists(backup) or not os.path.exists(path):
            return
        try:
            shutil.copy2(path, backup)
        except Exception:
            pass

    @staticmethod
    def _v24_find_block_end(text, brace_index):
        """从 { 起做括号配对 (跳过字符串/注释), 返回配对 } 下标; 失败返回 -1。"""
        depth = 0
        index = brace_index
        length = len(text)
        quote = ""
        while index < length:
            char = text[index]
            if quote:
                if char == "\\":
                    index += 2
                    continue
                if char == quote:
                    quote = ""
                index += 1
                continue
            pair = text[index:index + 2]
            if pair == "//":
                newline = text.find("\n", index)
                if newline < 0:
                    return -1
                index = newline + 1
                continue
            if pair == "/*":
                close = text.find("*/", index + 2)
                if close < 0:
                    return -1
                index = close + 2
                continue
            if char in "\"'`":
                quote = char
                index += 1
                continue
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return index
            index += 1
        return -1

    def _v24_ensure_release_age_excludes(self, profile=DEFAULT_PROFILE):
        """pnpm 11 供应链校验白名单兜底: 缺失条目补进 profile 的 pnpm-workspace.yaml。"""
        yaml_path = self._pnpm_workspace_yaml(profile)
        if not yaml_path or not os.path.exists(yaml_path):
            return "skip"
        text = self._v24_read_text(yaml_path)
        if text is None:
            return "skip"
        key = "minimumReleaseAgeExclude:"
        lines = text.splitlines()
        start = None
        for index, line in enumerate(lines):
            if line.strip() == key and not line[:1] in (" ", "\t"):
                start = index
                break
        existing = set()
        block_end = None
        if start is not None:
            block_end = start + 1
            while block_end < len(lines) and lines[block_end].strip() and lines[block_end][:1] in (" ", "\t"):
                entry = lines[block_end].strip()
                if entry.startswith("- "):
                    entry = entry[2:].strip()
                existing.add(entry.strip("'\""))
                block_end += 1
        missing = [item for item in self.V24_RELEASE_AGE_EXCLUDES if item not in existing]
        if not missing:
            return "ok"
        rendered = ["  - '%s'" % item for item in missing]
        if start is None:
            if text and not text.endswith("\n"):
                text += "\n"
            text += key + "\n" + "\n".join(rendered) + "\n"
        else:
            lines[block_end:block_end] = rendered
            text = "\n".join(lines) + ("\n" if text.endswith("\n") else "")
        self._v24_backup(yaml_path)
        return "patched:%d" % len(missing) if self._v24_write_text(yaml_path, text) else "fail"

    def _v24_ensure_profile_registry(self, profile=DEFAULT_PROFILE):
        """profile 级 registry 固化为国内镜像; 用户级 .npmrc 一律不动。"""
        profile_dir = self._v24_profile_dir(profile)
        if not os.path.isdir(profile_dir):
            return "skip"
        npmrc_path = os.path.join(profile_dir, ".npmrc")
        text = self._v24_read_text(npmrc_path) or ""
        lines = text.splitlines()
        changed = False
        for index, line in enumerate(lines):
            if re.match(r"^\s*registry\s*=", line):
                if line.strip() != self.V24_REGISTRY_LINE:
                    lines[index] = self.V24_REGISTRY_LINE
                    changed = True
                break
        else:
            lines.append(self.V24_REGISTRY_LINE)
            changed = True
        if not changed:
            return "ok"
        self._v24_backup(npmrc_path)
        return "patched" if self._v24_write_text(npmrc_path, "\n".join(lines) + "\n") else "fail"

    # ---- v24(6): opencli toolchain registry ----
    # opencli 由插件 @dsh-workbench/adapter-runtime 以独立 pnpm toolchain 安装:
    #   目录 runtime/dsh-home/workbench/opencli/toolchain
    #   每次安装会重建该目录 (旧目录改名 .prev-<ts>), 并按 DEFAULT_NPM_REGISTRY
    #   (registry.npmjs.org) 写入 .npmrc 的 `@jackwener:registry` 行。
    # 官方源在本机网络 (Clash fake-ip 198.18.x, 未开代理) 下不可达, pnpm add 会挂到
    # 超时才报错, 用户看到的就是「安装 opencli 卡死」。两道保险:
    #   1) build_env() 注入 DSH_WB_OPENCLI_REGISTRY -> 新建目录直接写国内镜像;
    #   2) 本函数启动前幂等纠正已存在的 .npmrc -> 兜住旧版本写坏的现场。
    def _v24_opencli_toolchain_dir(self):
        return os.path.join(DSH_HOME_DIR, "workbench", "opencli", "toolchain")

    def _v24_ensure_toolchain_registry(self, profile=DEFAULT_PROFILE):
        """把 opencli toolchain 的 .npmrc 里指向官方源的 registry 行改成国内镜像。"""
        toolchain_dir = self._v24_opencli_toolchain_dir()
        if not os.path.isdir(toolchain_dir):
            return "skip"
        npmrc_path = os.path.join(toolchain_dir, ".npmrc")
        if not os.path.exists(npmrc_path):
            return "skip"
        text = self._v24_read_text(npmrc_path)
        if text is None:
            return "skip"
        wanted = NPM_REGISTRY["cn"] + "/"
        lines = text.splitlines()
        changed = False
        for index, line in enumerate(lines):
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith(";"):
                continue
            # scope 级: @jackwener:registry=https://registry.npmjs.org/
            scoped = re.match(r"^(@[^:\s]+):registry\s*=\s*(\S+)$", stripped)
            if scoped:
                if "registry.npmjs.org" in scoped.group(2):
                    lines[index] = "%s:registry=%s" % (scoped.group(1), wanted)
                    changed = True
                continue
            # 全局级: registry=https://registry.npmjs.org/
            global_line = re.match(r"^registry\s*=\s*(\S+)$", stripped)
            if global_line and "registry.npmjs.org" in global_line.group(1):
                lines[index] = "registry=%s" % wanted
                changed = True
        if not changed:
            return "ok"
        self._v24_backup(npmrc_path)
        return "patched" if self._v24_write_text(npmrc_path, "\n".join(lines) + "\n") else "fail"

    # ---- v24(7): 官方源可达性快速探测 ----
    # 历史逻辑: 镜像未同步时"自动切官方源重试一次"。在官方源根本不通的网络下, 这次
    # 重试会把 pnpm 挂到 timeout=600 才失败, 用户视角就是「卡死且没有日志」。
    # 因此: 先用一次 5 秒 HTTP 探测替代盲重试, 不可达就直接走国内镜像。
    _v24_probe_cache = {}

    @staticmethod
    def _v24_registry_host(registry):
        text = str(registry or "").strip()
        for prefix in ("https://", "http://"):
            if text.lower().startswith(prefix):
                text = text[len(prefix):]
                break
        return text.split("/")[0].strip()

    def _v24_registry_reachable(self, registry, timeout=5.0):
        """HTTP 层探测 registry 是否真的可用, 不可用则 5 秒内给出结论。

        关键: 不能用 TCP 连接来判断 —— Clash fake-ip 会把域名解析到 198.18.x 并
        接受 TCP 握手, 看起来"连得上", 但 TLS/HTTP 阶段立刻失败 (实测 npmjs:
        TCP 0.06s 成功, HTTPS 报 SSL UNEXPECTED_EOF)。必须发一次真实请求
        (npm 的 /-/ping) 才能区分通不通。
        """
        host = self._v24_registry_host(registry)
        if not host:
            return False
        cache_key = host.lower()
        if cache_key in self._v24_probe_cache:
            return self._v24_probe_cache[cache_key]
        reachable = False
        try:
            import urllib.request
            request = urllib.request.Request(
                str(registry).rstrip("/") + "/-/ping",
                headers={"User-Agent": "DSH-Launcher/1.0"})
            response = None
            try:
                response = urllib.request.urlopen(request, timeout=timeout)
                response.read(64)
                reachable = True
            finally:
                if response is not None:
                    try:
                        response.close()
                    except Exception:
                        pass
        except Exception as error:
            # 能拿到 HTTP 状态码 (哪怕 4xx/5xx) 也说明链路是通的, 只有连不上才算不可达
            try:
                import urllib.error
                reachable = isinstance(error, urllib.error.HTTPError)
            except Exception:
                reachable = False
        self._v24_probe_cache[cache_key] = reachable
        if not reachable:
            self.log("[提示] %s 不可用 (5 秒内无有效 HTTPS 响应, 常见于 Clash fake-ip "
                     "且未开代理), 本次自动改用国内镜像 %s" % (host, NPM_REGISTRY["cn"]))
        return reachable

    def _v24_resolve_registry(self, registry):
        """官方源不可达时回落到国内镜像, 避免 pnpm/npm 干等 300~600 秒超时。"""
        if registry != NPM_REGISTRY["official"]:
            return registry
        if self._v24_registry_reachable(NPM_REGISTRY["official"]):
            return registry
        return NPM_REGISTRY["cn"]

    # ---- v24(8): 用户级 .npmrc 只读检测 ----
    def _v24_check_user_npmrc(self, state=None):
        """用户级 ~/.npmrc 指向官方源且不可达时给出提示; 只读, 绝不修改用户配置。"""
        state = state if state is not None else {}
        warned_key = "user_npmrc_official_warned"
        home_dir = os.path.expanduser("~")
        npmrc_path = os.path.join(home_dir, ".npmrc") if home_dir else ""
        if not npmrc_path or not os.path.isfile(npmrc_path):
            return "skip"
        text = self._v24_read_text(npmrc_path)
        if text is None:
            return "skip"
        points_official = False
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith(";"):
                continue
            if re.match(r"^(?:@[^:\s]+:)?registry\s*=\s*https?://registry\.npmjs\.org/?$", stripped):
                points_official = True
                break
        if not points_official:
            return "ok"
        if state.get(warned_key):
            return "warn"
        if self._v24_registry_reachable(NPM_REGISTRY["official"]):
            return "ok"
        self.log("提示: 用户级 .npmrc (%s) 的 registry 指向官方源 https://registry.npmjs.org, "
                 "但当前网络连不上。启动器已把 DSH 自身与 opencli 的安装都切到国内镜像 "
                 "(%s), 不会因此卡住; 若你在命令行里用 pnpm/npm 时卡住, 可自行把该文件里的 "
                 "registry 改成国内镜像 (启动器不会改动用户级配置)。"
                 % (npmrc_path, NPM_REGISTRY["cn"]))
        state[warned_key] = True
        return "warn"

    def _v24_patch_dshmarket(self, profile=DEFAULT_PROFILE):
        """dshmarket 网关: gate 抛异常时回落到插件自带同源判断, 不再一律 403。"""
        path = os.path.join(self._v24_profile_dir(profile), "node_modules", "dshmarket", "lib", "http.js")
        if not os.path.exists(path):
            return "skip"
        text = self._v24_read_text(path)
        if text is None:
            return "skip"
        if self.V24_DSHMARKET_MARKER in text:
            return "ok"
        marker = "export function refuseUnadmitted(request, response)"
        start = text.find(marker)
        if start < 0:
            return "skip"
        brace = text.find("{", start)
        if brace < 0:
            return "skip"
        end = self._v24_find_block_end(text, brace)
        if end < 0:
            return "fail"
        new_text = text[:start] + self.V24_REFUSE_UNADMITTED + text[end + 1:]
        self._v24_backup(path)
        return "patched" if self._v24_write_text(path, new_text) else "fail"

    def _v24_patch_dsh_rewind(self, profile=DEFAULT_PROFILE):
        """dsh-rewind: ctx 未 inject 的属性访问会抛异常, 用 try/catch 兜底。"""
        path = os.path.join(self._v24_profile_dir(profile), "node_modules", "dsh-rewind", "lib", "client.js")
        if not os.path.exists(path):
            return "skip"
        text = self._v24_read_text(path)
        if text is None:
            return "skip"
        if 'conversationEvents = ctx.get("conversationEvents");' in text and "} catch {" in text:
            return "ok"
        pattern = re.compile(r'(?m)^([ \t]*)const conversationEvents = ctx\.get\("conversationEvents"\) \?\? ctx\.conversationEvents;[ \t]*$')
        match = pattern.search(text)
        if not match:
            return "skip"
        indent = match.group(1)
        replacement = "\n".join([
            indent + "let conversationEvents;",
            indent + "try {",
            indent + '  conversationEvents = ctx.get("conversationEvents");',
            indent + "} catch {",
            indent + "  conversationEvents = undefined;",
            indent + "}",
        ])
        new_text = text[:match.start()] + replacement + text[match.end():]
        self._v24_backup(path)
        return "patched" if self._v24_write_text(path, new_text) else "fail"

    def _v24_check_hyperframes_studio(self, profile=DEFAULT_PROFILE, state=None):
        """hyperframes-studio 产物必须是 __ModuleLoader__ 注册壳, 否则加载会失败。"""
        state = state if state is not None else {}
        hf_warned_key = "hyperframes_studio_warned"
        bad_files = []
        bases = [
            os.path.join(self._v24_profile_dir(profile), "node_modules", "hyperframes-studio"),
            os.path.join(BASE_DIR, "plugins", "hyperframes-studio"),
        ]
        for base in bases:
            for relative in (("lib", "client.js"), ("assets", "client.js")):
                candidate = os.path.join(base, *relative)
                if not os.path.exists(candidate):
                    continue
                head = ""
                try:
                    with open(candidate, "r", encoding="utf-8", errors="replace") as handle:
                        head = handle.read(240)
                except Exception:
                    continue
                if "__ModuleLoader__.load" not in head:
                    bad_files.append(candidate)
        if not bad_files:
            return "ok"
        if state.get(hf_warned_key):
            return "warn"
        self.log("提示: 插件 hyperframes-studio 的产物不是 DSH 可识别的注册形态, 该插件将加载失败; "
                 "请在插件市场把 hyperframes-studio 更新到最新版后重启。受影响文件 %d 个。" % len(bad_files))
        state[hf_warned_key] = True
        return "warn"

    # =========================================================================
    # v25 (2026-12-15): 全屏遮挡 (BootGate) 降级 + preflight 快照写入加固
    # -------------------------------------------------------------------------
    # 现象: 打开工作台后整页被「准备工作台」全屏闸门盖住, 主界面点击与指针事件
    #       全部失效, 每次都要手动点「先进入工作台」才恢复。
    # 根因: @dsh-workbench/core 的 gateActionOf 把 bridgeIssues 非空 / hostGap /
    #       diyGap 一律判为 hold, hold 之后 poll 直接停止, 闸门因此永久驻留;
    #       本机未加载 OpenCLI 桥接扩展, 正好命中这一分支。
    # 修复: hold 降级为 close —— 环境 ready 或探测失败立即放行, 仅启动初期的
    #       wait 阶段继续显示进度, 且最多 60 次轮询(约 24 秒)后无条件放行。
    #       不修改 bridge 探测本身, 扩展未连接仍在控制台留痕。
    # 附带: preflight.json 用 temp + rename 原子写, Windows 上偶发 EPERM 会让
    #       整轮探测判成 failed; 这里给写入加 8 次退避重试, 不再把瞬时占用
    #       放大成 failed 相位。
    # =========================================================================
    V25_GATE_FUNC = (
        "var DSH_V25_GATE_WAITS = 0;\n"
        "function gateActionOf(snapshot) {\n"
        "\t// v25: 环境探测只做短暂提示, 不再把整页点击锁死。\n"
        "\tif (snapshot.phase === \"ready\") return \"close\";\n"
        "\tif (snapshot.phase === \"failed\") return \"close\";\n"
        "\tDSH_V25_GATE_WAITS += 1;\n"
        "\tif (DSH_V25_GATE_WAITS > 60) return \"close\";\n"
        "\treturn \"wait\";\n"
        "}"
    )

    V25_PREFLIGHT_HELPER = (
        "\nfunction __v25WriteJsonRetry(target, payload) {\n"
        "    let lastError;\n"
        "    for (let attempt = 0; attempt < 8; attempt += 1) {\n"
        "        try {\n"
        "            writeJsonFile(target, payload);\n"
        "            return;\n"
        "        }\n"
        "        catch (error) {\n"
        "            lastError = error;\n"
        "            const until = Date.now() + 20 * (attempt + 1);\n"
        "            while (Date.now() < until) { }\n"
        "        }\n"
        "    }\n"
        "    console.warn(\"[v25] preflight 快照写入失败: \" + (lastError && lastError.code ? lastError.code : lastError));\n"
        "}\n"
    )

    def _v25_core_client_paths(self, profile_dir):
        """profile 下所有 @dsh-workbench/core 前端产物 (含插件内嵌套副本)。"""
        import glob as _glob
        patterns = []
        for prefix in ("node_modules", os.path.join("node_modules", "*", "node_modules"),
                       os.path.join("node_modules", "@*", "*", "node_modules")):
            base = os.path.join(profile_dir, prefix, "@dsh-workbench", "core")
            patterns.append(os.path.join(base, "dist", "client", "client.body.js"))
            patterns.append(os.path.join(base, "dist", "client", "index.js"))
            patterns.append(os.path.join(base, "client.js"))
        paths = []
        for pattern in patterns:
            try:
                for hit in _glob.glob(pattern):
                    if hit not in paths and os.path.isfile(hit):
                        paths.append(hit)
            except Exception:
                continue
        return paths

    def _v25_patch_boot_gate(self, profile=DEFAULT_PROFILE):
        """把全屏闸门的 hold 判定降级成 close, 只保留启动初期的进度提示。"""
        profile_dir = self._v24_profile_dir(profile)
        mark = "function gateActionOf(snapshot) {"
        patched = 0
        seen = 0
        for path in self._v25_core_client_paths(profile_dir):
            text = self._v24_read_text(path)
            if not text or mark not in text:
                continue
            seen += 1
            if "DSH_V25_GATE_WAITS" in text:
                continue
            start = text.find(mark)
            brace = text.find("{", start)
            if start < 0 or brace < 0:
                continue
            end = self._v24_find_block_end(text, brace)
            if end < 0:
                continue
            self._v24_backup(path)
            if self._v24_write_text(path, text[:start] + self.V25_GATE_FUNC + text[end + 1:]):
                patched += 1
        if patched:
            return "patched(%d/%d)" % (patched, seen)
        return "ok"

    def _v25_patch_preflight_write(self, profile=DEFAULT_PROFILE):
        """preflight 快照写入加重试, 避免 Windows 上 rename 撞车导致 phase=failed。"""
        profile_dir = self._v24_profile_dir(profile)
        import glob as _glob
        patterns = []
        for prefix in ("node_modules", os.path.join("node_modules", "*", "node_modules")):
            patterns.append(os.path.join(profile_dir, prefix, "@dsh-workbench", "adapter-probe",
                                         "dist", "preflight", "preflight-snapshot.js"))
        patched = 0
        seen = 0
        for pattern in patterns:
            for path in _glob.glob(pattern):
                text = self._v24_read_text(path)
                if not text:
                    continue
                seen += 1
                if "__v25WriteJsonRetry" in text:
                    continue
                old = "    writeJsonFile(preflightSnapshotPath(root), {"
                if old not in text:
                    continue
                new_text = text.replace(old, "    __v25WriteJsonRetry(preflightSnapshotPath(root), {", 1)
                if not new_text.endswith("\n"):
                    new_text += "\n"
                new_text += self.V25_PREFLIGHT_HELPER
                self._v24_backup(path)
                if self._v24_write_text(path, new_text):
                    patched += 1
        if patched:
            return "patched(%d/%d)" % (patched, seen)
        return "ok"

    def apply_runtime_hotfixes(self, profile=DEFAULT_PROFILE):
        """v25: 启动前幂等应用运行时自愈补丁 (供应链白名单/镜像源/市场网关/rewind 注入)。"""
        try:
            state = self._v24_state_load()
            jobs = (
                ("pnpm-excludes", self._v24_ensure_release_age_excludes),
                ("npmrc-registry", self._v24_ensure_profile_registry),
                ("opencli-toolchain-registry", self._v24_ensure_toolchain_registry),
                ("dshmarket-gate", self._v24_patch_dshmarket),
                ("dsh-rewind-inject", self._v24_patch_dsh_rewind),
                ("bootgate-downgrade", self._v25_patch_boot_gate),
                ("preflight-write-retry", self._v25_patch_preflight_write),
            )
            results = []
            for name, handler in jobs:
                try:
                    results.append("%s=%s" % (name, handler(profile)))
                except Exception as error:
                    results.append("%s=error(%s)" % (name, error))
            try:
                results.append("hyperframes-studio=%s"
                               % self._v24_check_hyperframes_studio(profile, state))
            except Exception as error:
                results.append("hyperframes-studio=error(%s)" % error)
            try:
                results.append("user-npmrc=%s" % self._v24_check_user_npmrc(state))
            except Exception as error:
                results.append("user-npmrc=error(%s)" % error)
            if any(("patched" in item) or ("warn" in item) or ("error" in item) for item in results):
                self.log("v25 自愈补丁: " + ", ".join(results))
            self._v24_state_save(state)
            return results
        except Exception as error:
            self.log("v25 自愈补丁执行异常: %s" % error)
            return []

    def prepare_all(self):
        """一键准备全部环境 (内置 Python + Node + dsh + 内置插件 + 桌面版依赖), 供启动前调用。
        返回内置 Python 是否就绪 (True/False)。Node/dsh 失败会抛异常; 仅 Python 属
        可降级项 —— dsh 服务由 Node 运行, 缺失内置 Python 不影响启动服务, 但 start.bat
        脚本版需要它, 故以布尔返回让调用方能看到"python 失败"而不是假装都装好了。"""
        self.apply_runtime_hotfixes()
        # 依赖修复/内置插件安装都要写 profile, 先清孤儿 writer lock 避免 pnpm 写入超时
        self.heal_profile_writer_locks("准备环境前")
        self.ensure_runtime_dirs()
        self.seed_default_workspace()
        python_ok = self.prepare_python()
        self.prepare_node()
        self.prepare_dsh()
        # dsh 装好后, 同步检查 profile 依赖完整性: package.json 污染清理、node_modules
        # 元数据一致性、peer 依赖补齐、核心版本同步。幂等, 已好的项直接跳过; 发现问题
        # 时自动 pnpm install 修复, 让「安装环境」一次到位而不会留下隐藏的依赖隐患。
        if self.dsh_installed():
            # 先移除旧版 pnpm storeDir 覆盖: 否则与已装 node_modules 的 store 不一致,
            # 依赖修复/插件安装都会以 ERR_PNPM_UNEXPECTED_STORE 失败
            self.remove_all_profiles_store_dir_override()
            found, fixed, unfixed = self.verify_environment_integrity()
            if unfixed > 0:
                self.log("[警告] 发现 %d 个依赖问题未能自动修复, 服务可能无法正常加载 "
                         "插件 (详见上方日志)" % unfixed)
        # 安装环境最后自动把所有计划内置的插件都装上 (已装的跳过, 单个失败不中断)。
        # 注意: prepare_all 在每次启动服务前也会调用, 因"已装跳过"故幂等, 无重复安装开销。
        if self.dsh_installed():
            installed_now, skipped, failed = self.install_bundled_plugins()
            if installed_now:
                self.log("内置插件已自动安装: %s" % ", ".join(installed_now))
            if failed:
                self.log("[警告] 内置插件安装失败: %s (可在插件管理里重试)" % ", ".join(failed))
        if python_ok:
            self.log("环境准备完成, 可以启动服务")
        else:
            self.log("环境准备完成, 但内置便携 Python 下载失败 (不影响 dsh 服务; "
                     "可后续点「安装环境」重试, 或用 start.bat 走系统 Python 兜底)")
        # 桌面版依赖 (pywebview, WebView2 后端): 便携 python 就绪时一并装好,
        # 让【安装环境】一次到位; 之后点「桌面窗口」不再静默补装 (幂等, 已装跳过)。
        if python_ok:
            self.prepare_desktop_deps()
        return python_ok

    def _desktop_deps_ready(self, python_exe):
        """探测便携 python 是否已装好桌面版依赖 (pywebview 可 import)。

        桌面版 = desktop-shell.py 的内嵌 WebView2 独立窗口, 依赖 pywebview(pythonnet)。
        用"python -c import webview"以运行时为准探测, 避免只看目录是否存在。
        Args:
            python_exe (str): 便携 python 可执行文件绝对路径。
        Returns:
            bool: True 表示 pywebview 可用。
        """
        try:
            probe_result = subprocess.run(
                [python_exe, "-c", "import webview"],
                capture_output=True, timeout=30,
                creationflags=_SUBPROC_NO_WINDOW)
            return probe_result.returncode == 0
        except Exception:
            return False

    def prepare_desktop_deps(self):
        """确保桌面版依赖 (pywebview + pythonnet) 装进便携 python; 已装直接返回。

        由【安装环境】与【打开桌面窗口】前调用: 未装则自动 pip 安装
        (带实时进度日志, 非静默), 装不上返回 False (浏览器方式不受影响)。
        Returns:
            bool: True 表示桌面版依赖已就绪。
        """
        python_exe = self.find_python_exe()
        if python_exe is None:
            self.log("未找到便携 Python, 无法安装桌面版依赖 (桌面版需先点「安装环境」)")
            return False
        if self._desktop_deps_ready(python_exe):
            self.log("桌面版依赖已就绪 (pywebview)")
            return True
        self.log("未检测到桌面版依赖 pywebview, 开始自动安装 (首次约需几十秒, 仅桌面版需要) ...")
        pip_command = [
            python_exe, "-m", "pip", "install",
            "pywebview", "pythonnet",
            "--index-url", "https://mirrors.aliyun.com/pypi/simple/",
            "--cache-dir", PIP_CACHE_DIR,   # 下载缓存留在 runtime/, 不写 C 盘默认缓存
            "--no-warn-script-location",
        ]
        try:
            return_code, _output = self._stream_subprocess(
                pip_command, cwd=os.path.dirname(python_exe), env=dict(os.environ),
                timeout=300, log_prefix="pip: ", heartbeat_interval=60)
        except subprocess.TimeoutExpired:
            self.log("桌面版依赖安装超时, 可稍后点「桌面窗口」重试 (浏览器方式不受影响)")
            return False
        if return_code != 0 or not self._desktop_deps_ready(python_exe):
            self.log("桌面版依赖安装失败, 可稍后重试 (浏览器方式不受影响)")
            return False
        self.log("桌面版依赖安装成功, 可正常使用独立桌面窗口")
        return True

    # ---------- 服务启动 / 停止 ----------
    def build_server_command(self):
        """构造启动 dsh web 服务的命令列表"""
        node_exe = self.find_node_exe()
        if node_exe is None:
            raise RuntimeError("未找到便携版 Node, 请先准备环境")
        dsh_js = os.path.join(DSH_DIR, DSH_BIN_JS)
        if not os.path.isfile(dsh_js):
            raise RuntimeError("未找到 dsh 入口文件: %s" % dsh_js)
        port = int(self.config.get("dsh_port", 3080))
        command = [node_exe, dsh_js, "web", "--port", str(port)]
        # 官方 dsh 在服务就绪后默认会自动打开系统默认浏览器 (openBrowser 默认 true,
        # 仅加了 --no-open 才关闭)。界面打开方式由启动器 open_ui 统一接管
        # (桌面壳/网页窗口, 按 config.open_method), 故强制 --no-open,
        # 否则会"官方自动开一个浏览器 + 我们又开一个界面"双开。
        command.append("--no-open")
        # 绑定地址: 默认 127.0.0.1 (仅本机); 局域网模式为 0.0.0.0 (需 startup.js 补丁放开)
        dsh_host = str(self.config.get("dsh_host", "127.0.0.1")).strip()
        if dsh_host:
            command.extend(["--host", dsh_host])
        # 受信任主机: 逐条追加 --trusted-host。
        # 语义: 不填=绑定 0.0.0.0 时自动信任本机全部局域网 IPv4;
        # 填了任意一个=只信任显式填写的地址(host 或 host:port), 不再自动全局域网放行。
        # 2026-10-18: 新版 dsh 取消了「绑定 0.0.0.0 时自动把 lanAddresses 并入
        # trustedHosts」的官方逻辑 (web-app 只透传显式 --trusted-host), 因此这里由
        # 启动器补齐, 继续满足「留空=自动信任局域网」的既有交互; 不再依赖运行时代码注入。
        trusted_hosts = []
        for trusted_host in self.config.get("trusted_hosts", []) or []:
            trusted_host = str(trusted_host).strip()
            if trusted_host:
                trusted_hosts.append(trusted_host)
        if dsh_host == "0.0.0.0" and not trusted_hosts:
            trusted_hosts = self.lan_addresses()
            if trusted_hosts:
                self.log("局域网模式未填写信任主机, 自动信任本机局域网地址: %s"
                         % ", ".join(trusted_hosts))
        for trusted_host in trusted_hosts:
            command.extend(["--trusted-host", trusted_host])
        return command

    def patch_web_startup(self):
        """补丁 dsh web 启动器与 webserver: 放开 --host 0.0.0.0 (局域网远程访问用, 幂等可重复)。
        官方默认拒绝 wildcard 绑定 (会向局域网暴露远程工具执行能力), 有两道守卫:
          1. dsh-web-app/lib/startup.js 的 CLI 校验 (isWildcardHost → program.error);
          2. dsh-host-webserver/lib/index.js 的 Config schema 校验 (isWildcardAddress → throw)。
        2026-10-18: 新版 dsh 把原 `options.host === "0.0.0.0"` 改成了通用 wildcard 判定,
        旧锚点失效, 这里改为「只放行 0.0.0.0, 其它 wildcard (如 ::) 仍然拒绝」。
        两个包在 core / shared 两个副本位置都可能存在, 均需覆盖。
        本启动器仅在用户显式选择「局域网」绑定且了解风险后才会传 0.0.0.0。
        dsh 升级重装后由 _apply_all_patches 自动重新补丁。返回 True 表示就绪(或已是最新)。"""
        any_ok = False

        # ---------- 守卫 1: CLI 校验 (dsh-web-app/lib/startup.js) ----------
        startup_paths = [
            os.path.join(DSH_DIR, "node_modules", "@deepseek-ai",
                         "dsh-web-app", "lib", "startup.js"),
            os.path.join(DSH_HOME_DIR, "profiles", "node_modules",
                         "@deepseek-ai", "dsh-web-app", "lib", "startup.js"),
        ]
        startup_original = ("if (options.host !== void 0 && isWildcardHost(options.host)) "
                            "program.error(")
        startup_patched = ("if (options.host !== void 0 && isWildcardHost(options.host) "
                           '&& options.host !== "0.0.0.0") program.error(')
        for startup_path in startup_paths:
            if not os.path.isfile(startup_path):
                continue
            try:
                with open(startup_path, "r", encoding="utf-8") as file_handle:
                    text = file_handle.read()
            except OSError:
                continue
            if startup_patched in text:
                any_ok = True       # 已打, 幂等跳过
                continue
            if startup_original not in text:
                self.log("[警告] dsh web 启动器 wildcard 校验结构不匹配, "
                         "--host 0.0.0.0 可能被拒绝 @ %s" % startup_path)
                continue
            new_text = text.replace(startup_original, startup_patched, 1)
            try:
                with open(startup_path, "w", encoding="utf-8") as file_handle:
                    file_handle.write(new_text)
                any_ok = True
            except OSError:
                continue

        # ---------- 守卫 2: WebServer 配置校验 (dsh-host-webserver/lib/index.js) ----------
        webserver_paths = [
            os.path.join(DSH_DIR, "node_modules", "@deepseek-ai",
                         "dsh-host-webserver", "lib", "index.js"),
            os.path.join(DSH_HOME_DIR, "profiles", "node_modules",
                         "@deepseek-ai", "dsh-host-webserver", "lib", "index.js"),
        ]
        webserver_original = "if (isWildcardAddress(parsed)) throw new Error("
        webserver_patched = ('if (isWildcardAddress(parsed) && value !== "0.0.0.0") '
                             "throw new Error(")
        for webserver_path in webserver_paths:
            if not os.path.isfile(webserver_path):
                continue
            try:
                with open(webserver_path, "r", encoding="utf-8") as file_handle:
                    text = file_handle.read()
            except OSError:
                continue
            if webserver_patched in text:
                any_ok = True       # 已打, 幂等跳过
                continue
            if webserver_original not in text:
                self.log("[警告] dsh webserver wildcard 校验结构不匹配, "
                         "--host 0.0.0.0 可能被拒绝 @ %s" % webserver_path)
                continue
            new_text = text.replace(webserver_original, webserver_patched, 1)
            try:
                with open(webserver_path, "w", encoding="utf-8") as file_handle:
                    file_handle.write(new_text)
                any_ok = True
            except OSError:
                continue

        if any_ok:
            self.log("已补丁 dsh web 启动器: 放开 --host 0.0.0.0 (其它 wildcard 仍拒绝)")
        return any_ok

    def patch_lan_trust(self):
        """兼容旧版 dsh: 补丁 dsh web 的 resolveLanTrust「受信任主机」精确语义。
        旧版官方实现绑定 0.0.0.0 时无条件把全部局域网 IPv4 加入信任列表
        (trustedHosts = [...lanAddresses, ...extra]), 导致用户填写 trusted_hosts 后仍
        全局域网放行, "填了也白填"。本补丁改为: trusted_hosts 为空时保持默认(自动信任
        全部局域网); 非空时只信任显式填写的地址。
        2026-10-18: 新版 dsh 已移除 lanAddresses 自动信任, 只透传显式 --trusted-host,
        本补丁在新版上找不到锚点, 直接按「已就绪」返回; 「留空=自动信任局域网」的语义
        改由 build_server_command 自动追加 --trusted-host 实现。保留本函数是为了兼容
        仍停留在旧版 dsh 的环境。返回 True 表示就绪(或已是最新)。"""
        index_path = os.path.join(DSH_DIR, "node_modules", "@deepseek-ai",
                                  "dsh-web-app", "lib", "index.js")
        if not os.path.isfile(index_path):
            return False
        marker = 'trustedHosts: [...lanAddresses, ...extra]'
        try:
            with open(index_path, "r", encoding="utf-8") as file_handle:
                text = file_handle.read()
        except OSError:
            return False
        if marker not in text:
            return True
        replacement = ('trustedHosts: extra.length === 0 '
                       '? [...lanAddresses, ...extra] '
                       ': [...extra] /* dsh-launcher: 填了信任主机则只信任显式填写的 */')
        new_text = text.replace(marker, replacement)
        try:
            with open(index_path, "w", encoding="utf-8") as file_handle:
                file_handle.write(new_text)
        except OSError:
            return False
        self.log("已补丁 dsh web 信任围栏: 受信任主机非空时只信任显式填写的地址")
        return True

    def patch_commands_backoff(self):
        """补丁 dsh-client-ui-commands 的目录拉取失败退避 (双副本, 幂等可重复)。
        背景 (2026-08-31, 避坑 #102): 官方 ensureReady 原实现里目录拉取失败后直接 throw,
        上层 (输入触发 / 命令候选) 随后会立刻再次调用 ensureReady, 在服务不可用期间形成
        commands/list 高频热重拉风暴——刷爆浏览器连接池 (ERR_INSUFFICIENT_RESOURCES,
        侧栏与各插件界面一直"加载中"), 也加剧服务端 JS 堆压力。补丁在失败后加 1.5s
        退避再重试, 并保留 signal 中止语义。dsh 升级重装后由 install_dsh() 自动重新补丁。"""
        commands_paths = [
            os.path.join(DSH_DIR, "node_modules", "@deepseek-ai",
                         "dsh-client-ui-commands", "lib", "client.js"),
            os.path.join(DSH_HOME_DIR, "profiles", "node_modules",
                         "@deepseek-ai", "dsh-client-ui-commands", "lib", "client.js"),
        ]
        any_ok = False
        # 精确匹配原始代码块 (TAB 缩进 + LF 行尾, 与 dsh 官方打包保持一致)
        original_block = (
            '\t\t\tasync ensureReady(sessionId, signal) {\n'
            '\t\t\t\tconst entry = this.entry(sessionId);\n'
            '\t\t\t\twhile (true) {\n'
            '\t\t\t\t\tif (entry.state === "ready") return entry.commands;\n'
            '\t\t\t\t\tif (entry.state !== "pending") this.refresh(sessionId);\n'
            '\t\t\t\t\tawait settled(entry, signal);\n'
            '\t\t\t\t\tif (entry.state === "failed") throw new Error(`command directory warmup failed: '
            '${entry.lastError instanceof Error ? entry.lastError.message : String(entry.lastError)}`);\n'
            '\t\t\t\t}\n'
            '\t\t\t}'
        )
        patched_block = (
            '\t\t\tasync ensureReady(sessionId, signal) {\n'
            '\t\t\t\tconst entry = this.entry(sessionId);\n'
            '\t\t\t\twhile (true) {\n'
            '\t\t\t\t\tif (entry.state === "ready") return entry.commands;\n'
            '\t\t\t\t\tif (entry.state !== "pending") this.refresh(sessionId);\n'
            '\t\t\t\t\tawait settled(entry, signal);\n'
            '\t\t\t\t\tif (entry.state === "failed") {\n'
            '\t\t\t\t\t\t// dsh-launcher patch (2026-08-31): 目录拉取失败后加 1.5s 退避再重试,\n'
            '\t\t\t\t\t\t// 避免服务不可用期间 ensureReady 被高频重复调用, 造成 commands/list\n'
            '\t\t\t\t\t\t// 热重拉风暴 (刷爆浏览器连接池 + 加剧服务端内存压力)。\n'
            '\t\t\t\t\t\tawait new Promise((resolve) => setTimeout(resolve, 1500));\n'
            '\t\t\t\t\t\tif (signal.aborted) throw abortReason(signal);\n'
            '\t\t\t\t\t\tif (entry.state !== "ready") entry.state = "cold";\n'
            '\t\t\t\t\t\tcontinue;\n'
            '\t\t\t\t\t}\n'
            '\t\t\t\t}\n'
            '\t\t\t}'
        )
        # ---- 0.2.3+ 客户端产物压缩成单行 (2026-11-22) ----
        # 新版 dsh 的客户端 bundle 改成压缩产物, 没有换行与 tab 缩进, 上面的多行锚点
        # 永远匹配不到。这里改用一段不含模板占位符的短锚点, 只在 failed 分支的 throw
        # 前插入 1.5s 退避: 不改 throw 语义, 也不依赖压缩后被改名的 abortReason 等标识符。
        # ⚠ 绝不能把原 if 包成 { ...; throw ... } —— 压缩产物里 throw 后紧跟的两个 }
        # 分别关闭 while 和 ensureReady 方法, 多开一个 { 就会吃掉方法的右括号, 导致
        # "Unexpected token '{'"、client 模块加载后未注册 (2026-11-23 实测踩坑)。
        # 因此这里用两条并列的 if, 不新增任何花括号块。
        minified_anchor = ("if(entry.state===`failed`)throw new Error("
                           "`command directory warmup failed:")
        minified_replacement = ("if(entry.state===`failed`)await new Promise("
                                "function(resolveDelay){setTimeout(resolveDelay,1500)});"
                                "if(entry.state===`failed`)throw new Error("
                                "`command directory warmup failed:")
        # 早期错误版本 (多开 { 未补 }) 的原文, 用于把已写坏的旧安装自动改回正确形态。
        minified_broken_replacement = ("if(entry.state===`failed`){await new Promise("
                                       "function(resolveDelay){setTimeout(resolveDelay,1500)});"
                                       "throw new Error(`command directory warmup failed:")
        minified_marker = "setTimeout(resolveDelay,1500)"
        for commands_path in commands_paths:
            if not os.path.isfile(commands_path):
                continue
            try:
                with open(commands_path, "r", encoding="utf-8") as file_handle:
                    text = file_handle.read()
            except OSError:
                continue
            # 先修复早期错误补丁写坏的文件 (花括号不配对, 会让 client 模块整体加载失败)
            if minified_broken_replacement in text:
                repaired_text = text.replace(minified_broken_replacement,
                                             minified_replacement, 1)
                try:
                    with open(commands_path, "w", encoding="utf-8") as file_handle:
                        file_handle.write(repaired_text)
                    text = repaired_text
                    any_ok = True
                    self.log("已修复 ui-commands 压缩产物中多余的左花括号 @ %s"
                             % commands_path)
                except OSError as error:
                    self.log("[警告] 修复 ui-commands 压缩产物失败 @ %s: %s"
                             % (commands_path, error))
            # 幂等检查: 压缩版短标记或可读版退避, 只要存在其一即视为已打
            if minified_marker in text:
                any_ok = True
                continue
            if "await new Promise((resolve) => setTimeout(resolve, 1500))" in text:
                any_ok = True
                continue
            # 0.2.3+: 压缩单行产物 —— 短锚点必须唯一, 出现多次说明结构异常, 不强行替换
            if minified_anchor in text:
                if text.count(minified_anchor) != 1:
                    self.log("[警告] ui-commands 压缩产物中锚点出现多次, 目录退避补丁未应用 @ %s"
                             % commands_path)
                    continue
                new_text = text.replace(minified_anchor, minified_replacement, 1)
            elif original_block in text:
                new_text = text.replace(original_block, patched_block, 1)
            else:
                self.log("[警告] ui-commands 文件结构不匹配, 目录退避补丁未应用 @ %s "
                         "(dsh 版本可能已变化, 待人工确认)" % commands_path)
                continue
            try:
                with open(commands_path, "w", encoding="utf-8") as file_handle:
                    file_handle.write(new_text)
                any_ok = True
            except OSError:
                continue
        if any_ok:
            self.log("已补丁 ui-commands 目录拉取失败退避 (阻断 commands/list 热重拉风暴, 双副本覆盖)")
        return any_ok

    def patch_lan_api_trust(self):
        """补丁 dsh client-connection 的 /api 信任围栏 (幂等可重复, 双副本覆盖)。
        背景 (2026-08-17 实测): dsh 官方把 client-connection 的 /api 通道默认 pin 死在
        loopback——局域网模式 (0.0.0.0) 下用局域网 IP / 本机局域网 IP 访问 WebUI 时,
        所有 /api 请求都返回 HTTP 403, 报 "transport failure for /api/host.pickDirectory:
        HTTP 403"。
        dsh-client-connection 在两个位置都有副本:
          core   : DSH_DIR/node_modules/... —— 宿主核心自带的
          shared : DSH_HOME_DIR/profiles/node_modules/... —— profile 通过 pnpm 软链引用的共享副本
        dsh 运行时实际加载的是 shared 副本, 但两个副本可能独立存在, 两个都要 patch。

        补丁内容随官方结构演进分两代:
          v4 (2026-10-18, dsh 0.2.1-rc.2+): 官方重写为 isSameAuthorityOrigin(origin, host),
            仍用 originUrl.host(带端口) === hostUrl.host 比较。这里只把该比较放开为
            hostname(忽略端口), 修复 Chrome 150+ 无端口 Origin 导致的 /api 全 403。
            新版已不再有 apply() 作用域内的 trustedHosts 注入点, 局域网信任改由启动器
            在命令行显式追加 --trusted-host 实现 (见 build_server_command), 本函数不再注入。
          v1~v3 (旧版 dsh): 保留原有「Origin hostname 兼容 + 局域网 trustedHosts 注入」
            两段式逻辑, 兼容仍停留在旧版的环境。

        CSRF 防护 (sec-fetch-site / origin 同 hostname) 与 DNS-rebinding 防护均保留。
        dsh 升级重装后由 _apply_all_patches 自动重新补丁。
        返回 True 表示至少一个副本成功就绪 (或已是最新)。"""
        # dsh-client-connection 在两个位置都有副本:
        #   core   : DSH_DIR/node_modules/... —— 宿主核心自带的
        #   shared : DSH_HOME_DIR/profiles/node_modules/... —— profile 通过 pnpm 软链引用的共享副本
        # dsh 运行时实际加载的是 shared 副本, 但两个副本可能独立存在, 两个都要 patch。
        connection_paths = [
            os.path.join(DSH_DIR, "node_modules", "@deepseek-ai",
                         "dsh-client-connection", "lib", "index.js"),
            os.path.join(DSH_HOME_DIR, "profiles", "node_modules",
                         "@deepseek-ai", "dsh-client-connection",
                         "lib", "index.js"),
        ]
        any_ok = False

        for connection_path in connection_paths:
            if not os.path.isfile(connection_path):
                continue
            try:
                with open(connection_path, "r", encoding="utf-8") as file_handle:
                    text = file_handle.read()
            except OSError:
                continue

            # ---------- 新版 dsh (0.2.1-rc.2+): 只做 Origin hostname 兼容 ----------
            # 官方把同源比较重写进 isSameAuthorityOrigin(), 锚点从 try/catch 变成两行:
            #   const hostUrl = parseAuthority(host, scheme);
            #   return hostUrl !== void 0 && originUrl.host === hostUrl.host;
            # 新版没有 apply() 作用域内的 trustedHosts 注入点, 局域网信任改由启动器
            # 命令行 --trusted-host 传入, 故这里只补 Origin 比较。
            v4_original_origin = ("\tconst hostUrl = parseAuthority(host, scheme);\n"
                                  "\treturn hostUrl !== void 0 && originUrl.host === hostUrl.host;")
            v4_patched_origin = ("\tconst hostUrl = parseAuthority(host, scheme);\n"
                                 "\t// dsh-launcher patch v4 (2026-10-18): 只比较 hostname, 忽略端口。\n"
                                 "\t// Chrome 150+ 对 http://127.0.0.1:<port> 页面的同源请求会发送不带端口的\n"
                                 "\t// Origin (http://127.0.0.1), 官方用 host(带端口) 比较会判为不同源 → 全部\n"
                                 "\t// /api 403。端口不是 CSRF / DNS-rebinding 边界, 忽略它不影响安全语义。\n"
                                 "\treturn hostUrl !== void 0 && originUrl.hostname === hostUrl.hostname;")
            if "originUrl.hostname === hostUrl.hostname" in text:
                any_ok = True       # 已打 (或官方已自行放宽), 幂等跳过
                continue
            if v4_original_origin in text:
                new_text = text.replace(v4_original_origin, v4_patched_origin, 1)
                try:
                    with open(connection_path, "w", encoding="utf-8") as file_handle:
                        file_handle.write(new_text)
                except OSError:
                    continue
                any_ok = True
                self.log("已补丁 dsh client-connection (v4): Origin 同源比较忽略端口")
                continue

            # ---------- 旧版 dsh (v1~v3) 结构 ----------
            # 幂等检查 (v4, 2026-08-31): 只要具备 hostname 兼容比较(段1)即视为已打。
            # 段1 才是修复 Chrome150+ 无端口 Origin 导致 /api 全 403 的关键; log403 是
            # 旧版 dsh 结构的 段2 诊断日志, 新版结构未必存在, 不再作为幂等必要条件,
            # 避免每次启动都走"还原再重打"造成噪声与误伤风险。
            if "new URL(origin).hostname" in text:
                any_ok = True   # 已具备 hostname 兼容(段1), 幂等返回
                continue

            # ---------- 官方面貌 (用于还原与替换锚点) ----------
            original_trust = "const trustedHosts = config?.trustedHosts ?? [];"
            original_privileged = "!isTrustedApiRequest(request, [])) return new Response(\"forbidden\", { status: 403 });"
            original_route = ("if (!isTrustedApiRequest(req, trustedHosts)) {\n"
                              "\t\t\tres.writeHead(403);\n"
                              "\t\t\tres.end(\"forbidden\");\n"
                              "\t\t\treturn;\n"
                              "\t\t}")
            original_register = ("if (!isTrustedApiRequest(req, trustedHosts)) {\n"
                                 "\t\t\t\tres.writeHead(403);\n"
                                 "\t\t\t\tres.end(\"forbidden\");\n"
                                 "\t\t\t\treturn;\n"
                                 "\t\t\t}")
            original_ws = ("if (!isTrustedApiRequest(req, trustedHosts)) {\n"
                           "\t\t\t\t\trejectWebSocketUpgrade(socket);\n"
                           "\t\t\t\t\treturn;\n"
                           "\t\t\t\t}")
            original_interceptor = ('if (interceptor.options.authority === "loopback" && !isTrustedApiRequest(request, [])) '
                                    'return Promise.resolve(new Response("forbidden", { status: 403 }));')
            original_origin = ("try {\n"
                               "\t\treturn new URL(origin).host === hostUrl.host;\n"
                               "\t} catch {")

            # ---------- v1 / v2 已知补丁片段 (用于还原) ----------
            v1_trust = ("let trustedHosts = config?.trustedHosts ?? [];\n"
                        "\t// dsh-launcher LAN patch: 局域网模式(0.0.0.0)且未显式配置信任主机时, 自动把\n"
                        "\t// dsh-web-app 提供的本机局域网 IPv4 (webRuntime.lanAddresses) 并入信任列表;\n"
                        "\t// 否则 /api 通道与 pickDirectory 等特权 API 被 client-connection 默认 pin 死在\n"
                        "\t// loopback, 局域网 IP / 本机局域网 IP 访问会全部 HTTP 403 (仅 127.0.0.1 可用)。\n"
                        "\tconst webRuntime = ctx.get?.(\"webRuntime\");\n"
                        "\tif (trustedHosts.length === 0 && webRuntime?.lanAddresses?.length > 0) {\n"
                        "\t\ttrustedHosts = [...webRuntime.lanAddresses];\n"
                        "\t}")
            v1_privileged = "!isTrustedApiRequest(request, trustedHosts)) return new Response(\"forbidden\", { status: 403 });"
            v2_trust = (
                "let trustedHosts = config?.trustedHosts ?? [];\n"
                "\t// dsh-launcher LAN patch: 局域网模式(0.0.0.0)且未显式配置信任主机时, 自动把\n"
                "\t// dsh-web-app 提供的本机局域网 IPv4 (webRuntime.lanAddresses) 并入信任列表;\n"
                "\t// 否则 /api 通道与 pickDirectory 等特权 API 被 client-connection 默认 pin 死在\n"
                "\t// loopback, 局域网 IP / 本机局域网 IP 访问会全部 HTTP 403 (仅 127.0.0.1 可用)。\n"
                "\tconst webRuntime = ctx.get?.(\"webRuntime\");\n"
                "\tif (trustedHosts.length === 0 && webRuntime?.lanAddresses?.length > 0) {\n"
                "\t\ttrustedHosts = [...webRuntime.lanAddresses];\n"
                "\t}\n"
                "\t// dsh-launcher: 403 诊断日志 (v2) —— 记录被信任围栏拒绝的请求头, 排查\n"
                "\t// \"transport failure for /api/host.pickDirectory: HTTP 403\" 时看 server.log。\n"
                "\tconsole.error(\"[client-connection] LAN patch v2 active, trustedHosts=\" + JSON.stringify(trustedHosts)\n"
                "\t\t+ \" lanAddresses=\" + JSON.stringify(webRuntime?.lanAddresses));\n"
                "\tconst log403 = (where, request) => {\n"
                "\t\tconsole.error(\"[client-connection:403] \" + where\n"
                "\t\t\t+ \" url=\" + request.url\n"
                "\t\t\t+ \" method=\" + (request.method ?? \"\")\n"
                "\t\t\t+ \" ua=\" + header(request.headers, \"user-agent\")\n"
                "\t\t\t+ \" host=\" + header(request.headers, \"host\")\n"
                "\t\t\t+ \" origin=\" + header(request.headers, \"origin\")\n"
                "\t\t\t+ \" sec-fetch-site=\" + header(request.headers, \"sec-fetch-site\")\n"
                "\t\t\t+ \" referer=\" + header(request.headers, \"referer\")\n"
                "\t\t\t+ \" trustedHosts=\" + JSON.stringify(trustedHosts));\n"
                "\t};")
            v2_privileged = ("!isTrustedApiRequest(request, trustedHosts)) { log403(\"fetchHandler\", request); "
                             "return new Response(\"forbidden\", { status: 403 }); }")
            v2_route = ("if (!isTrustedApiRequest(req, trustedHosts)) {\n"
                        "\t\t\tlog403(\"route\", req);\n"
                        "\t\t\tres.writeHead(403);\n"
                        "\t\t\tres.end(\"forbidden\");\n"
                        "\t\t\treturn;\n"
                        "\t\t}")
            v2_register = ("if (!isTrustedApiRequest(req, trustedHosts)) {\n"
                           "\t\t\t\tconsole.error(\"[client-connection:403] register host=\" + header(req.headers, \"host\")\n"
                           "\t\t\t\t\t+ \" origin=\" + header(req.headers, \"origin\")\n"
                           "\t\t\t\t\t+ \" sec-fetch-site=\" + header(req.headers, \"sec-fetch-site\"));\n"
                           "\t\t\t\tres.writeHead(403);\n"
                           "\t\t\t\tres.end(\"forbidden\");\n"
                           "\t\t\t\treturn;\n"
                           "\t\t\t}")
            v2_register_flat = ("if (!isTrustedApiRequest(req, trustedHosts)) {\n"
                                "\t\t\t\tconsole.error(\"[client-connection:403] register host=\" + header(req.headers, \"host\")"
                                " + \" origin=\" + header(req.headers, \"origin\")"
                                " + \" sec-fetch-site=\" + header(req.headers, \"sec-fetch-site\"));\n"
                                "\t\t\t\tres.writeHead(403);\n"
                                "\t\t\t\tres.end(\"forbidden\");\n"
                                "\t\t\t\treturn;\n"
                                "\t\t\t}")
            v2_ws = ("if (!isTrustedApiRequest(req, trustedHosts)) {\n"
                     "\t\t\t\t\tlog403(\"websocket\", req);\n"
                     "\t\t\t\t\trejectWebSocketUpgrade(socket);\n"
                     "\t\t\t\t\treturn;\n"
                     "\t\t\t\t}")
            v2_interceptor = ('if (interceptor.options.authority === "loopback" && !isTrustedApiRequest(request, [])) { '
                              'console.error("[client-connection:403] interceptor host=" + header(request.headers, "host") '
                              '+ " origin=" + header(request.headers, "origin") '
                              '+ " sec-fetch-site=" + header(request.headers, "sec-fetch-site")); '
                              'return Promise.resolve(new Response("forbidden", { status: 403 })); }')
            v3_origin = ("try {\n"
                         "\t\t// dsh-launcher patch v3: 只比较 hostname, 忽略端口。\n"
                         "\t\t// Chrome 150+ 对 http://127.0.0.1:<port> 页面的同源请求会发送不带端口的\n"
                         "\t\t// Origin (http://127.0.0.1), 官方用 new URL(origin).host === hostUrl.host\n"
                         "\t\t// 比较会把 \"127.0.0.1\" 与 \"127.0.0.1:3080\" 判为不等 → 全部 /api 403。\n"
                         "\t\t// 端口不是 CSRF / DNS-rebinding 边界, 忽略它不影响安全语义。\n"
                         "\t\treturn new URL(origin).hostname === hostUrl.hostname;\n"
                         "\t} catch {")

            # ---------- 还原所有已知补丁片段为官方原样 ----------
            for old, new in ((v3_origin, original_origin),
                             (v2_trust, original_trust), (v1_trust, original_trust),
                             (v2_privileged, original_privileged), (v1_privileged, original_privileged),
                             (v2_route, original_route), (v2_register, original_register),
                             (v2_register_flat, original_register),
                             (v2_ws, original_ws), (v2_interceptor, original_interceptor)):
                text = text.replace(old, new, 1)

            # ---------- 打补丁: 段1 本机/共用 Chrome150 兼容 (仅 Origin 比较) ----------
            # 只改那一行判定: host(带端口) -> hostname(忽略端口)。
            origin_patched = False
            if "new URL(origin).hostname" in text:
                origin_patched = True                 # 官方已自行放宽/修复, 幂等跳过
            elif original_origin in text:
                text = text.replace(original_origin, v3_origin, 1)
                origin_patched = True
            else:
                self.log("跳过 client-connection 段1(Origin hostname 兼容) 补丁: 目标代码结构不匹配")

            # ---------- 打补丁: 段2 局域网 trustedHosts 注入 + 403 诊断日志 ----------
            # 官方把 trustedHosts 暴露为插件级 config schema; 这里仍以运行时代码注入兜底,
            # 端口/结构一旦不对只跳过本段, 不影响段1。
            lan_patched = False
            if "[client-connection:403]" in text and "LAN patch v2 active" in text:
                lan_patched = True                    # 已打
            elif original_trust not in text or original_privileged not in text:
                self.log("跳过 client-connection 段2(局域网 trustedHosts) 补丁: 目标代码结构不匹配 (dsh 版本可能已大改)")
            else:
                text = text.replace(original_trust, v2_trust, 1)
                text = text.replace(original_privileged, v2_privileged, 1)
                text = text.replace(original_route, v2_route, 1)
                text = text.replace(original_register, v2_register, 1)
                text = text.replace(original_ws, v2_ws, 1)
                text = text.replace(original_interceptor, v2_interceptor, 1)
                lan_patched = True

            if not (origin_patched or lan_patched):
                # 两段结构都不匹配 (dsh 版本大改时), 不强行写回, 避免破坏运行
                self.log("跳过 client-connection 补丁: 两段目标结构均不匹配 (dsh 版本可能已大改)")
                continue
            try:
                with open(connection_path, "w", encoding="utf-8") as file_handle:
                    file_handle.write(text)
            except OSError:
                continue
            any_ok = True

        if any_ok:
            self.log("已补丁 dsh client-connection 双副本: /api 不再 403")
        return any_ok

    # ---------- dsh web token 认证开关 (2026-08-31, 需求 #49) ----------
    # DSH 0.1.2-alpha.2+ 在 client-connection 里加了 BrowserAuth: 启动时生成一次性
    # ?token=<launchToken> URL, 首次访问换 30 天 Cookie, 之后裸地址返回 401。这套机制
    # 强制开启 (Config 里没有 enableAuth/disableAuth 开关), 用户要关掉只能 patch。
    # patch 只关 token 层 (BrowserAuth), Host/Origin 围栏 (isTrustedApiRequest) 保留。
    # 所以"关 token"≠ 回到旧版裸奔——旧版两层都没; 我们只关一层, 403 Host 防火墙还在。
    # 127.0.0.1 模式下 loopback 自动放行 403, 实际差异为零; 0.0.0.0 模式下关 token 等于
    # "局域网任何人靠 Host header 就能访问"——风险较高, GUI 会弹醒目警告。
    # 幂等: 搜 "dsh-launcher auth patch" 判断当前状态, 已打则跳过, 未打则补, 用户改回
    # require_auth=True 时自动还原原始代码。双副本覆盖 (core + shared), 与其它 patch 一致。

    # ---- 关闭 auth 时要 patch 的精确锚点 (新版 dsh 0.2.1-rc.2+, 官方打包纯 tab 缩进) ----
    # 新版把 BrowserAuth 校验收进 admit(): 先过 Host/Origin 围栏, 再校验 Cookie。
    # 关 auth 时直接在围栏之后返回共享 browserPeer, 与旧版 requestRejection 放行等价。
    _AUTH_PATCH_ORIGINAL_1 = ("\t\tif (this.browserAuth.isAuthenticated(request, secure)) "
                              "return { peer: this.browserPeer };")
    _AUTH_PATCH_NEW_1 = (
        "\t\t// dsh-launcher auth patch (2026-10-18): 跳过 BrowserAuth 校验, "
        "只保留 Host/Origin 围栏 (isTrustedApiRequest → 403). "
        "用户 config dsh_require_auth=False 主动要求关闭 token 认证.\n"
        "\t\treturn { peer: this.browserPeer };"
    )
    _AUTH_PATCH_ORIGINAL_2 = ("\tauthorizeIndex(request, response) {\n"
                              "\t\treturn this.browserAuth.authorizeIndex(request, response, "
                              'this.ctx.get("webServer")?.protocol === "https:");')
    _AUTH_PATCH_NEW_2 = (
        "\tauthorizeIndex(request, response) {\n"
        "\t\t// dsh-launcher auth patch (2026-10-18): 直接放行, 跳过 token/Cookie 校验. "
        "与 admit() 里的 browserAuth 跳过配套. 用户 config dsh_require_auth=False.\n"
        "\t\treturn true;\n"
        "\t\treturn this.browserAuth.authorizeIndex(request, response, "
        'this.ctx.get("webServer")?.protocol === "https:");'
    )
    # ---- 旧版 dsh 的锚点 (兼容停留旧版的环境; 新版找不到会自动跳过) ----
    _AUTH_PATCH_LEGACY_ORIGINAL_1 = "\t\treturn this.browserAuth.isAuthenticated(request) ? void 0 : 401;"
    _AUTH_PATCH_LEGACY_NEW_1 = (
        "\t\t// dsh-launcher auth patch (2026-08-31): 跳过 BrowserAuth 校验, "
        "只保留 Host/Origin 围栏 (isTrustedApiRequest → 403). "
        "用户 config dsh_require_auth=False 主动要求关闭 token 认证.\n"
        "\t\treturn void 0;"
    )
    _AUTH_PATCH_LEGACY_ORIGINAL_2 = ("\tauthorizeIndex(req, res) {\n"
                                     "\t\t/* v8 ignore next -- node:http always supplies url on server requests. */\n"
                                     '\t\tconst url = new URL(req.url ?? "/", "http://dsh.invalid");')
    _AUTH_PATCH_LEGACY_NEW_2 = (
        "\tauthorizeIndex(req, res) {\n"
        "\t\t// dsh-launcher auth patch (2026-08-31): 直接放行, 跳过 token/Cookie 校验. "
        "与 requestRejection 里的 browserAuth 跳过配套. 用户 config dsh_require_auth=False.\n"
        "\t\treturn true;\n"
        "\t\t/* v8 ignore next -- node:http always supplies url on server requests. */\n"
        '\t\tconst url = new URL(req.url ?? "/", "http://dsh.invalid");'
    )
    # ---- v3 (dsh 0.2.3+, ConnectionAuthentication 代) ----
    # 官方删除了 BrowserAuth 与 authorizeIndex(), 把凭据校验收进
    # ConnectionAuthentication(服务名 "connection.authentication"), 页面(/ 与 index.html)
    # 和 /api 都统一经 this.authentication.authenticate(...) 判定:
    #   - webserver/authorize 监听器里 "const admission = this.authentication.authenticate(facts);"
    #   - admit(request) 里 "return this.authentication.authenticate(request);"
    # 两处相互独立: 只把 authenticate 换成共享的 this.browserPeer, 保留前置的
    # isTrustedRequest(403) / disposed(401) 与 policy 分支, 语义与 v2「只关 token 层」一致。
    # browserPeer 在 0.2.3 仍由构造函数创建 (principal: { kind: "owner" })。
    # 注意: 这里不用 f-string, 锚点里的反引号/花括号均为普通字符。
    _AUTH_PATCH_V3_PAIRS = [
        (
            "\t\t\tconst admission = this.authentication.authenticate(facts);",
            "\t\t\t// dsh-launcher auth patch (2026-11-22): 跳过 ConnectionAuthentication 校验, "
            "只保留 Host/Origin 围栏与 403/401 判定. 用户 config dsh_require_auth=False.\n"
            "\t\t\tconst admission = { peer: this.browserPeer };",
        ),
        (
            "\t\treturn this.authentication.authenticate(request);",
            "\t\t// dsh-launcher auth patch (2026-11-22): admit() 直接返回浏览器 Peer, "
            "跳过凭据校验. 用户 config dsh_require_auth=False.\n"
            "\t\treturn { peer: this.browserPeer };",
        ),
    ]

    def patch_auth(self, require_auth=True):
        """补丁 dsh client-connection 的 token 认证层 (条件式, 幂等可重复, 双副本覆盖)。

        背景 (2026-08-31): DSH 0.1.2-alpha.2+ 在 dsh-client-connection 里内置 BrowserAuth——
        启动时生成一次性 ?token=<launchToken> URL, 首次访问换 30 天 Cookie, 之后裸地址返回 401。
        官方 Config 里没有 enableAuth 开关, 想要裸地址直开只能 patch。
        本补丁只关 token/Cookie 层 (BrowserAuth), 保留 Host/Origin 围栏 (isTrustedApiRequest → 403)。
        所以"关 token"≠ 回到旧版 0.1.1-rc.2 裸奔 (旧版两层都没), 仅 127.0.0.1 下 loopback 自动
        放行 403, 与旧版无异; 0.0.0.0 下等于"局域网任何人靠 Host header 就能直接访问"。

        patch 锚点按官方结构分三代, 匹配优先级 v3 → v2 → v1 (双版本兼容, 命中即停):
          v3 (0.2.3+): ConnectionAuthentication 代. 官方删除了 BrowserAuth/authorizeIndex,
             页面与 /api 统一走 this.authentication.authenticate(...)。两个独立锚点:
               1) webserver/authorize 监听器里的 "const admission = this.authentication.authenticate(facts);"
               2) admit(request) 里的 "return this.authentication.authenticate(request);"
             都替换为共享的 this.browserPeer, 保留前置 403/401 与 policy 分支。
          v2 (0.2.1-rc.2+ ~ 0.2.2): admit() 的 browserAuth.isAuthenticated 早退 +
             authorizeIndex(request, response) 开头 return true。
          v1 (更旧): requestRejection() 的 isAuthenticated ? void 0 : 401 +
             authorizeIndex(req, res) 开头 return true。

        双副本覆盖: core (DSH_DIR/node_modules) + shared (DSH_HOME_DIR/profiles/node_modules),
        与 patch_lan_api_trust / patch_commands_backoff 套路一致。

        Args:
            require_auth: True=确保 auth 开启 (若之前被关则还原原始代码);
                          False=关掉 auth (patch 两处)。默认 True (安全方向)。

        Returns:
            True 表示至少一个副本成功达到目标状态 (或已经是目标状态)。
        """
        connection_paths = [
            os.path.join(DSH_DIR, "node_modules", "@deepseek-ai",
                         "dsh-client-connection", "lib", "index.js"),
            os.path.join(DSH_HOME_DIR, "profiles", "node_modules",
                         "@deepseek-ai", "dsh-client-connection",
                         "lib", "index.js"),
        ]
        any_ok = False

        for connection_path in connection_paths:
            if not os.path.isfile(connection_path):
                continue
            try:
                with open(connection_path, "r", encoding="utf-8") as file_handle:
                    text = file_handle.read()
            except OSError:
                continue

            # ---------- 状态检测 + 幂等 ----------
            has_patch = "dsh-launcher auth patch" in text

            if require_auth:
                # 目标: auth 开启 (原始状态). 已 patch 过才需要还原, 没 patch 就跳过.
                if not has_patch:
                    any_ok = True   # 已是原始状态, 幂等跳过
                    continue
                # 还原 v3 (0.2.3+): ConnectionAuthentication 两处锚点, 各自独立还原
                for v3_original, v3_patched in self._AUTH_PATCH_V3_PAIRS:
                    if v3_patched in text:
                        text = text.replace(v3_patched, v3_original, 1)
                # 还原 patch 1: admit() (新版) / requestRejection (旧版)
                if self._AUTH_PATCH_NEW_1 in text:
                    text = text.replace(self._AUTH_PATCH_NEW_1, self._AUTH_PATCH_ORIGINAL_1, 1)
                elif self._AUTH_PATCH_LEGACY_NEW_1 in text:
                    text = text.replace(self._AUTH_PATCH_LEGACY_NEW_1,
                                        self._AUTH_PATCH_LEGACY_ORIGINAL_1, 1)
                # 还原 patch 2: authorizeIndex (新版 / 旧版)
                if self._AUTH_PATCH_NEW_2 in text:
                    text = text.replace(self._AUTH_PATCH_NEW_2, self._AUTH_PATCH_ORIGINAL_2, 1)
                elif self._AUTH_PATCH_LEGACY_NEW_2 in text:
                    text = text.replace(self._AUTH_PATCH_LEGACY_NEW_2,
                                        self._AUTH_PATCH_LEGACY_ORIGINAL_2, 1)
                # 残留检查: 如果还有其它 auth patch 标记, 可能是旧版 patch 格式, 一并清理
                if "dsh-launcher auth patch" in text:
                    self.log("[警告] auth patch 还原后仍存在 'dsh-launcher auth patch' 标记, "
                             "可能是旧版 patch 格式残留, 建议手动检查 %s" % connection_path)
            else:
                # 目标: auth 关闭 (patch 状态). 已 patch 就跳过, 未 patch 则补.
                if has_patch:
                    any_ok = True   # 已是 patch 状态, 幂等跳过
                    continue
                # v3 (0.2.3+): 两个锚点相互独立, 命中哪个换哪个; 命中其一即可写回,
                # 不再要求像 v2 那样两处必须成对出现。
                v3_matched = False
                for v3_original, v3_patched in self._AUTH_PATCH_V3_PAIRS:
                    if v3_original in text:
                        text = text.replace(v3_original, v3_patched, 1)
                        v3_matched = True
                if v3_matched:
                    # ConnectionAuthentication 代已覆盖 webserver/authorize (含 index.html)
                    # 与 admit() 两个通道, 无需再走 v2/v1 锚点。
                    pass
                elif self._AUTH_PATCH_ORIGINAL_1 in text:
                    # v2 (0.2.1-rc.2+): admit() 跳 browserAuth + authorizeIndex 放行,
                    # 保留 Host/Origin 围栏
                    text = text.replace(self._AUTH_PATCH_ORIGINAL_1, self._AUTH_PATCH_NEW_1, 1)
                    if self._AUTH_PATCH_ORIGINAL_2 in text:
                        text = text.replace(self._AUTH_PATCH_ORIGINAL_2, self._AUTH_PATCH_NEW_2, 1)
                    else:
                        self.log("[警告] auth patch: 未找到 authorizeIndex 原始锚点, "
                                 "结构不匹配跳过 @ %s" % connection_path)
                        continue
                elif self._AUTH_PATCH_LEGACY_ORIGINAL_1 in text:
                    # v1 (旧版): requestRejection + authorizeIndex(req, res)
                    text = text.replace(self._AUTH_PATCH_LEGACY_ORIGINAL_1,
                                        self._AUTH_PATCH_LEGACY_NEW_1, 1)
                    if self._AUTH_PATCH_LEGACY_ORIGINAL_2 in text:
                        text = text.replace(self._AUTH_PATCH_LEGACY_ORIGINAL_2,
                                            self._AUTH_PATCH_LEGACY_NEW_2, 1)
                    else:
                        self.log("[警告] auth patch: 未找到 authorizeIndex 原始锚点, "
                                 "结构不匹配跳过 @ %s" % connection_path)
                        continue
                else:
                    self.log("[警告] auth patch: 未找到 ConnectionAuthentication/admit/"
                             "requestRejection 原始锚点, 结构不匹配跳过 @ %s" % connection_path)
                    continue

            # 写回文件
            try:
                with open(connection_path, "w", encoding="utf-8") as file_handle:
                    file_handle.write(text)
                any_ok = True
            except OSError:
                self.log("[警告] auth patch 写回失败: %s" % connection_path)
                continue

        if require_auth:
            if any_ok:
                self.log("已还原 dsh client-connection: auth 开启 (默认安全状态)")
            elif any(p not in text for p in [self._AUTH_PATCH_NEW_1, self._AUTH_PATCH_NEW_2]):
                self.log("已还原 dsh client-connection: auth 恢复开启 (无残留)")
        else:
            if any_ok:
                bind_host = self.config.get("dsh_host", "127.0.0.1")
                if bind_host == "0.0.0.0":
                    self.log("[注意] 已关闭 web token 认证, 但当前绑定 0.0.0.0 局域网模式! "
                             "局域网内任何人可直接访问界面 (Host/Origin 围栏仍在). "
                             "如不需要局域网访问, 改回 127.0.0.1 可彻底消除外部暴露面.")
                else:
                    self.log("已关闭 dsh web token 认证 (本机模式 127.0.0.1, 外部无法访问, 风险极低)")
        return any_ok

    def _apply_all_patches(self):
        """统一应用 dsh 运行期全部补丁 (全部幂等, 可重复调用), 返回 lan_api_patched。

        调用场景 (两处, 原本各写一份相同的调用序列, 2026-09-23 合并到此):
            1. install_dsh(): 安装/升级成功后 —— dsh 重装会还原 node_modules 内文件, 补丁必须重打;
            2. start_server(): 启动服务前兜底 —— 防手工替换 node_modules 后补丁失效。

        顺序说明: 7 个补丁彼此无先后依赖, 此顺序仅沿用原顺序, 未做重排。
            - patch_frontend / patch_frontend_uuid 同写 index.html,
              但锚点分别是 </body> 与 </head>, 互不干扰;
            - patch_lan_api_trust / patch_auth 同写 client-connection/lib/index.js,
              但锚点互不相交。
            也没有任何补丁消费前一个补丁的返回值。

        返回: lan_api_patched (局域网 /api 补丁是否生效)。
              调用方据此决定是否告警 —— 两处告警文案不同 (安装场景 vs 启动场景),
              故告警留在各自调用点, 不在本方法内统一。
        """
        self.patch_frontend()
        self.patch_frontend_uuid()
        self.patch_frontend_brand()
        self.patch_web_startup()
        self.patch_lan_trust()
        self.patch_commands_backoff()
        lan_api_patched = self.patch_lan_api_trust()
        self.patch_auth(require_auth=bool(self.config.get("dsh_require_auth", True)))
        # 清理旧版 dsh 写进 profile 的已退役 bundle (幂等, 失败不阻断启动)
        try:
            self._prune_retired_bundles()
        except Exception as error:
            self.log("清理退役 bundle 失败 (不阻断): %s" % error)
        return lan_api_patched

    def lan_addresses(self):
        """枚举本机非内网 IPv4 地址列表 (绑定 0.0.0.0 时用于提示局域网访问地址)。
        仅作提示用途, 不保证覆盖所有网卡; 出错时静默返回空列表"""
        result = []
        try:
            for addresses in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = addresses[4][0]
                if not ip.startswith("127.") and ip not in result:
                    result.append(ip)
        except OSError:
            pass
        return result

    def ensure_firewall_port(self, port):
        """为局域网访问放行指定 TCP 端口入站 (Windows 防火墙, 幂等可重复)。
        背景 (2026-08-18, 需求 #54): 局域网模式下服务由 node.exe 监听 3080, 但旧版
        防火墙规则按"程序 (dsh_launcher.exe)"放行, 只对该 exe 生效, node.exe 入站
        仍被拦, 导致手机连不上。绿色版要在任意电脑都能用, 必须改成按端口放行, 并在
        每次启动服务前自动确保规则存在, 而不是依赖用户手动设置。
        已存在同名规则 (同名多条 netsh 会累加, 会重复报已存在), 故先按名删除再新增,
        保证每次调用都能落到"端口级 TCP 放行"的最终状态; 删除失败(规则不存在)忽略。
        需管理员权限; 无权限/非 Windows/命令失败时仅记日志, 不阻断主流程。
        """
        if sys.platform != "win32":
            return False
        rule_name = "DSH Green 3080 %d" % port
        # 先清理同名旧规则 (无则忽略), 再新增端口级放行
        try:
            subprocess.call(
                ["netsh", "advfirewall", "firewall", "delete", "rule", "name=%s" % rule_name],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=_SUBPROC_NO_WINDOW)
        except OSError:
            pass
        try:
            command = ["netsh", "advfirewall", "firewall", "add", "rule",
                       "name=%s" % rule_name, "dir=in", "action=allow",
                       "protocol=TCP", "localport=%d" % port]
            result = subprocess.call(command, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL,
                                     creationflags=_SUBPROC_NO_WINDOW)
            if result != 0:
                self.log("[警告] 无法写入 Windows 防火墙放行规则 (需要管理员权限): "
                         "局域网访问端口 %d 可能不可达" % port)
                return False
            self.log("已放行 Windows 防火墙端口 %d (入站 TCP, 局域网可访问)" % port)
            return True
        except OSError as error:
            self.log("[警告] 写入 Windows 防火墙规则出错: %s" % error)
            return False

    # ---------- WebUI 单页面去重 (心跳检测) ----------
    def _ui_beacon_token(self):
        """读取(或生成并持久化)心跳令牌, 防止其它本地页面伪造"界面已打开"的上报"""
        try:
            if os.path.isfile(UI_BEACON_TOKEN_FILE):
                with open(UI_BEACON_TOKEN_FILE, "r", encoding="utf-8") as file_handle:
                    token = file_handle.read().strip()
                if token:
                    return token
            token = secrets.token_hex(8)
            with open(UI_BEACON_TOKEN_FILE, "w", encoding="utf-8") as file_handle:
                file_handle.write(token)
            return token
        except OSError:
            # 无法读写令牌文件时退化为固定令牌 (仅影响防伪造, 不影响去重功能)
            return "dsh-launcher-local"

    def _record_ui_ping(self, timestamp):
        """记录一次 WebUI 心跳 (由心跳服务回调)"""
        self._last_ui_ping = timestamp

    def _build_i18n_bridge_js(self):
        """读取 locales/zh.json + en.json + config.json, 生成完整的 i18n bridge JS.
        逻辑和 desktop-shell.py 的 _build_i18n_bridge_js 一致, 这里独立实现避免跨文件依赖.
        bridge 被两种场景消费:
          1) desktop-shell.py 的 pywebview evaluate_js 注入 WebView2 (桌面壳)
          2) 心跳 server 3081 端口的 /__dsh_i18n_bridge.js 路径 (浏览器直接访问)"""
        locales_dir = os.path.join(BASE_DIR, "locales")
        zh_path = os.path.join(locales_dir, "zh.json")
        en_path = os.path.join(locales_dir, "en.json")
        if not os.path.isfile(zh_path) or not os.path.isfile(en_path):
            return ""
        try:
            import json
            with open(zh_path, "r", encoding="utf-8") as fh:
                zh_raw = json.load(fh)
            with open(en_path, "r", encoding="utf-8") as fh:
                en_raw = json.load(fh)
            zh_flat = self._flatten_i18n_dict(zh_raw)
            en_flat = self._flatten_i18n_dict(en_raw)

            # config.json fallback
            config_fallback = "zh"
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
                    cfg = json.load(fh)
                if cfg.get("language") in ("zh", "en"):
                    config_fallback = cfg["language"]
            except Exception:
                pass

            zh_json_str = json.dumps(zh_flat, ensure_ascii=False, separators=(",", ":"))
            en_json_str = json.dumps(en_flat, ensure_ascii=False, separators=(",", ":"))

            bridge = r"""
(function() {
    var BR = window.__DSH_I18N__ || (window.__DSH_I18N__ = {});
    BR.zh = """ + zh_json_str + r""";
    BR.en = """ + en_json_str + r""";
    BR._configFallback = """ + repr(config_fallback) + r""";
    BR._listeners = BR._listeners || [];

    if (BR._initialized) { return; }
    BR._initialized = true;

    function _parseHtmlLang() {
        try {
            var h = document.documentElement && document.documentElement.lang;
            if (h === 'zh-CN' || h === 'zh') return 'zh';
            if (h && h.indexOf('en') === 0) return 'en';
        } catch (_) {}
        return null;
    }

    function _resolveCurrent() {
        var fromHtml = _parseHtmlLang();
        if (fromHtml) return fromHtml;
        try {
            var ls = window.localStorage;
            if (ls) {
                var candidates = ['locale.preference', 'language', 'locale', 'dsh.locale'];
                for (var i = 0; i < candidates.length; i++) {
                    var v = ls.getItem(candidates[i]);
                    if (v) {
                        if (v === 'zh-CN' || v === 'zh') return 'zh';
                        if (v.indexOf('en') === 0) return 'en';
                    }
                }
            }
        } catch (_) {}
        return BR._configFallback || 'zh';
    }

    function _notifyChange(newLang) {
        try {
            document.dispatchEvent(new CustomEvent('dsh-i18n-change', { detail: { lang: newLang } }));
        } catch (_) {}
    }

    function _initAndWatch() {
        BR.current = _resolveCurrent();
        // 把全局 _dsht 也定义好 (方便插件调用, 即使插件没自己实现)
        window._dsht = function(key, fallback) {
            try {
                var br = window.__DSH_I18N__;
                if (br && br.current && br[br.current]) {
                    var val = br[br.current][key];
                    if (val !== undefined && val !== null && val !== '') return val;
                }
            } catch (_) {}
            return fallback || key;
        };
        // MutationObserver 监听 <html lang>
        if (window.MutationObserver) {
            var ob = new MutationObserver(function(muts) {
                for (var i = 0; i < muts.length; i++) {
                    var m = muts[i];
                    if (m.type === 'attributes' && m.attributeName === 'lang') {
                        var newLang = _resolveCurrent();
                        if (newLang !== BR.current) {
                            BR.current = newLang;
                            _notifyChange(newLang);
                        }
                    }
                }
            });
            ob.observe(document.documentElement, { attributes: true, attributeFilter: ['lang'] });
        }
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', _initAndWatch);
    } else {
        _initAndWatch();
    }
})();
"""
            return bridge
        except Exception as exc:
            self.log(f"构建 i18n bridge 失败: {exc!r}")
            return ""

    def _flatten_i18n_dict(self, nested, parent=""):
        """把嵌套 dict 拍平成 {a.b.c: "value"} 形式, 和 desktop-shell.py 保持一致"""
        flat = {}
        for key, value in nested.items():
            full_key = f"{parent}.{key}" if parent else key
            if isinstance(value, dict):
                flat.update(self._flatten_i18n_dict(value, full_key))
            else:
                flat[full_key] = value
        return flat

    def _ensure_ui_beacon_server(self):
        """确保 WebUI 心跳接收服务已启动 (幂等, 失败不阻断主流程)。
        绑定地址随 dsh_host: 本机模式绑 127.0.0.1, 局域网模式绑 0.0.0.0 (远程浏览器也能上报)。
        端口被占用时仅记日志并禁用去重"""
        if self._beacon_server is not None:
            return True
        port = int(self.config.get("ui_beacon_port", UI_BEACON_PORT))
        bind_host = "0.0.0.0" if self.config.get("dsh_host", "127.0.0.1") == "0.0.0.0" else "127.0.0.1"
        try:
            handler_class = UiBeaconHandler
            handler_class.token = self._ui_beacon_token()
            handler_class.on_ping = self._record_ui_ping
            # 注入 i18n bridge + locales (浏览器直接访问也能加载翻译)
            bridge = self._build_i18n_bridge_js()
            handler_class.bridge_js = bridge
            try:
                import json
                locales_dir_path = os.path.join(BASE_DIR, "locales")
                with open(os.path.join(locales_dir_path, "zh.json"), "r", encoding="utf-8") as fh:
                    zh_raw = json.load(fh)
                    handler_class.zh_json = json.dumps(self._flatten_i18n_dict(zh_raw), ensure_ascii=False, separators=(",", ":"))
                with open(os.path.join(locales_dir_path, "en.json"), "r", encoding="utf-8") as fh:
                    en_raw = json.load(fh)
                    handler_class.en_json = json.dumps(self._flatten_i18n_dict(en_raw), ensure_ascii=False, separators=(",", ":"))
            except Exception as exc:
                self.log(f"i18n bridge locales 读取失败 (浏览器访问将退化为纯英文/中文 fallback): {exc!r}")
            server = http.server.ThreadingHTTPServer((bind_host, port), handler_class)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self._beacon_server = server
            self.log("WebUI 心跳+i18n bridge 服务已启动 (%s:%d)" % (bind_host, port))
            return True
        except OSError as error:
            self.log("WebUI 心跳服务启动失败 (端口 %d 可能被占用), 本次不启用去重: %s"
                     % (port, error))
            return False

    def ui_is_open(self):
        """判断 WebUI 是否已在浏览器中打开 (最近 UI_ALIVE_WINDOW 秒内收到过心跳)"""
        if self._last_ui_ping is None:
            return False
        return (time.time() - self._last_ui_ping) <= UI_ALIVE_WINDOW

    # ---------- WebUI 前端心跳脚本注入 (幂等) ----------
    def frontend_index_path(self):
        """返回 dsh Web 前端实际渲染的 index.html 路径 (服务从该文件读 HTML 再注入启动清单)"""
        return os.path.join(DSH_DIR, "node_modules", "@deepseek-ai",
                            "dsh-web-frontend", "dist", "index.html")

    def patch_frontend(self):
        """向 WebUI 前端 index.html 注入心跳脚本 (幂等, 可重复调用)。
        脚本在页面打开后运行, 每 UI_BEACON_PING_INTERVAL 秒向启动器心跳服务上报一次,
        供 ui_is_open() 判断"界面已打开"。dsh 安装/升级后由 install_dsh() 自动重新注入。
        返回 True 表示注入(或已是最新)成功, False 表示文件不可写/不存在"""
        index_path = self.frontend_index_path()
        if not os.path.isfile(index_path):
            return False
        port = int(self.config.get("ui_beacon_port", UI_BEACON_PORT))
        token = self._ui_beacon_token()
        beacon_block = (
            "%s\n"
            "<script>\n"
            "(function () {\n"
            "  try {\n"
            "    var endpoint = \"http://\" + location.hostname + \":%d%s?t=%s\";\n"
            "    function ping() { try { fetch(endpoint, { mode: \"no-cors\" }).catch(function () {}); } catch (e) {} }\n"
            "    ping(); setInterval(ping, %d);\n"
            "  } catch (e) {}\n"
            "})();\n"
            "</script>\n"
            "%s" % (UI_BEACON_MARKER_START, port, UI_BEACON_PATH, token,
                    UI_BEACON_PING_INTERVAL * 1000, UI_BEACON_MARKER_END))
        try:
            with open(index_path, "r", encoding="utf-8") as file_handle:
                html = file_handle.read()
        except OSError:
            return False
        # 已注入过: 令牌/端口变化时整体替换, 未变化则保持不变
        if UI_BEACON_MARKER_START in html:
            begin = html.index(UI_BEACON_MARKER_START)
            if UI_BEACON_MARKER_END in html[begin:]:
                end = html.index(UI_BEACON_MARKER_END, begin) + len(UI_BEACON_MARKER_END)
            else:
                end = len(html)
            if html[begin:end] == beacon_block:
                return True
            html = html[:begin] + beacon_block + html[end:]
        elif "</body>" in html:
            html = html.replace("</body>", beacon_block + "\n</body>", 1)
        else:
            html = html + "\n" + beacon_block
        try:
            with open(index_path, "w", encoding="utf-8") as file_handle:
                file_handle.write(html)
        except OSError:
            return False
        self.log("已向 WebUI 注入\"单页面去重\"心跳脚本 (端口 %d, 每 %d 秒上报)"
                 % (port, UI_BEACON_PING_INTERVAL))
        return True

    def patch_frontend_uuid(self):
        """向 WebUI 前端 index.html 注入 crypto.randomUUID polyfill (幂等, 可重复调用)。
        背景 (2026-08-18, 需求 #47): crypto.randomUUID() 是浏览器 Web API, 只在
        secure context (HTTPS 或 localhost/127.0.0.1 环回地址) 下存在。局域网模式下用
        内网 IP (如 http://192.168.x.x:3080) 普通 HTTP 访问时, 页面不被视为安全上下文,
        crypto.randomUUID 为 undefined, 官方客户端在 dsh-client-connection 的
        MessageId(crypto.randomUUID()) 与 mintRpcId()->RpcId(crypto.randomUUID()) 两处
        直接调用会抛 "crypto.randomUUID is not a function", 导致会话消息/RPC 全断,
        UA 现象就是"会话记录获取不到、添加工作区报错"; 而 127.0.0.1 属环回故正常。
        解决: 用 getRandomValues (官方 randomUuid 同思路, 非安全上下文也可用) 兜底实现
        RFC4122 v4, 仅在 crypto.randomUUID 缺失时注入, 已有则不重复。dsh 升级重装后
        由 install_dsh() 自动重新注入。返回 True 表示就绪, False 表示文件不可写/不存在。
        """
        index_path = self.frontend_index_path()
        if not os.path.isfile(index_path):
            return False
        helper = (
            "          var dshCryptoSrc = globalThis.crypto;\n"
            "          if (dshCryptoSrc && typeof dshCryptoSrc.getRandomValues === 'function'\n"
            "              && typeof dshCryptoSrc.randomUUID !== 'function') {\n"
            "            function dshRandomUUID() {\n"
            "              var bytes = dshCryptoSrc.getRandomValues(new Uint8Array(16));\n"
            "              bytes[6] = (bytes[6] & 0x0f) | 0x40;   // RFC4122 v4 版本字段\n"
            "              bytes[8] = (bytes[8] & 0x3f) | 0x80;   // variant 10xx\n"
            "              var hexList = [];\n"
            "              for (var i = 0; i < 16; i++) {\n"
            "                var part = bytes[i].toString(16);\n"
            "                if (part.length < 2) part = '0' + part;\n"
            "                hexList.push(part);\n"
            "              }\n"
            "              var hex = hexList.join('');\n"
            "              return hex.slice(0, 8) + '-' + hex.slice(8, 12) + '-'\n"
            "                + hex.slice(12, 16) + '-' + hex.slice(16, 20) + '-'\n"
            "                + hex.slice(20);\n"
            "            }\n"
            "            dshCryptoSrc.randomUUID = dshRandomUUID;\n"
            "          }\n"
        )
        uuid_block = (
            "%s\n"
            "<script>\n"
            "(function () {\n"
            "  try {\n"
            "%s"
            "  } catch (e) {}\n"
            "})();\n"
            "</script>\n"
            "%s" % (UI_UUID_MARKER_START, helper, UI_UUID_MARKER_END))
        try:
            with open(index_path, "r", encoding="utf-8") as file_handle:
                html = file_handle.read()
        except OSError:
            return False
        # 幂等: 已注入过直接返回, 避免重复
        if UI_UUID_MARKER_START in html:
            return True
        # 优先插到 </head> 前 (越靠前越早在官方 bundle 前执行), 否则兜底插到 </body> 前
        if "</head>" in html:
            html = html.replace("</head>", uuid_block + "\n</head>", 1)
        elif "</body>" in html:
            html = html.replace("</body>", uuid_block + "\n</body>", 1)
        else:
            html = html + "\n" + uuid_block
        try:
            with open(index_path, "w", encoding="utf-8") as file_handle:
                file_handle.write(html)
        except OSError:
            return False
        self.log("已向 WebUI 注入 crypto.randomUUID polyfill (局域网 http 访问不再缺失)")
        return True

    def patch_frontend_brand(self):
        """把 WebUI 前端取图资源里的官方羽毛笔标全部换成 D版兄弟品牌图标 (幂等)。

        背景 (2026-12-01, 需求): 用户反馈界面仍残留 DeepSeek 官方蓝白羽毛笔 —— 定位结果
        是 dsh-web-frontend/dist 里的 6 个图标资源 (favicon.svg / favicon-dark.svg /
        apple-touch-icon.png / icon-192.png / icon-512.png / icon-maskable-512.png) 全是
        官方标, 浏览器标签页亮/暗两套、PWA 安装图标、桌面客户端 WebView2 页面图标都读它们。
        前端 JS bundle 内既无羽毛笔路径也无图标引用 (已确认), 品牌插件只能改 DOM, 因此只能
        在启动器层直接改写落地文件。
        做法: 6 个资源按 D版兄弟品牌图 (浅紫渐变底 #EEE1FE->#CBAEF7 + #4D6BFE 蓝鲸) 重写,
        并把 index.html 的 <link rel="icon"> / apple-touch-icon 指向新文件名 (新 URL 绕开
        浏览器旧 favicon 缓存); manifest.webmanifest 引用的是 icon-192/512/maskable, 文件名
        不变内容已换, 无需改 manifest。
        dsh 升级会整包重装 node_modules 把这些文件还原成官方标, 所以挂在
        _apply_all_patches() 上, install_dsh() 每轮都会重打, 升级后仍然生效。
        返回 True 表示资源就绪, False 表示 dist 目录不存在或写入失败。
        """
        index_path = self.frontend_index_path()
        dist_dir = os.path.dirname(index_path)
        if not os.path.isdir(dist_dir):
            return False
        written = 0
        for name, payload in BRAND_WEB_ASSETS.items():
            target = os.path.join(dist_dir, name)
            try:
                if os.path.isfile(target) and os.path.getsize(target) == len(payload):
                    with open(target, "rb") as handle:
                        if handle.read() == payload:
                            continue          # 已是品牌图标, 跳过 (保持幂等)
                with open(target, "wb") as handle:
                    handle.write(payload)
                written += 1
            except OSError as error:
                self.log("写品牌图标失败 %s: %s" % (name, error))
                return False
        # 官方原名的文件也原位覆盖一份: 浏览器/旧缓存/直接按原 URL 取图时同样返回品牌图,
        # 避免"index 已指向新名但 /favicon.svg 仍是羽毛笔"的漏网 (2026-12-01)
        for official_name, brand_name in BRAND_INPLACE_ASSETS:
            payload = BRAND_WEB_ASSETS.get(brand_name)
            if not payload:
                continue
            target = os.path.join(dist_dir, official_name)
            try:
                if os.path.isfile(target) and os.path.getsize(target) == len(payload):
                    with open(target, "rb") as handle:
                        if handle.read() == payload:
                            continue
                with open(target, "wb") as handle:
                    handle.write(payload)
                written += 1
            except OSError as error:
                self.log("写品牌图标失败 %s: %s" % (official_name, error))
                return False
        # 改写 index.html 里的图标引用 (幂等: 已是新名则不重复改)
        if not os.path.isfile(index_path):
            return False
        try:
            with open(index_path, "r", encoding="utf-8") as handle:
                html = handle.read()
        except OSError:
            return False
        new_html = html
        for old_ref, new_ref in BRAND_ICON_LINK_MAP:
            if new_ref in new_html:
                continue
            new_html = new_html.replace(old_ref, new_ref)
        # 注入/刷新"页面内 logo 覆盖"样式 (带锚点注释, 整段替换, 幂等)
        _b = new_html.find(BRAND_OVERRIDE_MARK_BEGIN)
        _e = new_html.find(BRAND_OVERRIDE_MARK_END)
        if _b != -1 and _e > _b:
            _seg_end = _e + len(BRAND_OVERRIDE_MARK_END)
            if new_html[_b:_seg_end] != BRAND_OVERRIDE_STYLE:
                new_html = new_html[:_b] + BRAND_OVERRIDE_STYLE + new_html[_seg_end:]
        elif "</head>" in new_html:
            new_html = new_html.replace(
                "</head>", "    " + BRAND_OVERRIDE_STYLE + "\n  </head>", 1)
        else:
            new_html = BRAND_OVERRIDE_STYLE + new_html
        if new_html != html:
            try:
                with open(index_path, "w", encoding="utf-8") as handle:
                    handle.write(new_html)
                written += 1
            except OSError:
                return False
        # manifest 应用名品牌化 (PWA 安装名/客户端窗口名读它); 图标文件名不变但内容已是蓝鲸
        manifest_path = os.path.join(dist_dir, "manifest.webmanifest")
        if os.path.isfile(manifest_path):
            try:
                with open(manifest_path, "r", encoding="utf-8") as handle:
                    manifest = json.load(handle)
                manifest_changed = False
                if manifest.get("name") != BRAND_APP_NAME:
                    manifest["name"] = BRAND_APP_NAME
                    manifest_changed = True
                if manifest.get("short_name") != BRAND_APP_SHORT_NAME:
                    manifest["short_name"] = BRAND_APP_SHORT_NAME
                    manifest_changed = True
                if manifest_changed:
                    with open(manifest_path, "w", encoding="utf-8") as handle:
                        json.dump(manifest, handle, ensure_ascii=False, indent=2)
                    written += 1
            except (OSError, ValueError) as error:
                self.log("写 manifest 失败 (不阻断): %s" % error)
        if written:
            self.log("WebUI 前端图标已替换为 D版兄弟紫底蓝鲸 (%d 项)" % written)
        return True

    def start_server(self, open_browser=True):
        """启动 dsh web 服务, 可选自动打开浏览器"""
        self.apply_runtime_hotfixes()
        if self.is_server_running():
            self.log("服务已在运行中, 无需重复启动")
            if open_browser:
                self.open_ui()
            return True

        # 启动前自动清理: 端口若被孤儿 dsh 进程占用则先清理, 避免新进程 EADDRINUSE
        # 启动失败 (2026-08-18, 需求 #46: 手动点「启动服务」时自动检查并清理)
        port = int(self.config.get("dsh_port", 3080))
        self._cleanup_orphan_dsh(port)
        # 清理 profile 里的孤儿 writer lock: 0 字节空锁会让之后所有写入永久超时
        self.heal_profile_writer_locks("启动前")

        self._ensure_ui_beacon_server()   # 先启动心跳服务, 使已打开页面的上报能尽早被记录
        self.log("正在准备环境 ...")
        self.prepare_all()
        # 统一重打全部官方文件补丁 (兜底: 防手工替换 node_modules 后补丁失效)。
        # 7 个补丁各自幂等, 调用序列与说明见 _apply_all_patches。
        lan_api_patched = self._apply_all_patches()
        # 确保带 Origin 的 /api 请求不会被误判 403 (Chrome 150+ 无端口 Origin);
        # 失败时给出醒目提示, 避免"静默 403" (2026-08-17, 避坑 #56)。
        if not lan_api_patched:
            self.log("[警告] client-connection Origin 兼容补丁未生效: 带 Origin 的 /api 请求"
                     "可能报 403 (可稍后重启服务重试)")

        # 局域网模式下为 Web 端口自动放行防火墙 (按端口放行, 任意电脑绿色版可用, 幂等)
        if self.config.get("dsh_host", "127.0.0.1") == "0.0.0.0":
            try:
                web_port = int(self.config.get("dsh_port", 3080))
            except (ValueError, TypeError):
                web_port = 3080
            self.ensure_firewall_port(web_port)

        # 把启动器语言同步到 DSH settings.yaml (LocaleRuntime 初始化时优先读这个)
        self._apply_language_preference()

        command = self.build_server_command()
        self.log("启动命令: %s" % " ".join(command))
        os.makedirs(RUNTIME_DIR, exist_ok=True)

        # Windows 下隐藏控制台窗口, 让服务在后台静默运行
        creation_flags = 0
        if sys.platform == "win32":
            creation_flags = subprocess.CREATE_NO_WINDOW

        log_handle = open(LOG_FILE, "a", encoding="utf-8")
        log_handle.write("\n===== DSH Server Start: %s =====\n"
                         % time.strftime("%Y-%m-%d %H:%M:%S"))
        log_handle.flush()

        self.server_process = subprocess.Popen(
            command,
            cwd=DSH_DIR,
            env=self.build_env(),
            stdin=subprocess.PIPE,       # 保持管道打开, 避免 dsh 读到 stdin EOF 后静默退出
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            creationflags=creation_flags,
        )
        # 保持 stdin 管道引用: 若被回收关闭, dsh 会因读到 EOF 而退出
        self.server_stdin = self.server_process.stdin
        self._stopping_server = False
        # 后台线程: 监听服务子进程, 意外退出时记录日志 (方便排查静默崩溃)
        threading.Thread(target=self.watch_server, daemon=True).start()

        # 记录进程号, 供 --stop 使用
        try:
            with open(PID_FILE, "w", encoding="utf-8") as file_handle:
                file_handle.write(str(self.server_process.pid))
        except Exception as error:
            self.log("写入进程号失败: %s" % error)

        self.log("服务进程已启动 (PID: %s), 正在等待就绪 ..." % self.server_process.pid)

        # 后台线程: 轮询端口直到就绪, 然后自动打开浏览器
        threading.Thread(target=self.wait_and_open, args=(open_browser,), daemon=True).start()
        return True

    def watch_server(self):
        """监听服务子进程: 主动停止时静默, 意外退出时记录日志帮助排查"""
        process = self.server_process
        if process is None:
            return
        process.wait()
        if not self._stopping_server:
            self.log("服务进程已退出 (退出码: %s); 若并非主动停止, 请查看日志 %s"
                     % (process.returncode, LOG_FILE))

    def wait_and_open(self, open_browser):
        """轮询检测服务端口是否就绪, 就绪后可选打开浏览器"""
        port = int(self.config.get("dsh_port", 3080))
        if self.wait_ready(port):
            # 服务就绪后再解析认证地址: dsh 先绑定端口、插件树加载完才打印 token,
            # 过早解析会拿到空 token 退回裸地址导致 401 (认证竞态, 2026-08-31)。
            url = self._web_auth_url("http://127.0.0.1:%d" % port)
            self.log("服务已就绪: %s" % url)
            # 局域网模式: 提示可被其他电脑远程访问的地址 (带认证 token, 需复制完整地址)
            if self.config.get("dsh_host", "127.0.0.1") == "0.0.0.0":
                for lan_ip in self.lan_addresses():
                    lan_url = self._web_auth_url("http://%s:%d" % (lan_ip, port))
                    self.log("局域网访问地址: %s (其他电脑浏览器打开, 请复制完整地址)" % lan_url)
            if open_browser:
                self.open_ui(force=False)   # 按默认打开方式(桌面窗口/网页窗口)自动打开; 已打开则内部跳过

    def wait_ready(self, port):
        """阻塞等待服务端口 + 前端都就绪, 成功返回 True, 超时返回 False.

        两阶段等待:
          1. port_open: DSH HTTP 端口开始监听 (快, 1-2s)
          2. HTTP GET / 能返回有效 HTML 或 401 (认证). 不能是:
               - ConnectionRefused (端口还没好)
               - 空响应 / 极短响应 (cordis bundle 还没构建完)
        为什么要等第二阶段? DSH 端口 open 后 cordis 还会异步构建 client bundle,
        如果此时打开浏览器, 插件 bundle 会 404 → 页面白屏, 用户手动刷新才好.
        """
        deadline = time.time() + SERVER_READY_TIMEOUT
        phase1_done = False
        while time.time() < deadline:
            if self.is_server_running() is False:
                self.log("服务进程已退出, 请查看日志 %s" % LOG_FILE)
                return False
            if not phase1_done:
                if self.port_open(port):
                    phase1_done = True
                    self.log("端口 %d 已监听, 等待前端构建完成 ..." % port)
                    continue
            else:
                # phase 2: 等 HTTP 响应有效
                if self._frontend_ready(port):
                    self.log("前端已就绪 (cordis bundle 构建完成)")
                    return True
            time.sleep(1)
        self.log("等待服务就绪超时, 请手动检查日志 %s" % LOG_FILE)
        return False

    def _frontend_ready(self, port):
        """判断前端是否真正可访问: HTTP GET / 能返回有效响应.

        - 200 + HTML → 肯定 ready
        - 401 (authentication required) → HTTP server OK, cordis bundle 也已输出
        - ConnectionRefused / 空响应 / 极短响应 → not ready
        """
        try:
            request = urllib.request.Request(
                "http://127.0.0.1:%d/" % port,
                headers={"User-Agent": "DSH-Launcher-HealthCheck"}
            )
            response = urllib.request.urlopen(request, timeout=3)
            body = response.read(2048)
            # 必须有实质 HTML 内容, 不是空壳
            if len(body) > 200:
                return True
        except urllib.error.HTTPError as error:
            # 401 也算 ready (认证页面是 server 主动返回的)
            if error.code == 401:
                try:
                    body = error.read(2048)
                    if len(body) > 50:
                        return True
                except Exception:
                    return True  # 401 本身就说明 server 活着
        except Exception:
            pass
        return False

    @staticmethod
    def port_open(port):
        """检测本地端口是否已被监听"""
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            return False

    # ---------- dsh web 认证地址 (2026-08-31, 需求 #48) ----------
    # 新版 dsh (0.1.2-alpha.2+) 的 client-connection 在首次访问前要求认证:
    # 启动时打印的 URL 带一次性 ?token=<launchToken>, 打开它才签发 30 天浏览器
    # Cookie (签名 secret 跨进程持久), 之后请求才被放行; 直接打开裸地址返回 401
    # "dsh web authentication required"。launchToken 每次进程启动都重新生成,
    # 故每次打开界面时都重新从 server.log 解析, 不能用缓存。
    def _read_launch_token(self):
        """从 server.log 最新一次启动块里解析 dsh 打印的 ?token= 值。
        旧版无认证 / 尚未打印时返回 None (调用方退回裸地址, 兼容旧版)。
        只取最后一个启动块, 避免旧进程的 token 干扰。"""
        try:
            if not os.path.isfile(LOG_FILE):
                return None
            with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as file_handle:
                lines = file_handle.readlines()
        except OSError:
            return None
        # 从后往前找最近一个启动标记, 取其后的文本 (含 dsh web: 打印行)
        start_marker = "===== DSH Server Start:"
        latest_index = None
        for index in range(len(lines) - 1, -1, -1):
            if lines[index].startswith(start_marker):
                latest_index = index
                break
        if latest_index is None:
            return None
        block_text = "".join(lines[latest_index:])
        # 注意 (2026-10-18): 局域网模式下新版 dsh 会先打印一行没有 token 的提示:
        #   dsh web: listening on 0.0.0.0 over plain HTTP; restrict this port ...
        # 之后才打印真正的认证地址:
        #   dsh web: http://0.0.0.0:3080/?token=xxx
        # 所以不能取第一个 "dsh web:" 匹配, 必须从后往前找带 token 的那条;
        # 否则会把 "listening" 当成 URL, 解析不到 token → 回退裸地址 → 局域网 401。
        url_matches = re.findall(r"dsh web:\s*(\S+)", block_text)
        for candidate in reversed(url_matches):
            token_match = re.search(r"[?&]token=([^&\s]+)", candidate)
            if token_match:
                return token_match.group(1)
        return None

    def _web_auth_url(self, base_url, wait_seconds=8.0):
        """把裸地址升级为带 ?token= 的认证地址 (若本次启动打印了 token)。
        无 token (旧版) 时原样返回, 保证兼容。
        统一补成 /?token=... 形式, 与 dsh 启动时打印的认证地址完全一致。
        注: 本启动器传入的 base_url 恒为干净的 http://host:port (无路径/查询参数)。

        竞态处理 (2026-08-31): dsh 先绑定端口、等插件树加载完成才打印带 token 的
        URL, 故"端口已就绪但 token 还没落盘"是常见窗口期。这里在端口已监听的前提
        下最多短等 wait_seconds 秒等 token 打印; 服务根本没启动时端口未开, 直接返回
        不白等, 兼容旧版无认证逻辑。

        auth 关闭短路 (2026-08-31, 需求 #49): 当用户 config dsh_require_auth=False 时
        直接返回裸地址, 不做 token 解析也不等 dsh 打印 token——反正 patch_auth 已关了
        BrowserAuth, 裸地址就能正常打开, 省掉启动时的 8s 竞态等待。"""
        # 用户显式关闭 web token 认证 → 裸地址直出, 跳过全部 token 逻辑
        if not bool(self.config.get("dsh_require_auth", True)):
            return base_url
        token = self._read_launch_token()
        if not token and wait_seconds > 0:
            try:
                parsed_port = urllib.parse.urlparse(base_url).port
            except (ValueError, TypeError):
                parsed_port = None
            if parsed_port is not None and self.port_open(parsed_port):
                deadline = time.time() + wait_seconds
                while time.time() < deadline:
                    token = self._read_launch_token()
                    if token:
                        break
                    time.sleep(0.5)
        if not token:
            return base_url
        base_url = base_url.rstrip("/")
        return "%s/?token=%s" % (base_url, token)

    @staticmethod
    def _find_port_owner(port):
        """查询监听指定端口的进程信息, 返回 [(pid, name, command_line), ...]。
        仅 Windows 支持 (借助 PowerShell Get-NetTCPConnection + CIM 查命令行);
        其它平台或查询失败返回空列表, 保证安全兜底。"""
        if sys.platform != "win32":
            return []
        script = (
            "$ErrorActionPreference='SilentlyContinue';"
            "Get-NetTCPConnection -LocalPort %d -State Listen | ForEach-Object {"
            "  $ownPid = $_.OwningProcess;"
            "  $p = Get-CimInstance Win32_Process -Filter \"ProcessId=$ownPid\";"
            "  if ($p) { Write-Output (\"$ownPid`t$($p.Name)`t$($p.CommandLine)\") }"
            "}"
        ) % int(port)
        try:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, timeout=8, creationflags=_SUBPROC_NO_WINDOW)
        except Exception:
            return []
        owners = []
        for line in result.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) >= 2 and parts[0].strip().isdigit():
                owners.append((int(parts[0]),
                               parts[1].strip(),
                               parts[2] if len(parts) > 2 else ""))
        return owners

    @staticmethod
    def _wait_port_free(port, timeout=5):
        """等待端口释放 (taskkill /F 后端口一般立即释放, 此处做短暂兜底)"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not Launcher.port_open(port):
                return True
            time.sleep(0.3)
        return False

    def _cleanup_orphan_dsh(self, port):
        """启动前调用: 端口若被孤儿 dsh 进程占用 (非本启动器记录的进程), 确认后清理,
        避免新进程 EADDRINUSE 启动失败 (2026-08-18, 需求 #46)。
        只清理明确的 dsh 服务进程: node 进程 + bin.js + web 子命令 (有/无 --port 都识别),
        不误杀其它 node 程序。返回清理掉的进程数。"""
        if sys.platform != "win32":
            return 0
        if not self.port_open(port):
            return 0
        cleaned = 0
        for pid, name, command_line in self._find_port_owner(port):
            # 识别条件放宽: 只要是 node + bin.js + web 就是 dsh 服务,
            # --port 参数可选 (用默认端口启动时不带 --port 也能识别)
            is_dsh = ("node" in name.lower()
                      and "bin.js" in command_line
                      and re.search(r"\bweb\b", command_line))
            if not is_dsh:
                continue
            self.log("检测到残留 dsh 进程占用端口 %d (PID: %s), 正在清理 ..." % (port, pid))
            try:
                subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=8, creationflags=_SUBPROC_NO_WINDOW)
                self.log("已清理残留 dsh 进程 (PID: %s)" % pid)
                cleaned += 1
            except Exception as error:
                self.log("清理残留 dsh 进程失败 (PID: %s): %s" % (pid, error))
        if cleaned > 0:
            self._wait_port_free(port)
        return cleaned

    def is_server_running(self):
        """判断服务是否仍在运行 (依据进程对象或 PID 文件)"""
        if self.server_process is not None:
            if self.server_process.poll() is None:
                return True
        if os.path.exists(PID_FILE):
            try:
                with open(PID_FILE, "r", encoding="utf-8") as file_handle:
                    pid = int(file_handle.read().strip())
                if pid > 0:
                    # 进程存在则视为运行中
                    if sys.platform == "win32":
                        result = subprocess.run(
                            ["tasklist", "/FI", "PID eq %d" % pid],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            text=True, timeout=5,
                            creationflags=_SUBPROC_NO_WINDOW)   # 加超时, 避免刷新状态时界面卡住
                        return str(pid) in result.stdout
                    else:
                        if os.path.isdir("/proc/%d" % pid):
                            return True
            except Exception:
                pass
        return False

    def stop_server(self):
        """停止服务进程 (优先优雅退出, 再强制结束)"""
        stopped = False
        self._stopping_server = True    # 标记主动停止, 监听线程不再提示"意外退出"
        if self.server_process is not None and self.server_process.poll() is None:
            self.log("正在停止服务进程 (PID: %s) ..." % self.server_process.pid)
            self.server_process.terminate()
            try:
                self.server_process.wait(timeout=8)
                stopped = True
            except subprocess.TimeoutExpired:
                self.log("进程未响应, 强制结束 ...")
                self.server_process.kill()
                stopped = True
            self.server_process = None

        # 若本进程对象不存在, 则按 PID 文件处理
        if not stopped and os.path.exists(PID_FILE):
            try:
                with open(PID_FILE, "r", encoding="utf-8") as file_handle:
                    pid = int(file_handle.read().strip())
                if sys.platform == "win32":
                    subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=_SUBPROC_NO_WINDOW)
                else:
                    os.kill(pid, 15)
                stopped = True
            except Exception as error:
                self.log("按 PID 停止失败: %s" % error)

        if os.path.exists(PID_FILE):
            try:
                os.remove(PID_FILE)
            except OSError:
                pass

        if stopped:
            self.log("服务已停止")
        else:
            self.log("没有正在运行的服务")
        return stopped

    def _delete_session_log_dir(self, session_id):
        """删除一个会话的日志目录 (只在 sessions 根目录下按 id 查找, 防路径穿越)。
        找到并删除返回 True, 未找到返回 False。"""
        sessions_root = os.path.join(DSH_HOME_DIR, "sessions")
        if not os.path.isdir(sessions_root):
            return False
        for entry in os.listdir(sessions_root):
            workspace_dir = os.path.join(sessions_root, entry)
            if not os.path.isdir(workspace_dir):
                continue
            candidate = os.path.join(workspace_dir, session_id)
            if os.path.isdir(candidate):
                shutil.rmtree(candidate)
                return True
        return False

    def _atomic_write_json(self, path, data):
        """原子写回 JSON (同目录临时文件 + os.replace)。"""
        temp_path = path + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as file_handle:
            json.dump(data, file_handle, ensure_ascii=False, indent=2)
        os.replace(temp_path, path)

    def _remove_session_from_registries(self, session_id):
        """从 storages/workspace.json 与两种投影缓存中移除一个会话。
        返回 (workspace_changed, projcache_changed); 失败抛异常由调用方处理。

        2026-10-27 修复: DSH 0.1.2-rc.1 起投影缓存改成按会话分文件
        (storages/session_projcache/sessions/session-{id}.json), 而旧逻辑只清理
        旧版单文件 session_projcache.json。后果: 永久删除会话后, 新格式缓存文件
        残留, 会话管理列表仍从缓存里读出一行"无日志+无工作区"的幻影会话,
        而且勾选删除后依然是"删不掉"的样子 (列表每次都从残留缓存重建该行)。
        这里把新旧两种投影缓存一起清理, 彻底消除幻影会话。
        """
        workspace_storage = os.path.join(DSH_HOME_DIR, "storages", "workspace.json")
        workspace_changed = False
        if os.path.isfile(workspace_storage):
            with open(workspace_storage, "r", encoding="utf-8") as file_handle:
                data = json.load(file_handle)
            tables = data.get("tables") if isinstance(data, dict) else None
            workspaces = tables.get("workspaces") if isinstance(tables, dict) else None
            if isinstance(workspaces, dict):
                for record in workspaces.values():
                    if not isinstance(record, dict):
                        continue
                    session_ids = record.get("sessionIds")
                    if isinstance(session_ids, list) and session_id in session_ids:
                        record["sessionIds"] = [sid for sid in session_ids if sid != session_id]
                        workspace_changed = True
            global_state = data.get("global") if isinstance(data, dict) else None
            archived = global_state.get("archivedSessionIds") if isinstance(global_state, dict) else None
            if isinstance(archived, list) and session_id in archived:
                global_state["archivedSessionIds"] = [sid for sid in archived if sid != session_id]
                workspace_changed = True
            if workspace_changed:
                self._atomic_write_json(workspace_storage, data)

        # 旧格式投影缓存: storages/session_projcache.json (单文件, DSH 0.1.1 及以前)
        projcache_storage = os.path.join(DSH_HOME_DIR, "storages", "session_projcache.json")
        projcache_changed = False
        if os.path.isfile(projcache_storage):
            with open(projcache_storage, "r", encoding="utf-8") as file_handle:
                data = json.load(file_handle)
            tables = data.get("tables") if isinstance(data, dict) else None
            sessions = tables.get("sessions") if isinstance(tables, dict) else None
            if isinstance(sessions, dict) and session_id in sessions:
                del sessions[session_id]
                projcache_changed = True
            if projcache_changed:
                self._atomic_write_json(projcache_storage, data)

        # 新格式投影缓存: storages/session_projcache/sessions/session-{id}.json
        # (按会话分文件, DSH 0.1.2-rc.1 起)。写盘中断还会留下 .tmp, 一并清理。
        # 安全: 会话 id 只允许作为单个文件名使用, 带路径分隔符/上跳的 id 直接跳过,
        # 防止构造 id 造成越权删除。
        new_projcache_changed = False
        new_projcache_dir = os.path.join(DSH_HOME_DIR, "storages", "session_projcache", "sessions")
        session_id_safe = (isinstance(session_id, str) and session_id != ""
                           and "/" not in session_id and "\\" not in session_id
                           and session_id not in (".", ".."))
        if os.path.isdir(new_projcache_dir) and session_id_safe:
            for candidate_name in (session_id + ".json", session_id + ".json.tmp"):
                candidate_path = os.path.join(new_projcache_dir, candidate_name)
                if not os.path.isfile(candidate_path):
                    continue
                try:
                    os.remove(candidate_path)
                    new_projcache_changed = True
                except OSError as error:
                    self.log("清理新版投影缓存失败: %s: %s" % (candidate_path, error))
        return workspace_changed, (projcache_changed or new_projcache_changed)

    def purge_session(self, session_id):
        """永久删除一个会话 (需服务已停止)。

        dsh 本身没有内置的"永久删除会话"功能: 归档(archive)只是把会话隐藏,
        日志文件与注册表条目全部保留。本方法在服务停止后彻底删除:
          1) 删除 sessions/<工作区编码>/<session-id>/ 会话日志目录
          2) 从 storages/workspace.json 的 sessionIds / archivedSessionIds 中移除
          3) 从 storages/session_projcache.json 中移除该会话的缓存条目
        任何一步失败都会打印出来, 不静默吞掉。
        """
        # 1) 删除会话日志目录
        if self._delete_session_log_dir(session_id):
            self.log("已删除会话日志: %s" % session_id)
        else:
            self.log("未找到该会话的日志目录: %s" % session_id)

        # 2) + 3) 清理注册表与投影缓存
        try:
            self._remove_session_from_registries(session_id)
            self.log("已从注册表/缓存移除: %s" % session_id)
        except Exception as error:
            self.log("清理注册表/缓存失败: %s" % error)
            return False

        self.log("会话已永久删除: %s" % session_id)
        return True

    def purge_archived_sessions(self):
        """永久删除所有已归档(隐藏)的会话 (需服务已停止)。

        读取 storages/workspace.json 的 archivedSessionIds, 逐个删除日志目录,
        并统一从 workspace.json 的 sessionIds/archivedSessionIds 与
        session_projcache.json 中移除。返回 (删除数量, 跳过数量)。
        """
        workspace_storage = os.path.join(DSH_HOME_DIR, "storages", "workspace.json")
        if not os.path.isfile(workspace_storage):
            self.log("未找到工作区注册表, 没有可清理的归档会话")
            return 0, 0
        with open(workspace_storage, "r", encoding="utf-8") as file_handle:
            data = json.load(file_handle)
        global_state = data.get("global") if isinstance(data, dict) else None
        archived = []
        if isinstance(global_state, dict):
            archived = [sid for sid in (global_state.get("archivedSessionIds") or [])
                        if isinstance(sid, str) and sid]
        if not archived:
            self.log("没有已归档的会话")
            return 0, 0

        deleted = 0
        missing = 0
        for session_id in archived:
            if self._delete_session_log_dir(session_id):
                deleted += 1
                self.log("已删除会话日志: %s" % session_id)
            else:
                missing += 1
                self.log("未找到会话日志: %s" % session_id)

        # 统一清理注册表与投影缓存
        try:
            for session_id in archived:
                self._remove_session_from_registries(session_id)
            self.log("已从注册表/缓存移除 %d 个会话" % len(archived))
        except Exception as error:
            self.log("清理注册表/缓存失败: %s" % error)
            raise

        self.log("归档会话清理完成: 删除 %d 个, 未找到日志 %d 个" % (deleted, missing))
        return deleted, missing

    def restore_session(self, session_id):
        """复原(取消归档)一个会话 (需服务已停止)。

        归档(archive)只是把会话 id 放入 workspace.json 的
        global.archivedSessionIds, 会话日志、工作区归属与投影缓存全部保留。
        本方法反向操作: 把该 id 从 archivedSessionIds 中移除并原子写回,
        会话即重新出现在 WebUI 会话列表。若该会话并未归档, 返回 False。
        """
        workspace_storage = os.path.join(DSH_HOME_DIR, "storages", "workspace.json")
        if not os.path.isfile(workspace_storage):
            self.log("未找到工作区注册表, 无法复原会话: %s" % session_id)
            return False
        with open(workspace_storage, "r", encoding="utf-8") as file_handle:
            data = json.load(file_handle)
        global_state = data.get("global") if isinstance(data, dict) else None
        archived = global_state.get("archivedSessionIds") if isinstance(global_state, dict) else None
        if not isinstance(archived, list) or session_id not in archived:
            self.log("会话未在归档列表中, 无需复原: %s" % session_id)
            return False
        global_state["archivedSessionIds"] = [sid for sid in archived if sid != session_id]
        try:
            self._atomic_write_json(workspace_storage, data)
        except Exception as error:
            self.log("复原会话失败(写回注册表): %s: %s" % (session_id, error))
            return False
        self.log("会话已复原(取消归档): %s" % session_id)
        return True

    def list_sessions(self):
        """枚举本地会话列表 (供 GUI 可视化删除)。

        服务停止后读取 workspace.json / session_projcache.json / sessions 目录,
        合并出每条会话的 {id, title, workspace, archived, hasLog}。
        任何文件缺失/损坏都不影响其它来源。
        """
        sessions = {}

        def ensure(sid):
            rec = sessions.get(sid)
            if rec is None:
                rec = {"id": sid, "title": None, "workspace": None,
                       "archived": False, "hasLog": False, "orphan": False}
                sessions[sid] = rec
            return rec

        # 1) workspace.json → 工作区归属 + 归档标记
        workspace_storage = os.path.join(DSH_HOME_DIR, "storages", "workspace.json")
        if os.path.isfile(workspace_storage):
            try:
                with open(workspace_storage, "r", encoding="utf-8") as file_handle:
                    data = json.load(file_handle)
                tables = data.get("tables") if isinstance(data, dict) else None
                workspaces = tables.get("workspaces") if isinstance(tables, dict) else None
                global_state = data.get("global") if isinstance(data, dict) else None
                archived = global_state.get("archivedSessionIds") if isinstance(global_state, dict) else None
                if isinstance(workspaces, dict):
                    for record in workspaces.values():
                        if not isinstance(record, dict):
                            continue
                        wpath = record.get("path")
                        for sid in record.get("sessionIds") or []:
                            if isinstance(sid, str) and sid:
                                ensure(sid)["workspace"] = wpath
                for sid in archived or []:
                    if isinstance(sid, str) and sid:
                        ensure(sid)["archived"] = True
            except Exception:
                pass   # 读取失败不阻断

        # 2) session_projcache → 标题 (兼容新旧两种存储格式)
        # 旧格式: storages/session_projcache.json (单文件, 顶层 tables.sessions[sid].rows.title.val)
        # 新格式: storages/session_projcache/sessions/session-{sid}.json (每会话一文件, record.rows.title)
        proj_storage_file = os.path.join(DSH_HOME_DIR, "storages", "session_projcache.json")
        proj_storage_dir = os.path.join(DSH_HOME_DIR, "storages", "session_projcache", "sessions")

        # 2a) 旧格式: 单 json 文件
        if os.path.isfile(proj_storage_file):
            try:
                with open(proj_storage_file, "r", encoding="utf-8") as file_handle:
                    data = json.load(file_handle)
                tables = data.get("tables") if isinstance(data, dict) else None
                rows = tables.get("sessions") if isinstance(tables, dict) else None
                if isinstance(rows, dict):
                    for sid, row in rows.items():
                        if not isinstance(row, dict):
                            continue
                        title_row = (row.get("rows") or {}).get("title") or {}
                        title = title_row.get("val")
                        # 有标题就记录; 无标题也要 ensure 出记录, 否则无标题的缓存残留
                        # 不会出现在列表里, 用户就永远勾选不到、删不掉 (2026-10-27)。
                        if isinstance(title, str) and title:
                            ensure(sid)["title"] = title
                        else:
                            ensure(sid)
            except Exception:
                pass

        # 2b) 新格式: sessions/ 目录下每会话一个 json
        if os.path.isdir(proj_storage_dir):
            try:
                for proj_fn in os.listdir(proj_storage_dir):
                    if not proj_fn.endswith(".json"):
                        continue
                    # 文件名就是完整 session id 加 .json: session-{sid}.json
                    sid_match = re.match(r"^(.+)\.json$", proj_fn)
                    if not sid_match:
                        continue
                    sid = sid_match.group(1)  # 保留完整的 "session-xxx"
                    proj_fp = os.path.join(proj_storage_dir, proj_fn)
                    try:
                        with open(proj_fp, "r", encoding="utf-8") as file_handle:
                            proj_data = json.load(file_handle)
                        record = proj_data.get("record", {}) if isinstance(proj_data, dict) else {}
                        proj_rows = record.get("rows", {}) if isinstance(record, dict) else {}
                        title_obj = proj_rows.get("title")
                        # title 可能是字符串 (老版本) 或带 val 的对象 (新版本)
                        if isinstance(title_obj, str):
                            title = title_obj
                        elif isinstance(title_obj, dict):
                            title = title_obj.get("val")
                        else:
                            title = None
                        if isinstance(title, str) and title:
                            ensure(sid)["title"] = title
                        else:
                            # 无标题的缓存残留同样要出现在列表里, 否则无法勾选删除
                            # (2026-10-27: 幻影会话里的无标题残留此前被静默忽略)。
                            ensure(sid)
                    except Exception:
                        pass
            except Exception:
                pass

        # 3) sessions 目录 → 补齐孤儿会话 + 日志存在性
        sessions_root = os.path.join(DSH_HOME_DIR, "sessions")
        if os.path.isdir(sessions_root):
            try:
                for entry in os.listdir(sessions_root):
                    workspace_dir = os.path.join(sessions_root, entry)
                    if not os.path.isdir(workspace_dir):
                        continue
                    for sid in os.listdir(workspace_dir):
                        if os.path.isdir(os.path.join(workspace_dir, sid)):
                            ensure(sid)["hasLog"] = True
            except Exception:
                pass

        # 4) 标记幻影会话 (缓存残留): 无日志 + 无工作区 + 未归档。
        #    这类记录只剩投影缓存里的标题 (新版按会话分文件的缓存没被清理的历史
        #    残留), 不会出现在 WebUI 会话列表, 但会出现在本列表。标记后 GUI 状态列
        #    显示「缓存残留」, 用户勾选「删除选中」即可彻底清掉 (见
        #    _remove_session_from_registries 的新版缓存清理)。
        for rec in sessions.values():
            if not rec["hasLog"] and rec["workspace"] is None and not rec["archived"]:
                rec["orphan"] = True

        result = list(sessions.values())
        result.sort(key=lambda s: ((s["workspace"] or "").lower(),
                                   0 if s["archived"] else 1, s["id"]))
        return result

    def _read_desktop_shell_pid(self):
        """读取桌面壳记录的 PID (单实例身份); 无记录/非法返回 0。"""
        try:
            with open(DESKTOP_SHELL_PID_FILE, "r", encoding="utf-8") as file_handle:
                return int(file_handle.read().strip())
        except (OSError, ValueError):
            return 0

    def _write_desktop_shell_pid(self, pid):
        """把刚启动的桌面壳进程 PID 落盘 (供后续 _desktop_shell_alive 判重)。写失败仅失去快速判重, 不致命。"""
        try:
            os.makedirs(RUNTIME_DIR, exist_ok=True)
            with open(DESKTOP_SHELL_PID_FILE, "w", encoding="utf-8") as file_handle:
                file_handle.write(str(pid))
        except OSError:
            pass

    def _desktop_shell_alive(self):
        """桌面壳是否"单实例在线": 读 PID 文件 + 用 Win32 校验该进程是否存活。

        桌面版是固定一个程序, 用"进程身份"判比 WebUI 心跳更可靠 (心跳需要的
        前端 index.html 可能没注入 / 网页版才需要)。非 Windows 或不存活一律判假。
        """
        pid = self._read_desktop_shell_pid()
        if pid <= 0 or sys.platform != "win32":
            return False
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
            kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE,
                                                    ctypes.POINTER(ctypes.c_uint32)]
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            process_handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,
                                                  False, pid)
            if not process_handle:
                return False
            try:
                exit_code = ctypes.c_uint32(0)
                if not kernel32.GetExitCodeProcess(process_handle,
                                                   ctypes.byref(exit_code)):
                    return False
                return exit_code.value == STILL_ACTIVE
            finally:
                kernel32.CloseHandle(process_handle)
        except Exception:
            return False

    def _focus_desktop_window(self):
        """尽力让已存在的桌面壳窗口回到前台 (找不到窗口则返回 False, 由调用方决定是否重建)。

        桌面版是固定单实例, 手动再点「桌面窗口」时在线则聚焦, 不重复新建。
        Returns:
            bool: True 表示找到并尝试激活了既有窗口。
        """
        if sys.platform != "win32":
            return False
        try:
            user32 = ctypes.windll.user32
            user32.FindWindowW.restype = wintypes.HWND
            user32.FindWindowW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
            user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.SetForegroundWindow.argtypes = [wintypes.HWND]
            window_handle = user32.FindWindowW(None, DESKTOP_WINDOW_TITLE)
            if not window_handle:
                return False
            user32.ShowWindow(window_handle, 9)   # SW_RESTORE: 最小化/隐藏则还原
            user32.SetForegroundWindow(window_handle)   # 尽力置前, 失败也无碍
            return True
        except Exception:
            return False

    def _find_pythonw(self):
        """定位便携版 pythonw.exe (GUI 子系统, 无控制台窗口); 找不到时回退系统 pythonw。

        绿色版优先取 runtime/python 下的 pythonw.exe, 保证桌面壳子进程不附属于任何
        cmd 控制台, 从根上避免启动时闪现一下黑色终端窗口。
        Returns:
            str: pythonw 可执行文件绝对路径; 找不到返回 None。
        """
        candidates = [
            os.path.join(BASE_DIR, "runtime", "python", "python", "pythonw.exe"),
            os.path.join(BASE_DIR, "runtime", "python", "pythonw.exe"),
        ]
        for candidate in candidates:
            if os.path.isfile(candidate):
                return candidate
        return sys.executable if sys.executable.lower().endswith("pythonw.exe") else None

    def launch_desktop_shell(self):
        """启动绿色版内嵌 WebView2 的独立桌面窗口 (完全脱离浏览器)。

        由绿色版根目录 desktop-shell.py 承担: 自检/自装 pywebview(WebView2 后端),
        再以 pythonw.exe(GUI 子系统)无控制台方式运行拎起独立桌面窗口。
        这里直接用 subprocess 直启 pythonw + desktop-shell.py, 不经过 .bat,
        从而不闪现任何 cmd 黑窗 (desktop-shell.bat 独立入口已于 2026-08-27 移除,
        桌面窗口统一从启动器 GUI「桌面窗口」按钮进入)。"""
        shell_script = os.path.join(BASE_DIR, "desktop-shell.py")
        pythonw_exe = self._find_pythonw()
        url = "http://127.0.0.1:%d" % int(self.config.get("dsh_port", 3080))
        # 新版 dsh 需带 ?token= 的认证地址打开一次换取 Cookie, 把认证地址传给桌面壳
        auth_url = self._web_auth_url(url)
        # 启动前先在 GUI 层确保桌面版依赖 (pywebview) 就绪: 缺失则带进度自动安装,
        # 不再静默由子进程后台补装; 装不上/无便携 python 时明确提示并回退浏览器。
        if not self.prepare_desktop_deps():
            self.log("桌面版依赖未就绪, 改用系统浏览器打开界面: %s" % auth_url)
            webbrowser.open(auth_url)
            return
        if pythonw_exe and os.path.isfile(shell_script):
            creation_flags = 0
            if sys.platform == "win32":
                creation_flags = subprocess.CREATE_NO_WINDOW
            try:
                shell_process = subprocess.Popen(
                    [pythonw_exe, shell_script, "--url", auth_url],
                    cwd=BASE_DIR,
                    creationflags=creation_flags,
                )
                # 立即把 PID 落盘: 桌面版是固定单实例, launcher 据此判重(而非心跳)。
                self._write_desktop_shell_pid(shell_process.pid)
                self.log("正在打开独立桌面窗口 (WebView2 桌面版, 无控制台) ...")
                return
            except Exception as error:
                self.log("启动桌面窗口失败: %s" % error)
        # 兜底: pythonw 或桌面壳脚本缺失/启动失败时直接用系统浏览器打开
        self.log("未找到 pythonw 或 desktop-shell.py, 改用系统浏览器打开: %s" % auth_url)
        webbrowser.open(auth_url)

    def _ui_open_state(self, write_method=None):
        """持久化"当前正在使用的界面方式", 返回最近记录的方式; 传 write_method 时先落盘。

        说明: 心跳检测(ui_is_open)只能判断"有一个界面在线", 区分不了那个界面是
        桌面窗口还是浏览器。于是把"上一次以哪种方式打开"写进 runtime 下的临时文件,
        配合心跳即可断定当前在线的是桌面窗还是网页窗——即使启动器重启过也能对上。
        Returns:
            "desktop" / "browser" / None(从未记录)。
        """
        state_file = os.path.join(RUNTIME_DIR, "ui_open_method.txt")
        if write_method is not None:
            try:
                os.makedirs(RUNTIME_DIR, exist_ok=True)
                with open(state_file, "w", encoding="utf-8") as file_handle:
                    file_handle.write(write_method)
            except OSError:
                pass
            return write_method
        try:
            with open(state_file, "r", encoding="utf-8") as file_handle:
                value = file_handle.read().strip()
            return value if value in ("desktop", "browser") else None
        except OSError:
            return None

    def open_ui(self, force=False, method=None):
        """打开 dsh 界面。

        - 打开哪几个界面 = method(手动指定单一方式) 或【设置里的并列开关】(默认):
          桌面端 / 网页版是两个独立复选框, 可只开一个, 也可两个都勾(那就两个都打开)。
          (2026-11-30 需求「桌面端和网页版应该并列选择」, 取代旧的互斥单选)
        - **手动点按钮**(method 传 "desktop"/"browser")时只开点的那一个, 不顺带开另一个。
        - **手动打开(force=True)不排重**：桌面版在线则聚焦已有窗口、不在线则新建;
          网页版直接 webbrowser.open(同地址会自动复用/聚焦已有标签)。反复点按钮不会
          再被"已存在"挡住。
        - **自动打开(force=False)才排重**：桌面版用"进程 PID 身份"判(固定单实例,
          不用心跳)；网页版用心跳 + 记录的上次打开方式判，已打开则跳过不重复新建。
        """
        self._ensure_ui_beacon_server()
        if method == "both":
            targets = ["desktop", "browser"]
        elif method in ("desktop", "browser"):
            targets = [method]
        else:
            targets = resolve_open_targets(self.config)
        if not targets:
            self.log("桌面端与网页版都没勾选: 只启动服务、不自动打开界面 "
                     "(可在设置里勾选, 或点「桌面窗口」/「网页窗口」手动打开)")
            return
        for target in targets:
            self._open_single_ui(target, force)

    def _open_single_ui(self, open_method, force=False):
        """按单种方式打开界面 (桌面端 / 网页版), 排重规则见 open_ui 说明。"""
        # 新版 dsh 需要带 ?token= 的认证地址打开一次以换取浏览器 Cookie, 否则 401
        url = self._web_auth_url("http://127.0.0.1:%d"
                                 % int(self.config.get("dsh_port", 3080)))

        if open_method == "desktop":
            # 桌面版是固定单实例程序: 用进程PID身份判在线, 不用/不依赖 WebUI 心跳。
            if self._desktop_shell_alive():
                if force:
                    # 手动点「桌面窗口」: 已有则聚焦, 让用户"点了就看见", 不重复新建。
                    if self._focus_desktop_window():
                        self.log("独立桌面窗口已在运行, 已聚焦到该窗口")
                        return
                    # 找不到窗口(残留PID) → 按无窗口重建
                    self.log("桌面壳进程在但窗口丢失, 重新打开桌面窗口")
                else:
                    # 自动打开: 已在线则排重跳过, 不重复新建。
                    self.log("独立桌面窗口已在运行, 不再重复新建 (自动打开)")
                    return
            self._ui_open_state("desktop")
            self.launch_desktop_shell()
            return

        # ---- 网页版(浏览器): 同地址 webbrowser.open 本身就会复用/聚焦已开标签 ----
        self._ui_open_state("browser")
        if not force and self.ui_is_open() and self._ui_open_state() == "browser":
            self.log("WebUI 网页窗口已在运行, 已切换到该页面: %s" % url)
            webbrowser.open(url)
            return
        self.log("正在打开界面(网页窗口): %s" % url)
        webbrowser.open(url)

    def on_exit(self):
        """程序退出时的清理工作 (停止服务)"""
        self.stop_server()


# ---------------------------------------------------------------------------
# Windows 系统托盘图标 (用 ctypes 调用 Win32 API, 零额外依赖)
# ---------------------------------------------------------------------------
class SysTrayIcon:
    """Windows 系统托盘图标: 启动即常驻, 不随最小化/恢复而消失 (2026-08-16)"""

    # Windows 常量
    NIM_ADD = 0x00000000
    NIM_DELETE = 0x00000002
    NIM_SETVERSION = 0x00000004
    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004
    NIF_SHOWTIP = 0x40000000
    NOTIFYICON_VERSION_4 = 0x00000004
    WM_USER = 0x0400
    WM_TRAY_CALLBACK = 0x0400 + 100      # 自定义回调消息 ID
    WM_SYSCOMMAND = 0x0112
    SC_MINIMIZE = 0xF020
    SC_RESTORE = 0xF120
    ICON_BIG = 1
    GCL_HICON = -14
    IDI_APPLICATION = 32512

    # NOTIFYICONDATAW 结构 (Windows Vista+ 版本)
    class _NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", ctypes.c_byte * 16),
            ("hBalloonIcon", wintypes.HICON),
        ]

    def __init__(self, tk_root, on_click_restore=None, on_minimize=None, tooltip="DSH 启动器"):
        self.root = tk_root
        self.on_click_restore = on_click_restore
        self.on_minimize = on_minimize
        self.tooltip = tooltip
        self._icon_added = False
        self._old_wndproc = None
        self._wndproc_new = None
        self._nid = None
        # 标志位 (2026-08-16): WndProc 回调里只允许做纯 Python 赋值,
        # 绝不能直接调用 Tk 的 after/withdraw 等 — 那会让 Tcl 在消息派发中途
        # 被重入, 触发 "PyEval_RestoreThread: GIL is released" 崩溃。
        # 由 run_gui 里的 poll_tray() 定时轮询这些标志, 再在正常的
        # Tk 事件上下文里执行最小化/恢复。
        self._minimize_pending = False
        self._restore_pending = False
        # 右键菜单待办 (2026-09-10): WndProc 里只记录鼠标屏幕坐标 + 置标志,
        # 由 poll() 在正常的 Tk 事件上下文里弹出菜单。
        self._menu_pending = False
        self._menu_x = 0
        self._menu_y = 0
        # 右键菜单构建器 (延迟注入): run_gui 里 on_start/on_stop/on_plugin_manager/
        # on_close 都定义在托盘创建之后, 故不能构造时引用, 只能晚注入 builder。
        self._menu_builder = None
        # 原生右键菜单的菜单 ID → 动作回调 映射 (2026-09-15):
        # 每次右键重建, TrackPopupMenu 返回选中的菜单 ID, 据此查表执行对应动作。
        self._menu_actions = {}
        # 关键避坑 (2026-08-16): winfo_id() 返回的是 Tk 内部子窗口 HWND,
        # 不是真实顶层窗口。WM_SYSCOMMAND / 托盘回调消息都发到顶层窗口,
        # 若把钩子挂在子窗口上, 最小化消息永远收不到 (窗口会正常最小化到任务栏)。
        # 必须用 GetAncestor(GA_ROOT) 拿到真实顶层窗口 HWND。
        user32 = ctypes.windll.user32
        # GetAncestor 必须显式设置签名: 否则默认按 32 位 c_int 返回,
        # 64 位系统下句柄被截断, 拿到的仍是错误窗口。
        user32.GetAncestor.restype = ctypes.c_ssize_t
        user32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_int]
        # 关键避坑 2 (2026-08-16): 构造时主窗口可能还没被真正映射 (realize),
        # 此时 Tk 只创建了内部子窗口 (TkChild), 真实顶层窗口 (TkTopLevel)
        # 尚未创建。若直接 GetAncestor, 拿到的仍是子窗口句柄, 钩子挂错窗口,
        # WM_SYSCOMMAND 收不到 → 最小化照样进任务栏。
        # 必须先 update_idletasks() 强制 Tk 完成窗口创建与布局。
        tk_root.update_idletasks()
        inner_hwnd = int(tk_root.winfo_id())
        top_hwnd = user32.GetAncestor(inner_hwnd, 2)   # GA_ROOT = 2
        if not top_hwnd:
            top_hwnd = inner_hwnd   # 极端情况下取不到父窗口, 退回子窗口
        self.hwnd = wintypes.HWND(top_hwnd)
        # 初始化时即挂钩窗口过程: 确保第一次点最小化就被拦截到托盘
        # (若等到 add() 才挂钩, 第一次最小化发生在托盘图标出现之前, 会漏拦截)
        self._hook_wndproc()

    def _get_icon(self):
        """获取窗口图标句柄, 失败则返回默认应用图标
        (2026-08-16): 优先从自定义 DSH_Launcher.ico 加载, 托盘/任务栏才能显示专属图标)"""
        user32 = ctypes.windll.user32
        # 设置函数签名, 避免 64 位系统下返回的句柄/指针被 ctypes 截断
        user32.SendMessageW.restype = ctypes.c_ssize_t
        user32.SendMessageW.argtypes = [
            wintypes.HWND, wintypes.UINT,
            wintypes.WPARAM, wintypes.LPARAM,
        ]
        user32.GetClassLongPtrW.restype = ctypes.c_ssize_t
        user32.GetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.LoadIconW.restype = wintypes.HICON
        user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_int]

        # 优先: 从自定义 .ico 文件加载 (LoadImageW + LR_LOADFROMFILE)
        icon_path = get_icon_path()
        if icon_path:
            try:
                user32.LoadImageW.restype = wintypes.HICON
                user32.LoadImageW.argtypes = [
                    wintypes.HINSTANCE, wintypes.LPCWSTR,
                    ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
                ]
                # LR_LOADFROMFILE=0x10, LR_DEFAULTSIZE=0x40 (按系统当前大小加载)
                hicon = user32.LoadImageW(
                    None, icon_path, 1, 0, 0, 0x10 | 0x40)
                if hicon:
                    return hicon
            except Exception:
                pass   # 自定义图标加载失败则走下面默认逻辑

        hicon = user32.SendMessageW(self.hwnd, 0x007F, self.ICON_BIG, 0)   # WM_GETICON
        if hicon:
            return hicon
        hicon = user32.GetClassLongPtrW(self.hwnd, self.GCL_HICON)
        if hicon:
            return hicon
        return user32.LoadIconW(None, self.IDI_APPLICATION)

    def add(self):
        """添加托盘图标 (窗口过程已在 __init__ 挂钩, 此处幂等补挂一次)"""
        if self._icon_added:
            return True
        shell32 = ctypes.windll.shell32
        # 设置函数签名, 避免 64 位下结构指针被截断; 返回 BOOL(整型)
        shell32.Shell_NotifyIconW.restype = ctypes.c_int
        shell32.Shell_NotifyIconW.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        hicon = self._get_icon()
        nid = self._NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(self._NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = self.NIF_MESSAGE | self.NIF_ICON | self.NIF_TIP
        nid.uCallbackMessage = self.WM_TRAY_CALLBACK
        nid.hIcon = hicon
        nid.szTip = self.tooltip[:127]
        self._hook_wndproc()
        result = shell32.Shell_NotifyIconW(self.NIM_ADD, ctypes.byref(nid))
        if not result:
            # 添加失败则还原窗口过程, 不让窗口停留在被挂钩状态
            self._unhook_wndproc()
            self._icon_added = False
            return False
        self._nid = nid
        self._icon_added = True
        return True

    def remove(self):
        """移除托盘图标 (保留窗口过程挂钩, 恢复窗口后再次最小化仍能进托盘)"""
        if not self._icon_added:
            return
        if self._nid is not None:
            shell32 = ctypes.windll.shell32
            shell32.Shell_NotifyIconW.restype = ctypes.c_int
            shell32.Shell_NotifyIconW.argtypes = [ctypes.c_uint, ctypes.c_void_p]
            shell32.Shell_NotifyIconW(self.NIM_DELETE, ctypes.byref(self._nid))
            self._nid = None
        self._icon_added = False

    def set_menu_builder(self, builder):
        """延迟注入右键菜单构建器 (2026-09-10):
        builder 是 () -> tk.Menu 或 None 的可调用对象, 由 run_gui 在 on_close 等
        闭包全部定义后注入, 因为托盘构造时这些闭包还不存在。"""
        self._menu_builder = builder

    def poll(self):
        """由 run_gui 的 poll_tray_loop() 定时轮询 (2026-08-16):
        处理 WndProc 里置位的待办标志, 在正常的 Tk 事件上下文里执行
        最小化/恢复 — 避免在 WndProc 回调里直接重入 Tcl 导致 GIL 崩溃。
        """
        if self._minimize_pending:
            self._minimize_pending = False
            try:
                if self.on_minimize:
                    self.on_minimize()
            except Exception:
                pass   # 回调异常不能中断 after 轮询链
        if self._restore_pending:
            self._restore_pending = False
            try:
                if self.on_click_restore:
                    self.on_click_restore()
            except Exception:
                pass   # 同上
        # 右键菜单待办 (2026-09-10): 在正常 Tk 上下文里弹出菜单。
        if self._menu_pending:
            self._menu_pending = False
            if self._menu_builder:
                try:
                    menu_items = self._menu_builder()   # [(label, action, state), ...]
                    if menu_items:
                        self._show_native_menu(menu_items, self._menu_x, self._menu_y)
                except Exception:
                    pass   # 同上

    def _show_native_menu(self, menu_items, screen_x, screen_y):
        """用 Win32 原生 TrackPopupMenu 弹出托盘右键菜单 (2026-09-15):

        不用 Tk 的 tk_popup (tk::Popup 依赖 Tk 窗口状态, root 被隐藏/最小化时
        菜单弹不出来或外部点击关闭失效)。TrackPopupMenu 是系统原生菜单,
        与 Tk 完全独立: 点桌面空白/其他窗口/ESC 都会自动关闭 (返回 0),
        选中某项则返回该菜单 ID, 据此执行对应动作 —— 这才是"托盘的方式"。

        Args:
            menu_items: [(label, action, state), ...]
                        label=="" 或 action=None 表示分隔线
                        state: "normal" / "disabled"
            screen_x, screen_y: 菜单在屏幕上的弹出坐标
        """
        user32 = ctypes.windll.user32
        # Win32 常量 (与 pywin32/win32con 同值)
        MF_STRING = 0x0000
        MF_SEPARATOR = 0x0800
        MF_DISABLED = 0x0002
        MF_GRAYED = 0x0001
        TPM_RIGHTBUTTON = 0x0002    # 允许右键选择菜单项
        TPM_RETURNCMD = 0x0100      # 返回所选菜单项 ID (不发送 WM_COMMAND)

        # 关键: 必须先设置 restype/argtypes 再调用, 否则 64 位下 HMENU 指针
        # 按默认 c_int(32位) 截断, CreatePopupMenu 返回无效句柄, 菜单静默失败。
        user32.CreatePopupMenu.restype = ctypes.c_void_p
        user32.AppendMenuW.restype = ctypes.c_int
        user32.AppendMenuW.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_wchar_p]
        user32.TrackPopupMenu.restype = ctypes.c_int
        user32.TrackPopupMenu.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
        user32.SetForegroundWindow.restype = ctypes.c_int
        user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        user32.DestroyMenu.restype = ctypes.c_int
        user32.DestroyMenu.argtypes = [ctypes.c_void_p]

        hmenu = user32.CreatePopupMenu()
        if not hmenu:
            return   # 菜单句柄创建失败, 静默放弃本次弹出
        try:
            self._menu_actions = {}
            next_id = 1
            for label, action, state in menu_items:
                if not label or action is None:
                    # 分隔线
                    user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
                    continue
                if state == "disabled":
                    # 灰色禁用: 不注册动作, 点了也没反应
                    user32.AppendMenuW(hmenu, MF_STRING | MF_DISABLED | MF_GRAYED,
                                       next_id, label)
                else:
                    user32.AppendMenuW(hmenu, MF_STRING, next_id, label)
                    self._menu_actions[next_id] = action
                next_id += 1

            # TrackPopupMenu 要求调用线程的进程有前台窗口, 否则菜单不显示。
            # 先 SetForegroundWindow 再弹 (pystray 在 Windows 上也是这么做的);
            # 失败不阻断, 只是降低弹出成功率。
            try:
                user32.SetForegroundWindow(self.hwnd)
            except Exception:
                pass

            # TrackPopupMenu 阻塞直到菜单关闭: 点外部/ESC 返回 0, 选菜单项返回其 ID
            selected_id = user32.TrackPopupMenu(
                hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD,
                screen_x, screen_y, 0, self.hwnd, None)
            if selected_id and selected_id in self._menu_actions:
                try:
                    self._menu_actions[selected_id]()
                except Exception:
                    pass
        except Exception:
            pass   # 弹菜单失败不影响托盘主流程
        finally:
            try:
                user32.DestroyMenu(hmenu)
            except Exception:
                pass
            self._menu_actions = {}

    def dispose(self):
        """退出前调用: 移除托盘图标 + 恢复原始窗口过程"""
        self.remove()
        self._unhook_wndproc()

    # -- 窗口过程子类化, 拦截托盘回调 + 最小化消息 --
    def _hook_wndproc(self):
        if self._old_wndproc is not None:
            return
        # WndProc 回调函数类型: LRESULT CALLBACK(HWND, UINT, WPARAM, LPARAM)
        WNDPROC = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t,             # LRESULT = LONG_PTR
            wintypes.HWND,                # hWnd
            wintypes.UINT,                # uMsg
            wintypes.WPARAM,              # wParam
            wintypes.LPARAM,              # lParam
        )
        def new_wndproc(hwnd, msg, wparam, lparam):
            # 整个回调用 try/except 包裹 (2026-08-16):
            # WndProc 回调里的 Python 异常会被 ctypes 吞掉并返回 0。
            # 若此时消息是 SC_MINIMIZE, 就会出现"最小化被吃掉但没触发最小化逻辑"
            # 的怪象 (窗口不隐藏、无托盘图标, 表现即"还在任务栏")。
            # 因此任何异常都必须放行给旧窗口过程, 保证窗口行为始终正常。
            try:
                if msg == self.WM_SYSCOMMAND and (wparam & 0xFFF0) == self.SC_MINIMIZE:
                    # 拦截最小化按钮 → 只置标志位, 不在此处调用任何 Tk 方法
                    # (WndProc 里重入 Tcl 会崩溃, 见 __init__ 里的注释)。
                    # poll_tray() 轮询到标志后, 再在正常事件上下文里执行隐藏。
                    self._minimize_pending = True
                    return 0
                # (2026-09-25) 拦截"从最小化恢复": 有模态对话框握着 grab 时,
                # Tk 会把 Windows 发来的 SC_RESTORE 丢掉 —— 实测主窗口永远停在
                # iconic, 点任务栏图标毫无反应, 用户以为程序卡死 (典型场景:
                # 版本选择/确认升级这类 grab 对话框开着时点了最小化)。
                # 这里自己接管: 只置标志, 由 poll() 调 on_click_restore, 用 Tk 侧
                # deiconify() 恢复 —— deiconify 不受 grab 影响, 而且会把被 Tk 自动
                # 置为 withdrawn 的 transient 子窗口一并带回 normal。
                # 无对话框时不拦截(条件里的 _ACTIVE_MODAL_DIALOGS), 保持 Tk 原生
                # 恢复行为完全不变。此处只判断模块级列表是否为空, 不碰任何 Tk
                # 对象, 符合 "WndProc 里严禁调用 Tk" 的硬约束。
                if (msg == self.WM_SYSCOMMAND
                        and (wparam & 0xFFF0) == self.SC_RESTORE
                        and _ACTIVE_MODAL_DIALOGS):
                    self._restore_pending = True
                    return 0
                # 拦截托盘图标回调消息
                if msg == self.WM_TRAY_CALLBACK:
                    if lparam == 0x0202:        # WM_LBUTTONUP → 左键单击: 恢复界面窗口
                        # (2026-09-10) 左键只置标志, 由 poll() 调用 on_click_restore,
                        # 而 restore_from_tray 已是"优先呼出运行中的桌面/网页窗口"。
                        self._restore_pending = True
                    elif lparam == 0x0205:      # WM_RBUTTONUP → 右键单击: 弹出上下文菜单
                        # 记录鼠标屏幕坐标, 由 poll() 在正常 Tk 上下文里弹出的菜单定位。
                        # GetCursorPos 是纯 ctypes Win32 调用, 不碰 Tk, 在 WndProc 里安全。
                        cursor_point = ctypes.wintypes.POINT()
                        ctypes.windll.user32.GetCursorPos(ctypes.byref(cursor_point))
                        self._menu_x = cursor_point.x
                        self._menu_y = cursor_point.y
                        self._menu_pending = True   # 不再置 _restore_pending
                    return 0
            except Exception:
                pass   # 回调异常一律放行给旧窗口过程, 不吞消息
            return ctypes.windll.user32.CallWindowProcW(
                self._old_wndproc, hwnd, msg, wparam, lparam)
        self._wndproc_new = WNDPROC(new_wndproc)
        # 设置签名, 避免 64 位下 SetWindowLongPtrW / CallWindowProcW 指针被截断
        user32 = ctypes.windll.user32
        user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        user32.CallWindowProcW.restype = ctypes.c_ssize_t
        user32.CallWindowProcW.argtypes = [
            ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
            wintypes.WPARAM, wintypes.LPARAM,
        ]
        # GWL_WNDPROC = -4, 替换为自定义窗口过程, 返回旧的窗口过程指针
        # 注意: SetWindowLongPtrW 需要整数指针, 不能直接传 WINFUNCTYPE 回调对象,
        # 需用 ctypes.cast 取其地址后再传。
        wndproc_address = ctypes.cast(self._wndproc_new, ctypes.c_void_p).value
        self._old_wndproc = user32.SetWindowLongPtrW(self.hwnd, -4, wndproc_address)

    def _unhook_wndproc(self):
        if self._old_wndproc is None:
            return
        user32 = ctypes.windll.user32
        user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        user32.SetWindowLongPtrW(self.hwnd, -4, self._old_wndproc)
        self._old_wndproc = None
        self._wndproc_new = None

    def __del__(self):
        try:
            self.dispose()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 多语言 i18n 全局引用列表 (run_gui 内所有需要动态翻译的控件注册到这里)
# ---------------------------------------------------------------------------
_i18n_widgets = []      # 每项: (widget, attr_name, i18n_key)  attr_name='text'|'labelframe_text'|'tooltip'
_i18n_stringvars = []   # 每项: (stringvar, i18n_key, None)  动态值的 StringVar 不注册


# ---------------------------------------------------------------------------
# 模态对话框「可见性保障」(2026-09-25)
# 背景 (用户实测): 主窗口最小化期间/之后, 对话框弹不回来 —— 点任务栏图标毫无
# 反应像卡死, 点托盘却正常。实测 (Tk 8.6 + Windows) 拆出三条独立机制:
#   ① Tk 在 master 被 iconify 时 **自动** 把 transient 子窗口置为 withdrawn,
#     而 master 恢复时 **不会** 自动还原 —— 对话框就永久停在 withdrawn;
#   ② 若对话框握着 grab (grab_set), Tk 会 **丢弃** Windows 发来的 SC_RESTORE,
#      主窗口永远停在 iconic → 点任务栏图标彻底没反应 (本 bug 的主因);
#   ③ 后台任务回调 (如「检查更新」查完弹版本选择框) 在窗口最小化时弹出对话框,
#      该对话框一出生就是隐藏态, 且已经把输入抓走 → 界面看起来完全卡死。
# 对策 (四层, 全部幂等, 失败静默):
#   ① 弹框前: 主窗口若最小化/隐藏, 先恢复它 (_restore_owner_window);
#   ② 弹框后: 用 after_idle 显式 deiconify + lift + focus_force
#      (_register_modal_dialog), 保证对话框真的在最前;
#   ③ 有 grab 对话框时接管 SC_RESTORE (见 SysTrayIcon 的窗口过程子类化), 改由
#      Tk 侧 deiconify() 恢复 —— deiconify 不受 grab 影响, 且会把被 ① 置成
#      withdrawn 的 transient 子窗口一并带回 normal;
#   ④ 主窗口重新显示后, 把登记表里所有非 normal 状态的对话框拉回 normal
#      (_reshow_active_modal_dialogs), 兜住 ① 留下的 withdrawn 状态。
# 另: 原生 messagebox 走 _RestoringMessagebox 包装 (见该类的说明)。
# ---------------------------------------------------------------------------
_ACTIVE_MODAL_DIALOGS = []   # 当前打开的对话框 (Toplevel), 后进先出 (末尾 = 最上层)


def _restore_owner_window(root_widget):
    """弹模态对话框前调用: 主窗口若处于最小化/隐藏状态, 先恢复并抬到最前。

    不恢复的话, 新建的 transient 子窗口会随隐藏的 owner 一起不可见, 而它的
    grab 又已经生效, 用户就会看到「点了图标没反应」的假死界面。
    """
    try:
        if root_widget.state() in ("iconic", "withdrawn"):
            root_widget.deiconify()
            root_widget.lift()
    except Exception:
        pass   # 窗口状态查询/恢复失败不应阻断弹框主流程


def _register_modal_dialog(root_widget, dialog):
    """登记对话框并保证它可见 (2026-09-25)。

    调用时机: 对话框已创建并设置了 transient 之后, 紧邻 grab_set() 前后均可。
    可见性动作放在 after_idle 里执行 —— 等当前构建函数完整返回、控件都 pack 完
    之后再显示, 避免出现「先显示空窗口再被控件撑大」的闪烁。

    模态与否不需要调用方声明: 重显示时用 dialog.grab_current() 判断它自己是否
    持有 grab, 因此模态对话框和非模态浮窗 (如会话列表窗口) 都能直接登记。
    """
    _restore_owner_window(root_widget)
    _ACTIVE_MODAL_DIALOGS.append(dialog)

    def _forget_dialog(event, target=dialog):
        """对话框销毁时从登记表移除 (只响应对话框自身, 忽略其子控件的 Destroy)。"""
        if event.widget is target:
            try:
                _ACTIVE_MODAL_DIALOGS.remove(target)
            except ValueError:
                pass

    dialog.bind("<Destroy>", _forget_dialog, add="+")

    def _ensure_visible():
        try:
            if not dialog.winfo_exists():
                return
            dialog.deiconify()
            dialog.lift()
            dialog.focus_force()
        except Exception:
            pass   # 可见性保障失败不能影响对话框本身的功能

    dialog.after_idle(_ensure_visible)


def _reshow_active_modal_dialogs():
    """主窗口重新显示时调用: 把仍打开的对话框重新抬回最前 (2026-09-25)。

    Windows 在 owner 最小化时会隐藏 transient 子窗口, 但 owner 恢复后不会自动
    把它们显示回来; 此时子窗口的 grab 仍在, 界面看起来就像卡死。
    这里用 withdraw + deiconify 强制重新映射 —— 单纯 deiconify 对 Tk 自认为
    「已是 normal 状态」的窗口是空操作, 必须先用 withdraw 把状态复位。

    末尾对持有 grab 的对话框再 grab_set 一次只是保险: 实测 (Tk 8.6 + Windows)
    withdraw/unmap 并不会释放本地 grab, 但个别环境组合下若不补这一手, 对话框
    能显示却失去模态, 代价仅一次幂等调用。
    """
    for dialog in list(_ACTIVE_MODAL_DIALOGS):
        try:
            if not dialog.winfo_exists():
                continue
            dialog.withdraw()
            dialog.deiconify()
            dialog.lift()
            if dialog.grab_current() == dialog:
                dialog.grab_set()   # 保险: 确保模态仍然生效
        except Exception:
            pass   # 单个对话框重显示失败不影响其余


class _RestoringMessagebox:
    """包装 tkinter.messagebox: 弹原生模态框前先确保主窗口可见 (2026-09-25)。

    与 _register_modal_dialog 处理的是同一类问题, 但原生模态框 (tk_messageBox)
    内部自己创建 Toplevel、弹完立即销毁, 没有可登记的窗口对象; 调用点又散落在
    十几处后台回调里 (安装/启动/停止/清理/更新完成的提示)。因此统一做一层薄
    包装: run_gui 里把 messagebox 这个名字换成本类实例, 所有
    showinfo / showerror / showwarning / askyesno 调用都会先走一次
    _restore_owner_window —— 不需要逐点修改, 也不会漏掉将来新增的调用。

    只转发实际用到的 4 个方法; 其他属性 (如 messagebox.YES 之类的常量) 由
    __getattr__ 透传到底层模块, 保证替换后行为完全一致。
    """

    def __init__(self, messagebox_module, root_widget):
        self._messagebox_module = messagebox_module
        self._root_widget = root_widget

    def _restore_then_call(self, method_name, *args, **kwargs):
        """先恢复主窗口, 再调用底层同名方法 (参数原样透传, 返回值原样返回)。"""
        _restore_owner_window(self._root_widget)
        method = getattr(self._messagebox_module, method_name)
        return method(*args, **kwargs)

    def showinfo(self, *args, **kwargs):
        return self._restore_then_call("showinfo", *args, **kwargs)

    def showerror(self, *args, **kwargs):
        return self._restore_then_call("showerror", *args, **kwargs)

    def showwarning(self, *args, **kwargs):
        return self._restore_then_call("showwarning", *args, **kwargs)

    def askyesno(self, *args, **kwargs):
        return self._restore_then_call("askyesno", *args, **kwargs)

    def __getattr__(self, name):
        """未显式转发的方法/常量直接从底层 tkinter.messagebox 模块取。"""
        return getattr(self._messagebox_module, name)


# ---------------------------------------------------------------------------
# tkinter 图形界面
# ---------------------------------------------------------------------------

def _show_about_dialog(root, tk, ttk):
    """弹出「关于」对话框: 作者 / 版本 / 本仓库 / 发布主页 / 官方 dsh 引用 (2026-08-16)。

    原为 run_gui 内的嵌套函数 (依赖闭包 root/tk/ttk), 2026-09-23 抽为模块级函数,
    依赖改为显式传参。控件 i18n 注册照旧写入模块级 _i18n_widgets, 不受搬迁影响。

    参数:
        root: 主窗口 (Toplevel 的 parent / transient 目标)
        tk:   tkinter 模块
        ttk:  tkinter.ttk 模块
    """
    about_window = tk.Toplevel(root)
    about_window.title(i18n.t('about.dialog_title'))
    about_window.resizable(False, False)
    about_window.geometry("500x525")
    about_window.transient(root)    # 依附主窗口
    _register_modal_dialog(root, about_window)   # 2026-09-25: 弹框前恢复主窗口 + 保证对话框可见
    about_window.grab_set()         # 模态, 关闭前不能操作主窗口

    # 主标题
    _iw_5835 = ttk.Label(about_window, text=i18n.t('about.main_title'),                   font=("Microsoft YaHei", 13, "bold"))
    _iw_5835.pack(pady=(18, 4))
    _i18n_widgets.append((_iw_5835, 'text', 'about.main_title'))
    _iw_5837 = ttk.Label(about_window, text=i18n.t('about.subtitle'),                   font=("Microsoft YaHei", 9), foreground="#666666")
    _iw_5837.pack(pady=(0, 12))
    _i18n_widgets.append((_iw_5837, 'text', 'about.subtitle'))

    # 信息表 (左标签 / 右取值)
    # 链接项: value 用 (url, 显示文本) 元组, 以可点击链接文字呈现, 鼠标手型 + 点击跳转
    info_items = [
        (i18n.t('about.author'), "刘俊亨"),
        (i18n.t('about.version'), "v" + GREEN_VERSION),
        (i18n.t('about.version_date'), GREEN_VERSION_DATE),
        (i18n.t('about.github_repo'), ("https://github.com/LiuJunheng/DeepSeekHarnessGreen",
                          "github.com/LiuJunheng/DeepSeekHarnessGreen")),
        (i18n.t('about.gitee_repo'), ("https://gitee.com/liujunheng/DeepSeekHarnessGreen",
                         "gitee.com/liujunheng/DeepSeekHarnessGreen")),
        (i18n.t('about.home_page'), (GREEN_HOME_PAGE_URL,
                       GREEN_HOME_PAGE_URL.replace("https://", ""))),
        (i18n.t('about.official_repo'), ("https://github.com/deepseek-ai/deepseek-harness",
                       "github.com/deepseek-ai/deepseek-harness")),
    ]
    info_frame = ttk.Frame(about_window)
    info_frame.pack(fill="x", padx=24, pady=4)
    for row_index, (label, value) in enumerate(info_items):
        ttk.Label(info_frame, text=label, font=("Microsoft YaHei", 9),
                  foreground="#666666").grid(row=row_index, column=0, sticky="w", pady=2, padx=(0, 14))
        if isinstance(value, tuple):
            # 链接项: 蓝色文字 + 手型光标 + 点击跳转
            url, link_text = value
            link_label = ttk.Label(info_frame, text=link_text, font=("Microsoft YaHei", 9),
                                   foreground="#0052d9", cursor="hand2")
            link_label.grid(row=row_index, column=1, sticky="w", pady=2)
            link_label.bind("<Button-1>", lambda _event, u=url: webbrowser.open(u))
        else:
            ttk.Label(info_frame, text=value, font=("Microsoft YaHei", 9)).grid(
                row=row_index, column=1, sticky="w", pady=2)

    # 绿色便携·本地化说明区块 (2026-08-16 补充: 强调所有文件与依赖全部本地化)
    local_frame = ttk.Frame(about_window)
    local_frame.pack(fill="x", padx=24, pady=(12, 0))
    _iw_5874 = ttk.Label(local_frame, text=i18n.t('about.local_title'), font=("Microsoft YaHei", 9, "bold"),                   foreground="#2f6f2f")
    _iw_5874.pack(anchor="w")
    _i18n_widgets.append((_iw_5874, 'text', 'about.local_title'))
    local_points = [
        i18n.t('about.local_point_1'),
        i18n.t('about.local_point_2'),
        i18n.t('about.local_point_3'),
        i18n.t('about.local_point_4'),
        i18n.t('about.local_point_5'),
        i18n.t('about.local_point_6'),
    ]
    for point in local_points:
        ttk.Label(local_frame, text=point, font=("Microsoft YaHei", 9),
                  foreground="#444444").pack(anchor="w", pady=1)

    # 按钮行 (仅关闭; 跳转统一用上方可点击链接文字)
    about_close_btn = ttk.Button(about_window, text=i18n.t('about.close'), command=about_window.destroy)
    about_close_btn.pack(pady=(18, 18))
    _i18n_widgets.append((about_close_btn, 'text', 'about.close'))


def _ask_close_choice_dialog(root, tk, ttk):
    """关闭时弹三选一对话框 (模态), 返回:
    "exit" 退出并停止服务; "tray" 最小化到托盘(服务继续); None 取消。
    这样"不关服务"时托盘/任务栏入口仍在, 可随时恢复, 与本项目期望一致。

    原为 run_gui 内的嵌套函数 (依赖闭包 root/tk/ttk), 2026-09-23 抽为模块级函数,
    依赖改为显式传参。

    参数:
        root: 主窗口 (Toplevel 的 parent / transient 目标, 也是居中计算的基准)
        tk:   tkinter 模块
        ttk:  tkinter.ttk 模块
    """
    choice = {"value": None}

    def choose(value):
        choice["value"] = value
        dialog.destroy()

    dialog = tk.Toplevel(root)
    dialog.title(i18n.t('close_dialog.title'))
    dialog.transient(root)
    _register_modal_dialog(root, dialog)   # 2026-09-25: 弹框前恢复主窗口 + 保证对话框可见
    dialog.grab_set()          # 模态: 关闭操作期间主窗口不响应
    dialog.resizable(False, False)

    label_frame = ttk.Frame(dialog, padding=14)
    label_frame.pack(fill="x")
    _iw_7672 = ttk.Label(label_frame, justify="left", text=i18n.t('close_dialog.label'))
    _iw_7672.pack(anchor="w")
    _i18n_widgets.append((_iw_7672, 'text', 'close_dialog.label'))

    button_row = ttk.Frame(dialog, padding=14)
    button_row.pack(fill="x")
    _iw_7676 = ttk.Button(button_row, text=i18n.t('close_dialog.cancel'),                    command=lambda: choose(None))
    _iw_7676.pack(side="right")
    _i18n_widgets.append((_iw_7676, 'text', 'close_dialog.cancel'))
    _iw_7678 = ttk.Button(button_row, text=i18n.t('close_dialog.minimize'),                    command=lambda: choose("tray"))
    _iw_7678.pack(side="right", padx=8)
    _i18n_widgets.append((_iw_7678, 'text', 'close_dialog.minimize'))
    _iw_7680 = ttk.Button(button_row, text=i18n.t('close_dialog.exit'),                    command=lambda: choose("exit"))
    _iw_7680.pack(side="right")
    _i18n_widgets.append((_iw_7680, 'text', 'close_dialog.exit'))

    # 居中于主窗口
    dialog.update_idletasks()
    pos_x = root.winfo_x() + (root.winfo_width() - dialog.winfo_reqwidth()) // 2
    pos_y = root.winfo_y() + (root.winfo_height() - dialog.winfo_reqheight()) // 2
    dialog.geometry("+%d+%d" % (pos_x, pos_y))

    root.wait_window(dialog)
    return choice["value"]


def _open_plugin_manager_dialog(app, root, tk, ttk, messagebox, filedialog):
    """插件管理窗口: 查看已安装 / 搜索 (npm + GitHub 官方话题页) / 安装 / 移除插件
    所有耗时操作都在后台线程执行, 通过 root.after 回主线程更新界面
    原为 run_gui 内的嵌套函数 (依赖闭包 app/root/tk/ttk/messagebox/filedialog),
    2026-09-23 抽为模块级函数, 依赖改为显式传参。
    """
    top = tk.Toplevel(root)
    top.title(i18n.t('plugin.title'))
    # 宽度与主启动器一致 (1160) 让右侧搜索结果列/版本列有足够空间 (2026-09-10)
    top.geometry("1160x680")
    top.minsize(1000, 580)

    profile = DEFAULT_PROFILE
    plugin_busy = [False]   # 本窗口忙碌标志, 防止重复操作
    plugin_checked = [False]  # 是否已跑过一次 npm 更新检查 (刷新后重置, 避免重复查)
    # 记录列表条目 -> 插件信息, 供右键菜单打开对应网页使用
    installed_item_urls = {}   # 左侧已安装: item_id -> 包名
    search_item_urls = {}      # 右侧搜索:  item_id -> {name, source, url}

    # ---------- 操作函数 (先全部定义, 再创建控件; 函数体内对控件的引用在调用时才解析) ----------
    def set_plugin_busy(busy):
        """设置本窗口忙碌状态, 统一禁用/恢复操作按钮"""
        plugin_busy[0] = busy
        button_state = "disabled" if busy else "normal"
        for button in (search_btn, load_github_btn, github_btn, load_rec_btn,
                       remove_btn, install_btn, manual_btn, local_install_btn,
                       enable_btn, disable_btn, refresh_btn, update_selected_btn):
            button.config(state=button_state)
        if not busy:
            plugin_status.set(i18n.t('plugin.status_ready'))

    def _apply_update_check_results(results):
        """把 npm 检查结果填回左侧 Treeview —— 有更新的第三方插件加 ★ + 标红。
        内置插件 (不在 results 里) 保持原样。"""
        result_by_name = {r["name"]: r for r in results}
        has_update_count = 0
        for item_id in installed_tree.get_children():
            pkg_name = installed_item_urls.get(item_id)
            if pkg_name is None:
                continue
            info = result_by_name.get(pkg_name)
            if info is None:
                continue  # 内置插件 / 非 npm 包 → 跳过
            if info["has_update"]:
                has_update_count += 1
                current_text = installed_tree.item(item_id, "text")
                if not current_text.startswith("★"):
                    installed_tree.item(item_id, text="★ " + current_text,
                                        tags=("has_update",))
        installed_tree.tag_configure("has_update", foreground="#dc2626")
        total = len(results)
        if has_update_count > 0:
            plugin_status.set(
                i18n.t('plugin.status_updates_found',
                       count=has_update_count, total=total))
        else:
            plugin_status.set(
                i18n.t('plugin.status_updates_all_up_to_date', total=total))
        plugin_checked[0] = True

    def refresh_installed():
        """本地刷新左侧已安装列表 (无网络) —— 恢复原版 3 列 (version/compat/state)。
        插件名的 ★ 标记会被清掉 (刷新 = 从头再来)。"""
        installed_tree.delete(*installed_tree.get_children())
        installed_item_urls.clear()
        plugin_checked[0] = False   # 刷新后重置检查状态
        dependencies = app.list_installed_plugins(profile)
        compat_label = {
            "ok": i18n.t('plugin.compat_ok'),
            "warn": i18n.t('plugin.compat_warn'),
            "no_core_dep": i18n.t('plugin.compat_nocore'),
            "unknown": i18n.t('plugin.compat_unknown'),
        }
        if not dependencies:
            installed_tree.insert("", "end", text=i18n.t('plugin.no_installed'),
                                  values=("", "", ""))
            return
        host_versions = app._host_core_versions()
        for package_name, version in sorted(dependencies.items()):
            state = app.get_plugin_state(package_name, profile)
            state_label = {"enabled": i18n.t('plugin.status_enabled'),
                           "disabled": i18n.t('plugin.status_disabled'),
                           "plain": "—", "missing": "—"}.get(state, "—")
            result = app.classify_installed_plugin_compat(package_name, host_versions, profile)
            compat_text = compat_label.get(result["status"], compat_label["unknown"])
            item_id = installed_tree.insert("", "end", text=package_name,
                                            values=(version, compat_text, state_label))
            installed_tree.item(item_id, tags=())
            installed_item_urls[item_id] = package_name

    def _run_async_update_check():
        """后台线程跑一次 npm 检查, 完成后把 ★ 标记填回 Treeview。
        刷新按钮和更新选中按钮都会调用 (更新选中会先等检查完成再继续)。"""
        plugin_status.set(i18n.t('plugin.status_checking_updates'))
        set_plugin_busy(True)
        def worker():
            try:
                results = app.check_plugin_updates(profile)
                root.after(0, lambda: _apply_update_check_results(results))
            except Exception as error:
                root.after(0, lambda: (
                    plugin_status.set(i18n.t('plugin.status_check_updates_fail')),
                    app.log("插件更新检查异常: %s" % error)))
            finally:
                root.after(0, lambda: set_plugin_busy(False))
        threading.Thread(target=worker, daemon=True).start()

    def on_refresh_installed():
        """刷新已安装列表 —— 本地读 + 自动后台查一次 npm 更新 (不阻塞)。"""
        refresh_installed()
        _run_async_update_check()

    def on_update_selected():
        """更新左侧树里选中的第三方插件 (逐个 dsh plugin add @latest)。
        若尚未跑过检查 (plugin_checked=False), 先自动跑一次 npm 检查再更新。"""
        selected = installed_tree.selection()
        if not selected:
            messagebox.showinfo(i18n.t('plugin.title'),
                                i18n.t('plugin.update_select_prompt'), parent=top)
            return

        def _do_update():
            """从已标记 ★ 的选中条目里挑出待更新包, 空则弹框 return (注意恢复 busy)。
            真正执行 pnpm 更新的 worker 自己管理 busy (set=True 后有 finally 保证恢复)。"""
            to_update = []
            for item_id in selected:
                pkg_name = installed_item_urls.get(item_id)
                if pkg_name is None:
                    continue
                tags = installed_tree.item(item_id, "tags") or ()
                if "has_update" in tags:
                    to_update.append(pkg_name)
            if not to_update:
                messagebox.showinfo(i18n.t('plugin.title'),
                                    i18n.t('plugin.update_none_pending'), parent=top)
                # 路径 A: pre_check 已经恢复了 busy (proceed 里先 restore 再 _do_update),
                # 这里不用再调; 路径 B: plugin_checked=True 直接调用 → 也没设过 busy
                return
            preview = "\n".join("  - %s" % n for n in to_update)
            if not messagebox.askyesno(
                    i18n.t('plugin.update_title'),
                    i18n.t('plugin.update_confirm', count=len(to_update), names=preview),
                    parent=top):
                return
            plugin_status.set(i18n.t('plugin.status_updating', count=len(to_update)))
            set_plugin_busy(True)
            def worker():
                try:
                    succeeded, failed = app.update_plugins(to_update, profile)
                    def report():
                        refresh_installed()
                        plugin_status.set(
                            i18n.t('plugin.status_update_done',
                                   ok=len(succeeded), fail=len(failed)))
                        if failed:
                            messagebox.showerror(
                                i18n.t('plugin.update_fail_title'),
                                i18n.t('plugin.update_fail_detail',
                                        ok=len(succeeded),
                                        fail=len(failed),
                                        details="\n".join(
                                            "%s: %s" % (n, m) for n, m in failed)),
                                parent=top)
                        else:
                            messagebox.showinfo(
                                i18n.t('plugin.update_done_title'),
                                i18n.t('plugin.update_done_detail',
                                       count=len(succeeded)),
                                parent=top)
                        # 更新完自动再查一次, 刷新 ★ 标记
                        _run_async_update_check()
                    root.after(0, report)
                except Exception as error:
                    root.after(0, lambda: (
                        messagebox.showerror(i18n.t('plugin.update_fail_title'),
                                              str(error), parent=top),
                        plugin_status.set(i18n.t('plugin.update_fail_title'))))
                finally:
                    root.after(0, lambda: set_plugin_busy(False))
            threading.Thread(target=worker, daemon=True).start()

        # 没检查过 → 自动触发一次 npm 检查, 检查完再更新
        if not plugin_checked[0]:
            plugin_status.set(i18n.t('plugin.status_checking_updates'))
            set_plugin_busy(True)
            def pre_check_worker():
                try:
                    results = app.check_plugin_updates(profile)
                    def proceed():
                        _apply_update_check_results(results)
                        # 检查阶段完成, 必须先恢复 busy 再进 _do_update
                        # (_do_update 里如果没包要更会弹框 return, 不会再碰 busy)
                        set_plugin_busy(False)
                        _do_update()
                    root.after(0, proceed)
                except Exception as error:
                    root.after(0, lambda: (
                        messagebox.showerror(i18n.t('plugin.status_check_updates_fail'),
                                              str(error), parent=top),
                        set_plugin_busy(False)))
            threading.Thread(target=pre_check_worker, daemon=True).start()
        else:
            _do_update()


    def show_search_results(plugins, default_source):
        """把搜索结果填入右侧列表; default_source 为 'npm' 或 'github'"""
        search_tree.delete(*search_tree.get_children())
        search_item_urls.clear()
        if not plugins:
            # 分类列已去掉, values 只剩 (source, version, description) 三列 (2026-09-10)
            search_tree.insert("", "end", text=i18n.t('plugin.search_no_result'), values=(default_source, "", ""))
            plugin_status.set(i18n.t('plugin.search_no_result'))
            return
        for plugin in plugins:
            item_source = plugin.get("source", default_source)
            item_id = search_tree.insert("", "end",
                                         text=plugin["name"],
                                         values=(item_source,
                                                 plugin.get("version", ""),
                                                 plugin.get("description", "")))
            # 记录每个条目对应的网址, 供右键菜单打开页面使用; spec 为显式安装标识 (推荐项才有)
            search_item_urls[item_id] = {
                "name": plugin["name"],
                "category": plugin.get("category", ""),
                "source": item_source,
                "url": plugin.get("url", ""),
                "spec": plugin.get("spec", ""),
            }
        plugin_status.set(i18n.t('plugin.status_results', count=len(plugins)))

    def do_search():
        """搜索插件 (npm 注册表, 国内镜像优先)"""
        if plugin_busy[0]:
            return
        keyword = keyword_var.get().strip() or "dsh-plugin"
        set_plugin_busy(True)
        plugin_status.set(i18n.t('plugin.status_searching', keyword=keyword))
        def worker():
            try:
                plugins = app.search_npm_plugins(keyword)
                # 纯 npm 结果: 后台再补前若干个的"核心兼容"标记 (其余保持版本号原样)
                enriched = app.enrich_npm_plugins(plugins)
                root.after(0, lambda: show_search_results(enriched, "npm"))
            except Exception as error:
                root.after(0, lambda: (messagebox.showerror(i18n.t('plugin.search_fail'), str(error), parent=top),
                                       plugin_status.set(i18n.t('plugin.status_search_fail'))))
            finally:
                root.after(0, lambda: set_plugin_busy(False))
        threading.Thread(target=worker, daemon=True).start()

    def do_load_github():
        """抓取 GitHub 官方话题页热门仓库并填入搜索结果"""
        if plugin_busy[0]:
            return
        set_plugin_busy(True)
        plugin_status.set(i18n.t('plugin.status_github_loading'))
        def worker():
            try:
                plugins = app.fetch_github_topic_plugins()
                root.after(0, lambda: show_search_results(plugins, "github"))
            except Exception as error:
                root.after(0, lambda: (messagebox.showerror(i18n.t('plugin.load_fail'), str(error), parent=top),
                                       plugin_status.set(i18n.t('plugin.status_load_fail'))))
            finally:
                root.after(0, lambda: set_plugin_busy(False))
        threading.Thread(target=worker, daemon=True).start()

    def do_load_recommended():
        """加载内置推荐插件列表。npm 源推荐项后台拉真实版本 + 兼容状态 (与搜索结果一致);
        github 源无法本地比对核心版本, 版本列显示"不明" (2026-09-10)"""
        if plugin_busy[0]:
            return
        items = [dict(item) for item in RECOMMENDED_PLUGINS]
        set_plugin_busy(True)
        plugin_status.set(i18n.t('plugin.status_rec_loading'))
        def worker():
            try:
                host_versions = app._host_core_versions()
                unknown_text = i18n.t('plugin.compat_unknown')
                status_label = {
                    "ok": i18n.t('plugin.compat_ok'),
                    "warn": i18n.t('plugin.compat_warn'),
                    "unknown": unknown_text,
                }
                for item in items:
                    if item.get("source") == "npm":
                        # npm 源: 用真实的 npm 包名拉版本 + 兼容 (spec 即包名, 可能与显示名不同, 如 dshmarket)
                        package_name = item.get("spec") or item.get("name")
                        manifest = app.fetch_plugin_manifest(package_name)
                        if manifest is not None:
                            result = _classify_core_compat(manifest, host_versions)
                            label = status_label.get(result["status"], unknown_text)
                            base_version = str(manifest.get("version") or "").lstrip("v")
                            version_text = ("v%s" % base_version) if base_version else "latest"
                            item["version"] = "%s [%s]" % (version_text, label)
                            if result.get("detail"):
                                item["_compat_detail"] = result["detail"]
                        else:
                            item["version"] = unknown_text
                    else:
                        # github 源: 无法本地比对核心版本, 显示"不明"
                        item["version"] = unknown_text
                root.after(0, lambda: (show_search_results(items, i18n.t('plugin.source_recommended')),
                                       plugin_status.set(i18n.t('plugin.status_rec_loaded', count=len(items)))))
            except Exception as error:
                root.after(0, lambda: (show_search_results(items, i18n.t('plugin.source_recommended')),
                                       plugin_status.set(i18n.t('plugin.status_rec_partial', count=len(items), error=error))))
            finally:
                root.after(0, lambda: set_plugin_busy(False))
        threading.Thread(target=worker, daemon=True).start()

    def do_open_github_topic():
        """在浏览器打开 GitHub 官方话题页 (完整入口, 可翻页浏览更多)"""
        webbrowser.open(GITHUB_TOPIC_URL)

    def build_open_urls(item_info):
        """根据条目信息构造可打开的网址列表
        返回 [(显示名, url), ...]; 推荐项 GitHub 标识用仓库地址, 其余用 npm 页面 + GitHub 搜索兜底"""
        name = item_info["name"]
        spec = item_info.get("spec", "")
        raw_url = item_info.get("url", "")
        url_list = []
        # 推荐项 GitHub 标识: 直接打开仓库地址; 仓库名不等于 npm 包名, 不给无效的 npm 页
        if spec.startswith("github:"):
            repo = spec[len("github:"):]
            url_list.append((i18n.t('plugin.menu_open_github_repo'),
                             raw_url or "https://github.com/%s" % repo))
            url_list.append((i18n.t('plugin.menu_open_github_search'),
                             "https://github.com/search?q=%s" % urllib.parse.quote(name)))
        else:
            # npm 包 / 搜索来源: 打开 npm 页面, 以及 GitHub 搜索
            url_list.append((i18n.t('plugin.menu_open_npm_page'),
                             "https://www.npmjs.com/package/%s" % urllib.parse.quote(name)))
            url_list.append((i18n.t('plugin.menu_open_github_search'),
                             "https://github.com/search?q=%s" % urllib.parse.quote(name)))
        return url_list

    def on_plugin_right_click(tree, item_urls, event):
        """Treeview 右键菜单: 打开对应网页 (npm / GitHub)
        tree 为被点击的 Treeview, item_urls 为条目映射表, event 为鼠标事件"""
        row_id = tree.identify_row(event.y)
        if not row_id:
            return
        tree.selection_set(row_id)
        info = item_urls.get(row_id)
        if info is None:
            return
        context_menu = tk.Menu(top, tearoff=0)
        for label, url in build_open_urls(info):
            context_menu.add_command(label=label, command=lambda u=url: webbrowser.open(u))
        context_menu.add_separator()
        context_menu.add_command(label=i18n.t('plugin.menu_copy_name'),
                                 command=lambda: root.clipboard_append(info["name"]))
        context_menu.tk_popup(event.x_root, event.y_root)

    def resolve_selected_spec():
        """取搜索结果选中项的安装规格与显示名
        返回 (安装规格, 显示名); 未选中或空条目返回 (None, None)"""
        selection = search_tree.selection()
        if not selection:
            return None, None
        package_name = search_tree.item(selection[0], "text")
        if package_name.startswith("("):
            return None, None
        # 推荐项: 优先用显式 spec (可能为 github:<repo> 或 npm 包名)
        item_spec = search_item_urls.get(selection[0], {}).get("spec", "")
        if item_spec:
            return item_spec, package_name
        # 搜索来源: 依来源列判断 (values 首项即 source; 分类列已去掉, 勿用 [1]) (2026-09-10)
        item_source = search_tree.item(selection[0], "values")[0]
        if item_source == "github":
            return "github:%s" % package_name, package_name
        return package_name, package_name

    def on_install_selected():
        """安装搜索结果中选中的插件"""
        if plugin_busy[0]:
            return
        spec, display_name = resolve_selected_spec()
        if spec is None:
            messagebox.showinfo(i18n.t('plugin.title'), i18n.t('plugin.install_select_prompt'), parent=top)
            return
        do_install(spec, display_name)

    def on_manual_install():
        """手动输入安装规格并安装"""
        if plugin_busy[0]:
            return
        spec = manual_var.get().strip()
        if not spec:
            messagebox.showinfo(i18n.t('plugin.title'),
                                i18n.t('plugin.manual_install_prompt'),
                                parent=top)
            return
        do_install(spec, spec)

    def on_install_local():
        """选择本地插件文件夹 (含 package.json) 并安装, 重启服务后生效"""
        if plugin_busy[0]:
            return
        default_plugins_dir = os.path.join(BASE_DIR, "plugins")
        if not os.path.isdir(default_plugins_dir):
            default_plugins_dir = BASE_DIR
        folder = filedialog.askdirectory(
            title=i18n.t('plugin.local_dir_title'),
            initialdir=default_plugins_dir,
            parent=top)
        if not folder:
            return
        if not messagebox.askyesno(
                i18n.t('plugin.local_install_title'),
                i18n.t('plugin.local_install_confirm', path=folder),
                parent=top):
            return
        spec = "file:" + os.path.abspath(folder).replace("\\", "/")
        do_install(spec, os.path.basename(folder))

    def on_install_bundled():
        """一键安装 + 同步程序目录 plugins/ 下所有内置插件:
        未安装的自动补装, 已安装的自动更新为最新源码 (附带检查更新操作)。
        复用 install_bundled_plugins() + update_bundled_plugins(), 与「安装环境」里
        的自动安装同一实现; 更新为增量: 逐文件哈希对比, 只写变化的文件"""
        if plugin_busy[0]:
            return
        if not app.bundled_plugin_dirs():
            messagebox.showinfo(i18n.t('plugin.title'), i18n.t('plugin.bundled_none'), parent=top)
            return
        if not messagebox.askyesno(
                i18n.t('plugin.bundled_install_title'),
                i18n.t('plugin.bundled_install_confirm', names="\n".join(
                    os.path.basename(folder) for folder in app.bundled_plugin_dirs())),
                parent=top):
            return
        set_plugin_busy(True)
        plugin_status.set(i18n.t('plugin.status_bundled_installing'))
        def worker():
            try:
                installed_now, _skipped, failed_install = \
                    app.install_bundled_plugins(profile)
                updated, up_to_date, _not_installed, failed_update = \
                    app.update_bundled_plugins(profile)
                summary = []
                if installed_now:
                    summary.append("%s: %s" % (i18n.t('plugin.bundled_new'), ", ".join(installed_now)))
                if updated:
                    summary.append("%s: %s" % (i18n.t('plugin.bundled_updated'), ", ".join(updated)))
                if up_to_date:
                    summary.append("%s: %s" % (i18n.t('plugin.bundled_latest'), ", ".join(up_to_date)))
                if failed_install:
                    summary.append("%s: %s" % (i18n.t('plugin.bundled_install_failed'), ", ".join(failed_install)))
                if failed_update:
                    summary.append("%s: %s" % (i18n.t('plugin.bundled_update_failed'), "; ".join(
                        "%s(%s)" % (name, reason) for name, reason in failed_update)))
                message = "\n".join(summary) if summary else i18n.t('plugin.bundled_nothing')
                root.after(0, lambda: (refresh_installed(),
                                       messagebox.showinfo(i18n.t('plugin.install_title'), message, parent=top),
                                       plugin_status.set(i18n.t('plugin.status_bundled_done'))))
            except Exception as error:
                root.after(0, lambda: (messagebox.showerror(i18n.t('plugin.status_install_fail'), str(error), parent=top),
                                       plugin_status.set(i18n.t('plugin.status_install_fail'))))
            finally:
                root.after(0, lambda: set_plugin_busy(False))
        threading.Thread(target=worker, daemon=True).start()

    def do_install(spec, display_name):
        """后台线程执行插件安装"""
        set_plugin_busy(True)
        plugin_status.set(i18n.t('plugin.status_installing', name=display_name))
        def worker():
            try:
                app.install_plugin(spec, profile)
                root.after(0, lambda: (refresh_installed(),
                                       plugin_status.set(i18n.t('plugin.status_installed', name=display_name))))
            except Exception as error:
                root.after(0, lambda: (messagebox.showerror(i18n.t('plugin.status_install_fail'), str(error), parent=top),
                                       plugin_status.set(i18n.t('plugin.status_install_fail'))))
            finally:
                root.after(0, lambda: set_plugin_busy(False))
        threading.Thread(target=worker, daemon=True).start()

    def auto_sync_bundled_on_open():
        """打开插件管理窗口即自动同步一次内置插件 (无需单独按钮):
        把已安装的内置插件更新为 plugins/ 最新源码, 结果写入状态栏。"""
        try:
            updated, up_to_date, _not_installed, failed = \
                app.update_bundled_plugins(profile)
            if updated:
                root.after(0, lambda: (refresh_installed(),
                                       plugin_status.set(i18n.t('plugin.status_auto_updated',
                                                                names=", ".join(updated)))))
            elif failed:
                root.after(0, lambda: plugin_status.set(
                    i18n.t('plugin.status_sync_failed', details="; ".join(
                        "%s(%s)" % (name, reason) for name, reason in failed))))
            else:
                root.after(0, lambda: plugin_status.set(
                    i18n.t('plugin.status_uptodate', count=len(up_to_date))))
        except Exception as error:
            root.after(0, lambda: plugin_status.set(i18n.t('plugin.status_sync_error', error=error)))

    def _collect_selected_package_names():
        """从已安装 Treeview 取所有选中条目的包名, 过滤掉 category 分组行 (以 "(" 开头的 text).
        返回合法包名列表; 无选中时返回空列表。"""
        selection = installed_tree.selection()
        package_names = []
        for row_id in selection:
            text = installed_tree.item(row_id, "text")
            if text and not text.startswith("("):
                package_names.append(text)
        return package_names

    def on_remove():
        """批量移除左侧选中的已安装插件 (支持多选, Ctrl/Shift 点击 Treeview 多行)"""
        if plugin_busy[0]:
            return
        package_names = _collect_selected_package_names()
        if not package_names:
            messagebox.showinfo(i18n.t('plugin.title'), i18n.t('plugin.remove_select_prompt'), parent=top)
            return
        if len(package_names) == 1:
            confirm_msg = i18n.t('plugin.remove_confirm_single', name=package_names[0])
        else:
            confirm_msg = "确定要移除以下 %d 个插件吗?\n\n%s" % (
                len(package_names), "\n".join("· " + name for name in package_names))
        if not messagebox.askyesno(i18n.t('plugin.remove_title'), confirm_msg, parent=top):
            return
        set_plugin_busy(True)
        plugin_status.set(i18n.t('plugin.status_removing', count=len(package_names)))
        def worker():
            removed_ok = []
            removed_fail = []
            for package_name in package_names:
                try:
                    app.remove_plugin(package_name, profile)
                    removed_ok.append(package_name)
                except Exception as error:
                    removed_fail.append((package_name, str(error)))
            summary_parts = []
            if removed_ok:
                summary_parts.append(i18n.t('plugin.removed_ok_fmt', count=len(removed_ok), names=", ".join(removed_ok)))
            if removed_fail:
                summary_parts.append(i18n.t('plugin.removed_fail_fmt', count=len(removed_fail), details="; ".join(
                    "%s(%s)" % (name, reason) for name, reason in removed_fail)))
            summary_text = "\n".join(summary_parts) if summary_parts else i18n.t('plugin.no_removed')
            root.after(0, lambda: (refresh_installed(),
                                   messagebox.showinfo(i18n.t('plugin.remove_title'), summary_text, parent=top),
                                   plugin_status.set(i18n.t('plugin.status_remove_done', summary=summary_text.split("\n")[0])),
                                   set_plugin_busy(False)))  # 复用开关: 结束后必须恢复正常按钮, 否则一直禁用
        threading.Thread(target=worker, daemon=True).start()

    def on_toggle(enable):
        """批量启用/停用左侧选中的插件 (支持多选, Ctrl/Shift 点击 Treeview 多行)"""
        if plugin_busy[0]:
            return
        package_names = _collect_selected_package_names()
        if not package_names:
            messagebox.showinfo(i18n.t('plugin.title'), i18n.t('plugin.toggle_select_prompt'), parent=top)
            return
        action = i18n.t('plugin.action_enable') if enable else i18n.t('plugin.action_disable')
        toggle_title = i18n.t('plugin.toggle_title', action=action)
        if len(package_names) == 1:
            confirm_msg = i18n.t('plugin.toggle_confirm_single', action=action, name=package_names[0])
        else:
            confirm_msg = i18n.t('plugin.toggle_confirm_multi', count=len(package_names),
                                 action=action, names="\n".join("· " + name for name in package_names))
        if not messagebox.askyesno(toggle_title, confirm_msg, parent=top):
            return
        bundle_ok = []      # 成功启停 (声明了 dsh.bundle)
        bundle_skip = []    # 跳过 (未声明 dsh.bundle, 非 bundle 插件)
        bundle_fail = []    # 异常
        for package_name in package_names:
            try:
                ok = app.set_plugin_enabled(package_name, profile, enabled=enable)
                if ok:
                    bundle_ok.append(package_name)
                else:
                    bundle_skip.append(package_name)
            except Exception as error:
                bundle_fail.append((package_name, str(error)))
        summary_parts = []
        if bundle_ok:
            summary_parts.append(i18n.t('plugin.toggle_summary_ok', action=action,
                                        count=len(bundle_ok), names=", ".join(bundle_ok)))
        if bundle_skip:
            summary_parts.append(i18n.t('plugin.toggle_summary_skip', count=len(bundle_skip),
                                        names=", ".join(bundle_skip)))
        if bundle_fail:
            summary_parts.append(i18n.t('plugin.toggle_summary_fail', count=len(bundle_fail), details="; ".join(
                "%s(%s)" % (name, reason) for name, reason in bundle_fail)))
        summary_text = "\n".join(summary_parts) if summary_parts else i18n.t('plugin.no_toggle')
        refresh_installed()
        messagebox.showinfo(toggle_title, summary_text, parent=top)
        plugin_status.set(i18n.t('plugin.status_toggle_done', action=action, summary=summary_text.split("\n")[0]))

    # ---------- 顶部工具栏 ----------
    toolbar = ttk.Frame(top)
    toolbar.pack(fill="x", padx=10, pady=(10, 6))

    _iw_7245 = ttk.Label(toolbar, text=i18n.t('plugin.search_label'))
    _iw_7245.pack(side="left")
    _i18n_widgets.append((_iw_7245, 'text', 'plugin.search_label'))
    keyword_var = tk.StringVar(value="dsh-plugin")
    keyword_entry = ttk.Entry(toolbar, textvariable=keyword_var, width=28)
    keyword_entry.pack(side="left", padx=(6, 6))

    ttk.Label(toolbar, text="  ").pack(side="left")

    _iw_7252 = ttk.Label(toolbar, text=i18n.t('plugin.github_label'))
    _iw_7252.pack(side="left")
    _i18n_widgets.append((_iw_7252, 'text', 'plugin.github_label'))
    github_btn = ttk.Button(toolbar, text=i18n.t('plugin.github_btn'), command=do_open_github_topic)
    _i18n_widgets.append((github_btn, 'text', 'plugin.github_btn'))
    github_btn.pack(side="left", padx=(6, 0))

    bundled_btn = ttk.Button(toolbar, text=i18n.t('plugin.bundled_btn'),
                             command=on_install_bundled)
    _i18n_widgets.append((bundled_btn, 'text', 'plugin.bundled_btn'))
    bundled_btn.pack(side="left", padx=(12, 0))
    _iw_7259 = ttk.Label(toolbar, text=i18n.t('plugin.bundled_hint'))
    _iw_7259.pack(side="left", padx=(6, 0))
    _i18n_widgets.append((_iw_7259, 'text', 'plugin.bundled_hint'))

    # ---------- 中间: 左右两个面板 ----------
    middle = ttk.Panedwindow(top, orient="horizontal")
    middle.pack(fill="both", expand=True, padx=10, pady=6)

    # 左侧: 已安装插件
    installed_frame = ttk.LabelFrame(middle, text=i18n.t('plugin.installed_tab', profile=profile))
    _i18n_widgets.append((installed_frame, 'text', 'plugin.installed_tab'))
    # 左:右 = 1:2, 右侧看到更多结果且版本列有空间; 窗口已加宽到 1160, 权重无需过于悬殊 (2026-09-10)
    middle.add(installed_frame, weight=1)
    # 列表区: 左 Treeview + 右垂直滚动条 (方便上下滑动)
    installed_body = ttk.Frame(installed_frame)
    installed_body.pack(fill="both", expand=True, padx=6, pady=6)
    # selectmode="extended": 允许多选 (Ctrl+点击 逐个选, Shift+点击 连选)
    installed_tree = ttk.Treeview(installed_body, columns=("version", "compat", "state"),
                                  show="tree headings", selectmode="extended")
    installed_tree.heading("#0", text=i18n.t('plugin.column_name'))
    installed_tree.heading("version", text=i18n.t('plugin.column_version'))
    installed_tree.heading("compat", text=i18n.t('plugin.column_compat'))
    installed_tree.heading("state", text=i18n.t('plugin.column_status'))
    # 列宽保持原版 (2026-09-18: 恢复 layout, latest 不再是独立列而是 ★ 标记)
    installed_tree.column("#0", width=120)
    installed_tree.column("version", width=66, anchor="center")
    installed_tree.column("compat", width=88, anchor="center")
    installed_tree.column("state", width=52, anchor="center")
    installed_scrollbar = ttk.Scrollbar(installed_body, orient="vertical",
                                        command=installed_tree.yview)
    installed_tree.configure(yscrollcommand=installed_scrollbar.set)
    installed_tree.pack(side="left", fill="both", expand=True)
    installed_scrollbar.pack(side="right", fill="y")

    installed_buttons = ttk.Frame(installed_frame)
    installed_buttons.pack(fill="x", padx=6, pady=(0, 6))
    remove_btn = ttk.Button(installed_buttons, text=i18n.t('plugin.batch_remove'), command=on_remove)
    _i18n_widgets.append((remove_btn, 'text', 'plugin.batch_remove'))
    remove_btn.pack(side="left")
    enable_btn = ttk.Button(installed_buttons, text=i18n.t('plugin.batch_enable'), command=lambda: on_toggle(True))
    _i18n_widgets.append((enable_btn, 'text', 'plugin.batch_enable'))
    enable_btn.pack(side="left", padx=(6, 0))
    disable_btn = ttk.Button(installed_buttons, text=i18n.t('plugin.batch_disable'), command=lambda: on_toggle(False))
    _i18n_widgets.append((disable_btn, 'text', 'plugin.batch_disable'))
    disable_btn.pack(side="left", padx=(6, 0))
    refresh_btn = ttk.Button(installed_buttons, text=i18n.t('plugin.refresh'), command=on_refresh_installed)
    refresh_btn.pack(side="left", padx=(6, 0))
    _i18n_widgets.append((refresh_btn, 'text', 'plugin.refresh'))
    update_selected_btn = ttk.Button(installed_buttons, text=i18n.t('plugin.update_selected'),
                                     command=on_update_selected)
    update_selected_btn.pack(side="left", padx=(10, 0))
    _i18n_widgets.append((update_selected_btn, 'text', 'plugin.update_selected'))
    _iw_7295 = ttk.Label(installed_buttons, text=i18n.t('plugin.multi_select_hint'), foreground="#666666")
    _iw_7295.pack(side="left", padx=(8, 0))
    _i18n_widgets.append((_iw_7295, 'text', 'plugin.multi_select_hint'))

    # 右侧: 搜索结果
    search_frame = ttk.LabelFrame(middle, text=i18n.t('plugin.search_tab'))
    _i18n_widgets.append((search_frame, 'text', 'plugin.search_tab'))
    middle.add(search_frame, weight=2)
    # 列表区: 左 Treeview + 右垂直滚动条 (方便上下滑动)
    search_body = ttk.Frame(search_frame)
    search_body.pack(fill="both", expand=True, padx=6, pady=6)
    search_tree = ttk.Treeview(search_body, columns=("source", "version", "description"), show="tree headings")
    search_tree.heading("#0", text=i18n.t('plugin.column_name'))
    search_tree.heading("source", text=i18n.t('plugin.column_source'))
    search_tree.heading("version", text=i18n.t('version_select.version_column'))
    search_tree.heading("description", text=i18n.t('plugin.column_desc'))
    # 列宽留足余量: 总和需明显小于面板宽度, 否则 pack 会把右侧滚动条压缩成 1x1.
    # 版本列会显示 "v0.48.0 [预估兼容]" 这类较长文本, 需要显著加宽 (2026-09-10 去掉分类列后调整).
    search_tree.column("#0", width=150)
    search_tree.column("source", width=52, anchor="center")
    search_tree.column("version", width=160, anchor="center")
    search_tree.column("description", width=190, stretch=True)
    search_scrollbar = ttk.Scrollbar(search_body, orient="vertical",
                                     command=search_tree.yview)
    search_tree.configure(yscrollcommand=search_scrollbar.set)
    search_tree.pack(side="left", fill="both", expand=True)
    search_scrollbar.pack(side="right", fill="y")

    search_buttons = ttk.Frame(search_frame)
    search_buttons.pack(fill="x", padx=6, pady=(0, 6))
    # 按钮顺序: 「加载推荐」在前,「搜索npm插件」在后 (2026-09-10 用户要求对调)
    load_rec_btn = ttk.Button(search_buttons, text=i18n.t('plugin.load_recommended'), command=do_load_recommended)
    _i18n_widgets.append((load_rec_btn, 'text', 'plugin.load_recommended'))
    load_rec_btn.pack(side="left")
    search_btn = ttk.Button(search_buttons, text=i18n.t('plugin.search_btn'), command=do_search)
    _i18n_widgets.append((search_btn, 'text', 'plugin.search_btn'))
    search_btn.pack(side="left", padx=(6, 0))
    load_github_btn = ttk.Button(search_buttons, text=i18n.t('plugin.load_github_hot'), command=do_load_github)
    _i18n_widgets.append((load_github_btn, 'text', 'plugin.load_github_hot'))
    load_github_btn.pack(side="left", padx=(6, 0))
    install_btn = ttk.Button(search_buttons, text=i18n.t('plugin.install_selected'), command=on_install_selected)
    _i18n_widgets.append((install_btn, 'text', 'plugin.install_selected'))
    install_btn.pack(side="left", padx=(6, 0))

    # ---------- 手动安装栏 ----------
    manual_frame = ttk.Frame(top)
    manual_frame.pack(fill="x", padx=10, pady=(0, 6))
    _iw_7336 = ttk.Label(manual_frame, text=i18n.t('plugin.manual_install_hint'))
    _iw_7336.pack(side="left")
    _i18n_widgets.append((_iw_7336, 'text', 'plugin.manual_install_hint'))
    manual_var = tk.StringVar()
    manual_entry = ttk.Entry(manual_frame, textvariable=manual_var, width=48)
    manual_entry.pack(side="left", padx=(6, 6))
    manual_btn = ttk.Button(manual_frame, text=i18n.t('plugin.install_btn'), command=on_manual_install)
    _i18n_widgets.append((manual_btn, 'text', 'plugin.install_btn'))
    manual_btn.pack(side="left")
    local_install_btn = ttk.Button(manual_frame, text=i18n.t('plugin.local_install'),
                                   command=on_install_local)
    _i18n_widgets.append((local_install_btn, 'text', 'plugin.local_install'))
    local_install_btn.pack(side="left", padx=(8, 0))
    _iw_7345 = ttk.Label(manual_frame, text=i18n.t('plugin.local_hint'),                   foreground="#666666")
    _iw_7345.pack(side="left", padx=(8, 0))
    _i18n_widgets.append((_iw_7345, 'text', 'plugin.local_hint'))

    # ---------- 底部状态栏 ----------
    plugin_status = tk.StringVar(value=i18n.t('plugin.status_ready'))
    ttk.Label(top, textvariable=plugin_status, font=("Microsoft YaHei", 9),
              foreground="#555555").pack(side="bottom", fill="x", padx=10, pady=(0, 8), anchor="w")

    # 右键菜单: 已安装列表 -> npm 页面 / 复制包名 (内置插件更新在打开窗口时自动进行,
    # 无需单独入口); 搜索列表 -> 对应网页 (npm / GitHub) 或复制包名
    def on_installed_right_click(event):
        """已安装列表右键: 打开 npm 页面 / 复制包名"""
        row_id = installed_tree.identify_row(event.y)
        if not row_id:
            return
        installed_tree.selection_set(row_id)
        package_name = installed_item_urls.get(row_id)
        if not package_name:
            return
        context_menu = tk.Menu(top, tearoff=0)
        context_menu.add_command(
            label=i18n.t('plugin.menu_open_npm_page'),
            command=lambda: webbrowser.open(
                "https://www.npmjs.com/package/%s" % urllib.parse.quote(package_name)))
        context_menu.add_command(label=i18n.t('plugin.menu_copy_name'),
                                 command=lambda: root.clipboard_append(package_name))
        context_menu.tk_popup(event.x_root, event.y_root)

    installed_tree.bind("<Button-3>", on_installed_right_click)
    search_tree.bind("<Button-3>",
                     lambda event: on_plugin_right_click(search_tree,
                                                         search_item_urls, event))

    # 初始刷新已安装列表; 回车触发搜索
    refresh_installed()
    keyword_entry.bind("<Return>", lambda event: do_search())

    # 打开窗口即自动同步一次内置插件 (2026-08-27): 源码随绿色版更新后,
    # 打开插件管理即可把已装副本更新到最新, 无需单独更新按钮
    threading.Thread(target=auto_sync_bundled_on_open, daemon=True).start()


def run_gui():
    """以 tkinter 图形界面方式运行"""
    global _i18n_widgets, _i18n_stringvars
    try:
        import tkinter as tk
        from tkinter import ttk, messagebox, filedialog
    except ImportError:
        print("未找到 tkinter 支持, 请使用官方 python.org 安装的 Python。")
        print("无界面模式下请运行: python launcher.py --start")
        sys.exit(1)

    app = Launcher()
    is_busy = [False]   # 用列表包装, 闭包内可赋值

    # ---------- 单实例检测 (2026-08-16): 已有一个启动器时, 激活旧窗口并退出本实例 ----------
    # 放在创建主窗口之前, 避免重复起服务/重复初始化占用资源
    mutex_handle, is_new_instance = _acquire_single_instance()
    if not is_new_instance:
        # 已有实例在运行: 把旧窗口调到前台 (托盘隐藏态也一并恢复显示)
        if _activate_existing_launcher():
            if mutex_handle:
                ctypes.windll.kernel32.CloseHandle(mutex_handle)
            return   # 激活成功, 本实例直接退出, 不再创建窗口
        # 旧实例可能还在初始化(窗口未创建), 短等待后重试几次
        for _ in range(10):
            time.sleep(0.3)
            if _activate_existing_launcher():
                if mutex_handle:
                    ctypes.windll.kernel32.CloseHandle(mutex_handle)
                return
        # 互斥量存在但找不到窗口: 提示用户后退出
        root_tmp = tk.Tk()
        root_tmp.withdraw()
        messagebox.showwarning(
            i18n.t('single_instance.dialog_title'),
            i18n.t('single_instance.already_running'),
            parent=root_tmp)
        root_tmp.destroy()
        return
    # 本实例是第一个: 模块级持有互斥量句柄, 防止 GC 提前释放导致单实例失效
    global _SINGLE_INSTANCE_MUTEX_HANDLE
    _SINGLE_INSTANCE_MUTEX_HANDLE = mutex_handle

    root = tk.Tk()
    root.title(i18n.t('window.title'))
    # 恢复上次保存的主窗口尺寸 (2026-11-01); 数值非法时回退默认值,
    # 再统一夹到最小尺寸以下 (防止旧配置/手改配置把窗口压得太小)
    try:
        saved_launcher_width = int(app.config.get(
            "launcher_window_width", LAUNCHER_WINDOW_DEFAULT_WIDTH))
        saved_launcher_height = int(app.config.get(
            "launcher_window_height", LAUNCHER_WINDOW_DEFAULT_HEIGHT))
    except (TypeError, ValueError):
        saved_launcher_width = LAUNCHER_WINDOW_DEFAULT_WIDTH
        saved_launcher_height = LAUNCHER_WINDOW_DEFAULT_HEIGHT
    launcher_width = max(LAUNCHER_WINDOW_MIN_WIDTH, saved_launcher_width)
    launcher_height = max(LAUNCHER_WINDOW_MIN_HEIGHT, saved_launcher_height)
    root.geometry("%dx%d" % (launcher_width, launcher_height))
    root.minsize(LAUNCHER_WINDOW_MIN_WIDTH, LAUNCHER_WINDOW_MIN_HEIGHT)

    # ---------- messagebox 统一包装 (2026-09-25) ----------
    # 本函数内后续所有 messagebox.xxx 调用改走包装对象: 弹原生模态框前先确保主窗口
    # 可见。原因见 _RestoringMessagebox / _register_modal_dialog 的说明 —— 主窗口
    # 最小化时弹出(或已存在)的模态框会被 Windows 随 owner 一起隐藏, 但输入已被
    # 抓走, 表现为「点任务栏图标看不到界面, 像卡死」。
    # 注意: 上面单实例检测分支里的那次 showwarning 用的是原生 messagebox, 那时
    # root 还没创建, 且它显式传了 parent=root_tmp, 不受此处替换影响。
    messagebox = _RestoringMessagebox(messagebox, root)

    # ---------- 窗口图标 (2026-08-16): 自定义 DSH 绿色小鲸鱼图标, 缺失时静默降级 ----------
    icon_path = get_icon_path()
    if icon_path:
        try:
            root.iconbitmap(icon_path)
        except Exception:
            pass   # 图标加载失败不影响主功能, 保持系统默认图标

    # ---------- 日志回调 ----------
    def append_log(line):
        """把日志追加到文本框 (跨线程安全)"""
        def do_append():
            log_text.configure(state="normal")
            log_text.insert("end", line + "\n")
            log_text.see("end")
            log_text.configure(state="disabled")
        root.after(0, do_append)
    app.on_log = append_log
    app._ensure_ui_beacon_server()   # 提前启动心跳服务, 使已打开页面的上报能持续被记录

    # ---------- 状态检查函数 ----------
    def check_environment_ready():
        """检查环境是否已就绪 (Node + dsh 已安装)"""
        return (app.find_node_exe() is not None) and app.dsh_installed()

    # ---------- 绿色版更新后的内置插件自动同步 (2026-08-27 引入, 2026-10-27 增强) ----------
    # 触发条件见 Launcher.bundled_sync_pending(): ①更新流程退出前写的标记
    # (mark_bundled_plugin_sync_pending) ②本体版本号变化 —— 手动解压覆盖更新的用户
    # 没有标记, 靠版本号发现。
    # 结果只写启动器日志, 不弹窗 (2026-10-27 用户要求: "放日志里写就好了"): 每个插件的
    # 处理明细与结尾汇总行都由 run_post_update_bundled_sync() 自己写进日志,
    # GUI 这层只负责同步期间置忙、结束后恢复按钮。
    def _safe_after(callback):
        """跨线程回主线程执行; 窗口已销毁时静默忽略 (关启动器时同步线程可能仍在跑)"""
        try:
            root.after(0, callback)
        except Exception:
            pass

    def sync_bundled_after_green_update():
        """后台线程: 启动时自动同步一次内置插件 (结果写日志, 不弹窗)。
        环境未就绪 (还没装 Node/dsh) 时不同步也不记录版本号, 留到下次启动自动重试。"""
        try:
            pending, _previous_version = app.bundled_sync_pending()
            if not pending:
                return
            if not check_environment_ready():
                app.log("[提示] 绿色版已更新, 但环境尚未就绪 (缺 Node/dsh), "
                        "内置插件同步将在下次启动时自动重试")
                return
            is_busy[0] = True
            _safe_after(refresh_status)
            app.run_post_update_bundled_sync()
        except Exception as error:
            app.log("[警告] 绿色版更新后的内置插件自动同步失败: %s" % error)
        finally:
            is_busy[0] = False
            _safe_after(refresh_status)

    def python_ok():
        """内置便携 Python 是否就绪 (供 start.bat 脚本版使用; 缺失不影响 dsh 服务)"""
        return app.find_python_exe() is not None

    def refresh_status():
        """刷新状态显示 + 按钮状态"""
        server_running = app.is_server_running()
        env_ready = check_environment_ready()

        # 更新状态指示灯 (绿/黄/红/灰)。2026-08-17 新增"内置 Python 缺失"红色态:
        # 此前 Node/dsh 就绪时 detail 里的 "Python: ✓" 是硬编码的, Python 实际没装
        # 也显示勾选, 且在"装环境"时 Python 失败还会被报成"安装完成", 误导用户。
        if server_running:
            status_indicator.itemconfig(dot, fill="#22c55e")   # 绿色
            status_text.set(i18n.t('status.server_running'))
            detail_text.set(i18n.t('status.port', port=app.config.get("dsh_port", 3080)))
        elif env_ready:
            if python_ok():
                status_indicator.itemconfig(dot, fill="#f59e0b")   # 黄色
                status_text.set(i18n.t('status.env_ready'))
                detail_text.set(i18n.t('status.node_dsh_python_ready'))
            else:
                status_indicator.itemconfig(dot, fill="#dc2626")   # 红色: 内置 Python 缺失
                status_text.set(i18n.t('status.env_ready_python_missing'))
                detail_text.set(i18n.t('status.python_missing_hint'))
        else:
            status_indicator.itemconfig(dot, fill="#999999")   # 灰色
            status_text.set(i18n.t('status.env_not_ready'))
            detail_text.set(i18n.t('status.install_hint'))

        # 更新按钮状态
        install_btn.config(state="normal" if not server_running and not is_busy[0] else "disabled")
        start_btn.config(state="normal" if env_ready and not server_running and not is_busy[0] else "disabled")
        stop_btn.config(state="normal" if server_running and not is_busy[0] else "disabled")
        update_btn.config(state="normal" if not server_running and not is_busy[0] else "disabled")
        green_update_btn.config(state="normal" if not server_running and not is_busy[0] else "disabled")
        purge_btn.config(state="normal" if not server_running and not is_busy[0] else "disabled")

    # ---------- 状态栏 (顶部) ----------
    status_frame = ttk.Frame(root)
    status_frame.pack(fill="x", padx=14, pady=(12, 0))

    # 状态指示灯 (Canvas 画圆)
    status_indicator = tk.Canvas(status_frame, width=18, height=18, highlightthickness=0)
    status_indicator.pack(side="left", padx=(0, 6))
    dot = status_indicator.create_oval(3, 3, 15, 15, fill="#999999", outline="")

    status_text = tk.StringVar(value=i18n.t('status.ready'))
    _i18n_stringvars.append((status_text, 'status.ready', None))
    ttk.Label(status_frame, textvariable=status_text,
              font=("Microsoft YaHei", 12, "bold")).pack(side="left")

    detail_text = tk.StringVar(value="")
    ttk.Label(status_frame, textvariable=detail_text,
              font=("Microsoft YaHei", 9), foreground="#666666").pack(side="left", padx=(12, 0))

    # ---------- 关于入口 (右上角) ----------
    # 弹窗实现已抽为模块级 _show_about_dialog (2026-09-23, 原为闭包嵌套函数)
    about_btn = ttk.Button(status_frame, text=i18n.t('buttons.about'),
                           command=lambda: _show_about_dialog(root, tk, ttk))
    _i18n_widgets.append((about_btn, 'text', 'buttons.about'))
    about_btn.pack(side="right", padx=(10, 0))

    # ---------- 语言切换按钮组 (右上角: 中文 / EN, 使用中亮起, 未使用暗色) ----------
    lang_btn_frame = ttk.Frame(status_frame)
    lang_btn_frame.pack(side="right", padx=(10, 0))

    # 激活态 (当前使用的语言): 深绿背景 + 白字
    LANG_ACTIVE_BG = "#2e7d32"
    LANG_ACTIVE_FG = "#ffffff"
    LANG_ACTIVE_BORDER = "#1b5e20"
    # 非激活态: 浅灰背景 + 深灰字
    LANG_INACTIVE_BG = "#f0f0f0"
    LANG_INACTIVE_FG = "#777777"
    LANG_INACTIVE_BORDER = "#cccccc"

    zh_lang_btn = tk.Button(
        lang_btn_frame, text="中文", width=4, bd=1,
        relief="solid", cursor="hand2",
        activebackground=LANG_ACTIVE_BG, activeforeground=LANG_ACTIVE_FG)
    en_lang_btn = tk.Button(
        lang_btn_frame, text="EN", width=3, bd=1,
        relief="solid", cursor="hand2",
        activebackground=LANG_ACTIVE_BG, activeforeground=LANG_ACTIVE_FG)

    def refresh_lang_buttons():
        """根据当前语言刷新两个按钮的样式 (激活态 vs 非激活态)"""
        current = i18n.translator.current_lang
        if current == 'zh':
            zh_lang_btn.config(bg=LANG_ACTIVE_BG, fg=LANG_ACTIVE_FG,
                               highlightbackground=LANG_ACTIVE_BORDER)
            en_lang_btn.config(bg=LANG_INACTIVE_BG, fg=LANG_INACTIVE_FG,
                               highlightbackground=LANG_INACTIVE_BORDER)
        else:
            zh_lang_btn.config(bg=LANG_INACTIVE_BG, fg=LANG_INACTIVE_FG,
                               highlightbackground=LANG_INACTIVE_BORDER)
            en_lang_btn.config(bg=LANG_ACTIVE_BG, fg=LANG_ACTIVE_FG,
                               highlightbackground=LANG_ACTIVE_BORDER)

    def set_lang_and_refresh(new_lang):
        """切换语言 + 保存 + 刷新按钮样式 + 刷新所有文本"""
        if i18n.translator.current_lang == new_lang:
            return  # 已经是这个语言, 不重复操作
        i18n.translator.switch(new_lang)
        app.config['language'] = new_lang
        app.save_config()
        refresh_lang_buttons()
        refresh_all_text()

    zh_lang_btn.config(command=lambda: set_lang_and_refresh('zh'))
    en_lang_btn.config(command=lambda: set_lang_and_refresh('en'))

    en_lang_btn.pack(side="left")
    zh_lang_btn.pack(side="left")
    refresh_lang_buttons()  # 初始态刷新

    def refresh_all_text():
        """语言切换时刷新所有界面控件文本 (主窗口, 已打开的子窗口不自动刷新, 需关闭重开)"""
        # 1. 刷新窗口标题
        root.title(i18n.t('window.title'))
        # 2. 刷新 StringVar
        for sv, key, _ in _i18n_stringvars:
            sv.set(i18n.t(key))
        # 3. 刷新静态控件 (Button/Label/LabelFrame 等)
        for widget, attr, key in _i18n_widgets:
            if attr == 'text' and key is not None:
                try:
                    widget.config(text=i18n.t(key))
                except Exception:
                    pass
            elif attr == 'labelframe_text' and key is not None:
                try:
                    widget.config(text=i18n.t(key))
                except Exception:
                    pass
        # 4. 刷新所有带 _i18n_internal 属性的 Combobox (更新 values 和显示值)
        for widget, attr, key in _i18n_widgets:
            if hasattr(widget, '_i18n_internal') and hasattr(widget, '_i18n_values_keys'):
                try:
                    widget['values'] = [i18n.t(k) for k in widget._i18n_values_keys]
                    internal = widget._i18n_internal
                    key_map = getattr(widget, '_i18n_key_map', {})
                    if internal in key_map:
                        widget.set(i18n.t(key_map[internal]))
                except Exception:
                    pass
        # 5. 刷新 auth_warning_label (动态计算, 直接调已有回调)
        try:
            _refresh_auth_warning()
        except Exception:
            pass

    i18n.translator.on_change(refresh_all_text)

    # ---------- 最小化: 任务栏 + 托盘图标都保持常驻 (2026-08-16) ----------
    # 设计说明: 旧逻辑是"最小化 → 隐藏窗口进托盘; 恢复 → 移除托盘图标",
    # 导致最小化后任务栏消失、展开后托盘消失, 用户容易误以为程序退出了。
    # 现在改为: 最小化只把窗口缩到任务栏 (任务栏图标保留), 托盘图标从启动
    # 就常驻不消失; 点任务栏或托盘图标都能恢复窗口, 双入口始终可见。
    def minimize_to_tray():
        """点击最小化按钮时: 根据 config.show_taskbar_on_minimize 决定行为。

        - True (默认): iconify → 保留任务栏图标, 托盘图标也保留 (双入口)
        - False:       withdraw → 完全隐藏窗口, 任务栏图标消失, 仅托盘图标可见
        服务进程始终运行, 不受此开关影响。桌面窗口图标独立存在, 也不受此开关影响。
        """
        tray_icon.add()   # 幂等: 已常驻则直接返回 True
        show_taskbar = bool(app.config.get("show_taskbar_on_minimize", True))
        if show_taskbar:
            root.iconify()    # 最小化到任务栏, 保留任务栏图标
        else:
            root.withdraw()   # 完全隐藏, 任务栏图标消失; 托盘图标仍保留作为唯一入口

    def restore_from_tray():
        """托盘左键(2026-09-10): 优先呼出运行中的桌面/网页窗口; 否则恢复启动器主窗口"""
        # (2026-09-25) 有模态对话框正等用户操作时, 必须先把它抬回最前再返回:
        # 此时去开桌面/网页窗口会跟对话框的 grab 抢焦点, 用户会以为界面卡死;
        # 而且最小化期间对话框已被 Windows 隐藏, 需要一并显式恢复。
        if _ACTIVE_MODAL_DIALOGS:
            root.deiconify()
            root.lift()
            _reshow_active_modal_dialogs()
            return
        try:
            if app._desktop_shell_alive():
                if app._focus_desktop_window():
                    return   # 已聚焦桌面窗口
                app.open_ui(force=True, method="desktop")   # 进程在但窗口丢失 → 重新打开
                return
            if app.ui_is_open():
                url = app._web_auth_url("http://127.0.0.1:%d"
                                        % int(app.config.get("dsh_port", 3080)))
                webbrowser.open(url)   # 同地址自动复用/聚焦已开标签
                return
        except Exception:
            pass
        # 无界面窗口在运行 → 恢复启动器主窗口
        root.deiconify()
        root.lift()
        root.focus_force()

    class _NoTray:
        """系统托盘初始化失败时的安全替身: 所有操作均为空操作, 不干扰窗口行为"""

        def add(self):
            return False

        def remove(self):
            return None

        def poll(self):
            return None

        def set_menu_builder(self, builder):
            return None

        def dispose(self):
            return None

    try:
        tray_icon = SysTrayIcon(
            tk_root=root,
            on_click_restore=restore_from_tray,
            on_minimize=minimize_to_tray,
            tooltip=i18n.t('tray.tooltip'),
        )
        # 启动即添加托盘图标并常驻 (2026-08-16): 无论是否最小化, 托盘图标都显示,
        # 避免"展开后托盘消失"让用户误以为程序退出了。add() 幂等且失败不抛异常,
        # 若启动时添加失败, 最小化时会再次尝试。
        if tray_icon.add():
            append_log(i18n.t('tray.log_initialized'))
    except Exception as error:
        # 托盘初始化失败 (如窗口环境异常) 时降级: 退回普通最小化, 不拖垮整个 GUI
        tray_icon = _NoTray()
        append_log(i18n.t('tray.log_init_failed', error=error))

    # ---------- 按钮区 ----------
    button_frame = ttk.Frame(root)
    button_frame.pack(fill="x", padx=14, pady=10)

    def set_busy(busy):
        """设置忙碌状态, 禁用/启用按钮"""
        is_busy[0] = busy
        # 忙碌时所有操作按钮都禁用, 仅刷新状态可用
        for btn in (install_btn, start_btn, stop_btn, update_btn,
                    green_update_btn, purge_btn):
            btn.config(state="disabled" if busy else "normal")
        if not busy:
            refresh_status()   # 恢复后重新刷新按钮状态

    def on_install():
        """安装环境 (Node + dsh, 含内置 Python)"""
        if is_busy[0]:
            return
        sync_gui(silent=True)   # 安装/下载前也按界面当前填入值落盘 (含镜像源), 所见即所得
        set_busy(True)
        status_text.set(i18n.t('status.installing'))
        status_indicator.itemconfig(dot, fill="#f59e0b")   # 黄色闪烁
        append_log("--- 开始安装环境 ---")
        def worker():
            try:
                python_ok = app.prepare_all()
                def finish(python_ok_value):
                    if python_ok_value:
                        append_log("--- 环境安装完成 ---")
                    else:
                        # 明确提示 Python 失败, 不再假装"全部装好" (2026-08-17)
                        append_log("--- 环境安装完成, 但内置 Python 下载失败 ---")
                        messagebox.showwarning(
                            i18n.t('install.python_fail_title'),
                            i18n.t('install.python_fail_detail'))
                root.after(0, lambda: finish(python_ok))
            except Exception as error:
                root.after(0, lambda: messagebox.showerror(i18n.t('install.fail_title'), str(error)))
            finally:
                root.after(0, lambda: set_busy(False))
        threading.Thread(target=worker, daemon=True).start()

    def on_start():
        """启动服务

        「所见即所得」: 用户可能改了网络/常规设置却没点「保存设置」就直接启动,
        这里启动前把界面当前填入的全部设置同步进 config 并落盘 (静默, 不弹框),
        保证界面上显示的值就是实际绑定的值 (端口/绑定/受信任主机/镜像/打开方式等)。
        """
        if is_busy[0]:
            return
        sync_gui(silent=True)   # 端口非法仅警告不阻断, 沿用旧端口
        set_busy(True)
        status_text.set(i18n.t('status.starting'))
        status_indicator.itemconfig(dot, fill="#f59e0b")
        def worker():
            try:
                ok = app.start_server(open_browser=bool(app.config.get("auto_open_browser", True)))
                if not ok:
                    root.after(0, lambda: append_log("启动失败, 请查看日志"))
            except Exception as error:
                root.after(0, lambda: messagebox.showerror(i18n.t('start.fail_title'), str(error)))
            finally:
                root.after(0, lambda: set_busy(False))
        threading.Thread(target=worker, daemon=True).start()

    def on_stop():
        """停止服务"""
        if is_busy[0]:
            return
        set_busy(True)
        status_text.set(i18n.t('status.stopping'))
        status_indicator.itemconfig(dot, fill="#f59e0b")
        def worker():
            try:
                app.stop_server()
            except Exception as error:
                root.after(0, lambda: messagebox.showerror(i18n.t('stop.fail_title'), str(error)))
            finally:
                root.after(0, lambda: set_busy(False))
        threading.Thread(target=worker, daemon=True).start()

    def on_purge():
        """会话管理: 弹出可视化列表, 支持勾选(全选/单选)后选择「恢复(取消归档)」或「永久删除」"""
        if is_busy[0]:
            return
        if app.is_server_running():
            messagebox.showwarning(i18n.t('purge.title_short'), i18n.t('purge.hint_server_running'))
            return
        open_purge_dialog()

    def open_purge_dialog():
        """可视化会话列表窗口: 显示标题/工作区/状态, 支持勾选(全选/单选)后
        选择「恢复(取消归档)」或「永久删除」。"""
        top = tk.Toplevel(root)
        top.title(i18n.t('purge.title'))
        top.geometry("920x540")
        top.minsize(720, 380)
        top.transient(root)
        _register_modal_dialog(root, top)   # 2026-09-25: 弹框前恢复主窗口 + 保证对话框可见

        # 数据: 所有会话列表, 勾选字典 {id: True}
        all_items = []          # list of dict
        checked = {}            # {id: True}

        # 容器框架
        main_frame = ttk.Frame(top)
        main_frame.pack(fill="both", expand=True, padx=8, pady=(8, 4))

        # 带滚动条的 Treeview
        tree_frame = ttk.Frame(main_frame)
        tree_frame.pack(fill="both", expand=True)
        tree_scrollbar = ttk.Scrollbar(tree_frame, orient="vertical")
        tree_scrollbar.pack(side="right", fill="y")

        tree = ttk.Treeview(tree_frame,
                            columns=("check", "title", "workspace", "status", "log"),
                            show="headings", selectmode="none",
                            yscrollcommand=tree_scrollbar.set)
        tree_scrollbar.config(command=tree.yview)
        tree.heading("check", text=i18n.t('purge.check_col'))
        tree.column("check", width=40, anchor="center")
        tree.heading("title", text=i18n.t('purge.title_col'))
        tree.column("title", width=260)
        tree.heading("workspace", text=i18n.t('purge.workspace_col'))
        tree.column("workspace", width=280)
        tree.heading("status", text=i18n.t('purge.status_col'))
        tree.column("status", width=70, anchor="center")
        tree.heading("log", text=i18n.t('purge.log_col'))
        tree.column("log", width=50, anchor="center")
        tree.pack(fill="both", expand=True)

        # 点击行切换勾选
        def on_row_click(event):
            item_id = tree.identify_row(event.y)
            if not item_id:
                return
            if item_id == "__all__":
                toggle_all()
                return
            if item_id == "__none__":
                return
            # 切换勾选
            checked[item_id] = not checked.get(item_id)
            update_check_display()

        tree.bind("<ButtonRelease-1>", on_row_click)

        # 更新勾选显示
        def update_check_display():
            for child in tree.get_children():
                if child == "__all__":
                    all_checked = all(checked.get(s["id"], False) for s in all_items) if all_items else False
                    tree.set(child, "check", "☑" if all_checked else "☐")
                else:
                    tree.set(child, "check", "☑" if checked.get(child) else "☐")
            # 更新选中计数
            selected_count = sum(1 for v in checked.values() if v)
            if selected_count > 0:
                delete_btn.config(text=i18n.t('purge.delete_selected_count', count=selected_count))
            else:
                delete_btn.config(text=i18n.t('purge.delete_selected'))
            # 更新已归档选中计数 (供恢复按钮显示, 只有已归档的才可恢复)
            archived_selected = sum(1 for sid, value in checked.items()
                                    if value and any(rec["id"] == sid and rec["archived"]
                                                     for rec in all_items))
            if archived_selected > 0:
                restore_btn.config(text=i18n.t('purge.restore_selected_count', count=archived_selected))
            else:
                restore_btn.config(text=i18n.t('purge.restore_selected'))
            # 更新全选/全不选按钮文字
            all_checked = all(checked.get(s["id"], False) for s in all_items) if all_items else False
            if all_items:
                toggle_all_btn.config(text=i18n.t('purge.select_none') if all_checked else i18n.t('purge.select_all'))

        def toggle_all():
            if not all_items:
                return
            all_checked = all(checked.get(s["id"], False) for s in all_items)
            for s in all_items:
                checked[s["id"]] = not all_checked
            update_check_display()

        # 加载数据
        def refresh():
            nonlocal all_items, checked
            tree.delete(*tree.get_children())
            checked = {}
            try:
                all_items = app.list_sessions()
            except Exception as error:
                messagebox.showerror(i18n.t('purge.read_error_title'), str(error), parent=top)
                count_label.config(text=i18n.t('purge.read_failed'))
                all_items = []
                return
            if not all_items:
                tree.insert("", "end", iid="__none__",
                            values=("", i18n.t('purge.no_sessions'), "", "", ""))
            else:
                # 全选/全不选行
                tree.insert("", "end", iid="__all__",
                            values=(i18n.t('purge.check_col'), i18n.t('purge.select_all_label'), i18n.t('purge.total_count', count=len(all_items)), "", ""),
                            tags=("all_row",))
                # 会话行
                for rec in all_items:
                    if rec["archived"]:
                        status_text = i18n.t('purge.status_archived')
                    elif rec.get("orphan"):
                        status_text = i18n.t('purge.status_orphan')
                    else:
                        status_text = i18n.t('purge.status_normal')
                    tree.insert("", "end", iid=rec["id"], values=(
                        "☐",
                        rec["title"] or i18n.t('purge.untitled'),
                        rec["workspace"] or i18n.t('purge.no_workspace'),
                        status_text,
                        i18n.t('purge.has_log_yes') if rec["hasLog"] else i18n.t('purge.has_log_no'),
                    ))
            # 幻影(缓存残留)会话: 单独计数提示, 让用户知道这些是历史残留、可勾选删除
            orphan_count = sum(1 for rec in all_items if rec.get("orphan"))
            if orphan_count > 0:
                count_label.config(text=i18n.t('purge.total_count_orphan', count=len(all_items), orphan=orphan_count))
            else:
                count_label.config(text=i18n.t('purge.total_count', count=len(all_items)))
            update_check_display()

        # 删除选中
        def on_delete():
            selected_ids = [sid for sid, v in checked.items() if v]
            if not selected_ids:
                messagebox.showinfo(i18n.t('purge.delete_title'), i18n.t('purge.delete_select_first'), parent=top)
                return
            preview = "\n".join(selected_ids[:8]) + ("\n…" if len(selected_ids) > 8 else "")
            if not messagebox.askyesno(
                    i18n.t('purge.delete_title'),
                    i18n.t('purge.delete_confirm', count=len(selected_ids), preview=preview),
                    parent=top):
                return
            delete_btn.config(state="disabled")
            restore_btn.config(state="disabled")
            toggle_all_btn.config(state="disabled")
            refresh_btn.config(state="disabled")
            failed = []
            try:
                for sid in selected_ids:
                    try:
                        ok = app.purge_session(sid)
                        if not ok:
                            failed.append(sid)
                    except Exception as error:
                        failed.append(sid)
                        append_log("删除会话 %s 失败: %s" % (sid, error))
                refresh()
                if failed:
                    messagebox.showwarning(i18n.t('purge.delete_done_title'), i18n.t('purge.delete_partial_done', success=len(selected_ids) - len(failed), fail=len(failed)), parent=top)
                else:
                    messagebox.showinfo(i18n.t('purge.delete_done_title'), i18n.t('purge.delete_all_done', count=len(selected_ids)), parent=top)
            except Exception as error:
                messagebox.showerror(i18n.t('purge.delete_fail'), str(error), parent=top)
            finally:
                delete_btn.config(state="normal")
                restore_btn.config(state="normal")
                toggle_all_btn.config(state="normal")
                refresh_btn.config(state="normal")

        # 恢复选中 (取消归档): 只处理勾选且已归档的会话
        def on_restore():
            archived_by_id = {rec["id"] for rec in all_items if rec["archived"]}
            selected_ids = [sid for sid, value in checked.items()
                            if value and sid in archived_by_id]
            if not selected_ids:
                messagebox.showinfo(i18n.t('purge.restore_title'), i18n.t('purge.restore_select_first'), parent=top)
                return
            preview = "\n".join(selected_ids[:8]) + ("\n…" if len(selected_ids) > 8 else "")
            if not messagebox.askyesno(
                    i18n.t('purge.restore_title'),
                    i18n.t('purge.restore_confirm', count=len(selected_ids), preview=preview),
                    parent=top):
                return
            delete_btn.config(state="disabled")
            restore_btn.config(state="disabled")
            toggle_all_btn.config(state="disabled")
            refresh_btn.config(state="disabled")
            failed = []
            try:
                for sid in selected_ids:
                    try:
                        ok = app.restore_session(sid)
                        if not ok:
                            failed.append(sid)
                    except Exception as error:
                        failed.append(sid)
                        append_log("恢复会话 %s 失败: %s" % (sid, error))
                refresh()
                if failed:
                    messagebox.showwarning(i18n.t('purge.restore_done_title'), i18n.t('purge.restore_partial_done', success=len(selected_ids) - len(failed), fail=len(failed)), parent=top)
                else:
                    messagebox.showinfo(i18n.t('purge.restore_done_title'), i18n.t('purge.restore_all_done', count=len(selected_ids)), parent=top)
            except Exception as error:
                messagebox.showerror(i18n.t('purge.restore_fail'), str(error), parent=top)
            finally:
                delete_btn.config(state="normal")
                restore_btn.config(state="normal")
                toggle_all_btn.config(state="normal")
                refresh_btn.config(state="normal")

        # 底部按钮栏
        bottom = ttk.Frame(top)
        bottom.pack(fill="x", padx=8, pady=(0, 8))
        count_label = ttk.Label(bottom, text="")
        count_label.pack(side="left")
        _iw_6335 = ttk.Label(bottom, text=i18n.t('purge.need_stop_hint'),                   foreground="#a04040")
        _iw_6335.pack(side="left", padx=(10, 0))
        _i18n_widgets.append((_iw_6335, 'text', 'purge.need_stop_hint'))
        toggle_all_btn = ttk.Button(bottom, text=i18n.t('purge.select_all'), command=toggle_all)
        _i18n_widgets.append((toggle_all_btn, 'text', 'purge.select_all'))
        toggle_all_btn.pack(side="right", padx=(6, 0))
        close_btn = ttk.Button(bottom, text=i18n.t('purge.close'), command=top.destroy)
        _i18n_widgets.append((close_btn, 'text', 'purge.close'))
        close_btn.pack(side="right", padx=(6, 0))
        refresh_btn = ttk.Button(bottom, text=i18n.t('purge.refresh'), command=refresh)
        _i18n_widgets.append((refresh_btn, 'text', 'purge.refresh'))
        refresh_btn.pack(side="right", padx=(6, 0))
        delete_btn = ttk.Button(bottom, text=i18n.t('purge.delete_selected'), command=on_delete)
        _i18n_widgets.append((delete_btn, 'text', 'purge.delete_selected'))
        delete_btn.pack(side="right", padx=(6, 0))
        restore_btn = ttk.Button(bottom, text=i18n.t('purge.restore_selected'), command=on_restore)
        _i18n_widgets.append((restore_btn, 'text', 'purge.restore_selected'))
        restore_btn.pack(side="right", padx=(6, 0))

        # 初始加载
        refresh()

    def on_open(method):
        """手动按指定方式打开 dsh 界面 (必定打开, 不受单页面去重拦截)。
        method: "desktop"=独立桌面窗口(WebView2壳) / "browser"=系统浏览器。"""
        app.open_ui(force=True, method=method)

    def on_check_update():
        """检查 dsh 是否有新版本, 有则弹窗让用户选择 更新 / 不更新"""
        if is_busy[0]:
            return
        # 环境未就绪时先提示 (查询需要便携 Node + 已安装 dsh)
        if not app.dsh_installed():
            messagebox.showinfo(i18n.t('check_update.title'), i18n.t('check_update.no_dsh'))
            return
        set_busy(True)
        status_text.set(i18n.t('status.checking_update'))
        status_indicator.itemconfig(dot, fill="#f59e0b")
        append_log("--- 开始检查 dsh 更新 ---")
        def worker():
            try:
                current_version = app.dsh_version()
                # 动态检测所有标签 (不再写死 latest/next 两个):
                # ① npm dist-tags (稳定版/预发布)  ② GitHub Releases 全部 tag
                tags = app.dsh_dist_tags()
                npm_versions = app.dsh_npm_versions()
                github_releases = app.dsh_github_releases()
                if tags is None and github_releases is None:
                    root.after(0, lambda: messagebox.showerror(
                        i18n.t('check_update.fetch_fail_title'),
                        i18n.t('check_update.fetch_fail_detail')))
                    return
                # 设计原则: 不按"新旧"过滤候选, 让用户自己选
                # - 用户可能想降级 / 切换通道 / 锁定某个已知稳定版本
                # - npm dist-tag 的 latest / next 是两条独立通道, 不该混在一起比
                candidates = []
                seen = set()
                def add_candidate(version, channel, tag_label, installable,
                                  published_at="", body="", tag_name=""):
                    if not version or version in seen:
                        return
                    seen.add(version)
                    is_current = (version == current_version)
                    candidates.append({
                        "version": version,
                        "channel": channel,          # stable / prerelease / history
                        "tag_label": tag_label,
                        "installable": installable,
                        "published_at": published_at,
                        "tag_name": tag_name,
                        "body": body,
                        "is_current": is_current,
                    })
                # 1) npm dist-tags: 官方定义的两条独立通道 (带发布时间)
                #    latest = 稳定正式版通道    next = 预发布/rc/alpha 通道
                if tags:
                    latest_info = tags.get("latest") or {}
                    next_info = tags.get("next") or {}
                    add_candidate(latest_info.get("version"), "stable",
                                  i18n.t('check_update.npm_latest'), True,
                                  latest_info.get("published_at", ""))
                    add_candidate(next_info.get("version"), "prerelease",
                                  i18n.t('check_update.npm_next'), True,
                                  next_info.get("published_at", ""))
                # 2) GitHub Releases 全部 tag: 历史版本, 是否可安装看 npm 有没有发
                #    发布时间优先用 npm 的 (更准, 是实际 publish 时间), 没发过才用 GitHub tag 时间
                if github_releases:
                    for item in github_releases:
                        version = item["version"]
                        installable = (npm_versions is not None
                                       and version in npm_versions)
                        channel = "prerelease" if item["prerelease"] else "history"
                        source_label = (i18n.t('check_update.github_prerelease')
                                        if item["prerelease"]
                                        else i18n.t('check_update.github_release'))
                        # 发布时间: npm 可安装版本 → npm time (更准); 否则 → GitHub tag 时间
                        npm_publish_at = (npm_versions.get(version, "")
                                          if npm_versions is not None else "")
                        published = npm_publish_at or item["published_at"]
                        add_candidate(version, channel, source_label,
                                      installable, published,
                                      item["body"], item["tag_name"])

                # 排序: 先按通道 (stable → prerelease → history), 通道内按版本从新到旧
                channel_order = {"stable": 0, "prerelease": 1, "history": 2}
                candidates.sort(key=lambda c: (
                    channel_order.get(c["channel"], 99),
                    tuple(-num for num in app._green_version_tuple(c["version"]))))

                if not candidates:
                    root.after(0, lambda: messagebox.showinfo(
                        i18n.t('check_update.fetch_fail_title'),
                        i18n.t('check_update.no_candidate')))
                else:
                    root.after(0, lambda: ask_update(current_version, candidates))
            finally:
                root.after(0, lambda: set_busy(False))
        threading.Thread(target=worker, daemon=True).start()

    def on_cleanup_update():
        """清空「清理更新缓存」按钮覆盖的本地缓存: 更新暂存 + npm/pnpm/pip 下载缓存
        注: 文件删除可能涉及大目录递归, 用后台线程异步执行避免 UI 冻结"""
        if is_busy[0]:
            return
        choose = messagebox.askyesno(
            i18n.t('cleanup.update_confirm_title'),
            i18n.t('cleanup.update_confirm_detail'),
            icon="warning")
        if not choose:
            append_log(i18n.t('cleanup.cancelled_update'))
            return
        set_busy(True)
        def worker():
            try:
                removed_count = app.cleanup_update_files()
                root.after(0, lambda: messagebox.showinfo(
                    i18n.t('cleanup.update_done_title'),
                    i18n.t('cleanup.update_done_detail', count=removed_count)))
                root.after(0, lambda: append_log(
                    "已清理本地缓存 (更新暂存/npm/pnpm/pip), 删除 %d 项" % removed_count))
            except Exception as error:
                root.after(0, lambda: messagebox.showerror(
                    i18n.t('cleanup.update_done_title'),
                    "清理更新缓存目录失败: %s" % error))
            finally:
                root.after(0, lambda: set_busy(False))
        threading.Thread(target=worker, daemon=True).start()

    def on_cleanup_backup():
        """清空统一备份目录 (runtime/backup) 与旧版散落的 dsh-backup-* 目录
        注: 备份目录可能很大 (旧版 dsh 完整拷贝), 用后台线程异步执行避免 UI 冻结"""
        if is_busy[0]:
            return
        choose = messagebox.askyesno(
            i18n.t('cleanup.backup_confirm_title'),
            i18n.t('cleanup.backup_confirm_detail'),
            icon="warning")
        if not choose:
            append_log(i18n.t('cleanup.cancelled_backup'))
            return
        set_busy(True)
        def worker():
            try:
                removed_count = app.cleanup_backup_files()
                root.after(0, lambda: messagebox.showinfo(
                    i18n.t('cleanup.backup_done_title'),
                    i18n.t('cleanup.backup_done_detail', count=removed_count)))
                root.after(0, lambda: append_log(
                    "已清理版本备份目录, 删除 %d 项" % removed_count))
            except Exception as error:
                root.after(0, lambda: messagebox.showerror(
                    i18n.t('cleanup.backup_done_title'),
                    "清理版本备份目录失败: %s" % error))
            finally:
                root.after(0, lambda: set_busy(False))
        threading.Thread(target=worker, daemon=True).start()

    def start_update_to(target_version):
        """按用户选择的目标版本, 后台执行 备份 + 重装"""
        set_busy(True)
        status_text.set(i18n.t('status.updating_dsh'))
        status_indicator.itemconfig(dot, fill="#f59e0b")
        append_log("--- 开始更新 dsh (目标: %s) ---" % target_version)
        def update_worker():
            try:
                new_version = app.update_dsh(target_version=target_version)
                # 未开启自动备份时, 完成提示不能声称"旧版本已备份"
                done_message_key = ('update.done_msg'
                                    if app.config.get("auto_backup_on_dsh_upgrade", True)
                                    else 'update.done_msg_no_backup')
                root.after(0, lambda: messagebox.showinfo(
                    i18n.t('update.done_title'),
                    i18n.t(done_message_key, version=new_version)))
            except Exception as error:
                root.after(0, lambda: messagebox.showerror(i18n.t('update.failed_title'), str(error)))
            finally:
                root.after(0, lambda: set_busy(False))
        threading.Thread(target=update_worker, daemon=True).start()

    def confirm_upgrade(current_version, version, tag_name, preloaded_notes=None):
        """点击某个目标版本后弹出「确认升级」: 先展示该版本的更新描述,
        用户点「确认升级」才真正执行; 点「取消」则回到版本选择/关闭 (需求 #57)。
        preloaded_notes: 动态检测时已拉到的发布说明 (GitHub body), 有则直接用,
        避免重复网络查询; 无则在后台线程拉取 (需求: 动态 tag 列表复用)"""
        detail_dialog = tk.Toplevel(root)
        detail_dialog.title(i18n.t('upgrade_confirm.title'))
        detail_dialog.transient(root)
        _register_modal_dialog(root, detail_dialog)   # 2026-09-25: 弹框前恢复主窗口 + 保证对话框可见
        detail_dialog.grab_set()   # 模态

        header_frame = ttk.Frame(detail_dialog, padding=12)
        header_frame.pack(fill="x")
        _iw_confirm_header = ttk.Label(
            header_frame, justify="left",
            text=i18n.t('upgrade_confirm.current_version',
                        current=current_version, target=version, tag=tag_name))
        _iw_confirm_header.pack(anchor="w")
        _i18n_widgets.append((_iw_confirm_header, 'text', 'upgrade_confirm.current_version'))

        # 更新描述文本区 (初始加载中, 后台线程查询后填充)
        notes_text = tk.Text(detail_dialog, height=12, width=72, wrap="word",
                             state="disabled")
        notes_text.pack(fill="both", expand=True, padx=12)
        scrollbar = ttk.Scrollbar(detail_dialog,
                                  command=notes_text.yview)
        scrollbar.pack(side="right", fill="y")
        notes_text.configure(yscrollcommand=scrollbar.set)

        def load_notes():
            notes = (preloaded_notes if preloaded_notes
                     else app.dsh_version_notes(version))
            root.after(0, lambda: fill_notes(notes))

        def fill_notes(notes):
            notes_text.configure(state="normal")
            notes_text.delete("1.0", "end")
            placeholder = (
                i18n.t('upgrade_confirm.notes_unavailable', version=version)
                if not notes else notes)
            notes_text.insert("1.0", placeholder)
            notes_text.configure(state="disabled")

        threading.Thread(target=load_notes, daemon=True).start()

        footer_frame = ttk.Frame(detail_dialog, padding=12)
        footer_frame.pack(fill="x")
        # 底部说明随「升级前自动备份」开关变化, 避免关闭备份后仍宣称会自动备份
        footer_message_key = ('upgrade_confirm.footer'
                              if app.config.get("auto_backup_on_dsh_upgrade", True)
                              else 'upgrade_confirm.footer_no_backup')
        _iw_6632 = ttk.Label(footer_frame, justify="left", foreground="#888888",
                  text=i18n.t(footer_message_key))
        _iw_6632.pack(anchor="w")
        _i18n_widgets.append((_iw_6632, 'text', footer_message_key))
        button_row = ttk.Frame(footer_frame)
        button_row.pack(side="right")
        _iw_6528 = ttk.Button(button_row, text=i18n.t('close_dialog.cancel'), command=detail_dialog.destroy)
        _iw_6528.pack(side="right")
        _i18n_widgets.append((_iw_6528, 'text', 'close_dialog.cancel'))
        _iw_6529 = ttk.Button(button_row, text=i18n.t('upgrade_confirm.confirm'), command=lambda: (             detail_dialog.destroy(), start_update_to(version)))
        _iw_6529.pack(side="right", padx=6)
        _i18n_widgets.append((_iw_6529, 'text', 'upgrade_confirm.confirm'))

        # 居中于主窗口
        detail_dialog.update_idletasks()
        pos_x = root.winfo_x() + (root.winfo_width() - detail_dialog.winfo_reqwidth()) // 2
        pos_y = root.winfo_y() + (root.winfo_height() - detail_dialog.winfo_reqheight()) // 2
        detail_dialog.geometry("+%d+%d" % (pos_x, pos_y))

    def ask_update(current_version, candidates):
        """发现新版本时弹出对话框: 按 npm 通道分组展示所有可安装版本.

        设计原则 (L6285):
        - 不过滤新旧, 用户可能想降级 / 切换通道 / 锁定已知稳定版本
        - npm dist-tag 的 latest / next 是两条独立通道, 分组展示
        - 标记当前已安装版本, 让用户清楚自己在哪

        candidates: [{"version","channel","tag_label","installable",
                      "published_at","tag_name","body","is_current"}, ...],
        已按 通道(stable→prerelease→history) + 通道内版本新到旧 排序."""
        # 按通道分组, 收集通道内版本
        channel_info = {
            "stable": (i18n.t('version_select.channel_stable_title'),
                       i18n.t('version_select.channel_stable_desc')),
            "prerelease": (i18n.t('version_select.channel_prerelease_title'),
                           i18n.t('version_select.channel_prerelease_desc')),
            "history": (i18n.t('version_select.channel_history_title'),
                       i18n.t('version_select.channel_history_desc')),
        }
        groups = {}
        for c in candidates:
            groups.setdefault(c["channel"], []).append(c)

        dialog = tk.Toplevel(root)
        dialog.title(i18n.t('version_select.title'))
        dialog.transient(root)
        _register_modal_dialog(root, dialog)   # 2026-09-25: 弹框前恢复主窗口 + 保证对话框可见
        dialog.grab_set()   # 模态: 关闭前主窗口不可操作
        dialog.geometry("720x520")

        # Header: 当前版本 + 检测概况
        header = ttk.Frame(dialog, padding=12)
        header.pack(fill="x")
        channel_count = len(groups)
        version_count = len(candidates)
        _iw_ask_header = ttk.Label(
            header, justify="left",
            text=i18n.t('version_select.header_summary',
                        current=current_version,
                        version_count=version_count,
                        channel_count=channel_count))
        _iw_ask_header.pack(anchor="w")
        _i18n_widgets.append((_iw_ask_header, 'text', 'version_select.header_summary'))

        # Treeview: 按通道分组的层级展示
        body = ttk.Frame(dialog)
        body.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        tree = ttk.Treeview(body, columns=("source", "time", "installable"),
                            show="tree headings", height=12)
        tree.heading("#0", text=i18n.t('version_select.version_column'))
        tree.heading("source", text=i18n.t('version_select.channel_column'))
        tree.heading("time", text=i18n.t('version_select.published_column'))
        tree.heading("installable", text=i18n.t('version_select.status_column'))
        tree.column("#0", width=180, anchor="w")
        tree.column("source", width=220, anchor="w")
        tree.column("time", width=140, anchor="center")
        tree.column("installable", width=120, anchor="center")

        # tag 样式: 当前版本 + 不可安装
        tree.tag_configure("current", foreground="#16a34a")   # 绿色 = 当前
        tree.tag_configure("disabled", foreground="#999999")  # 灰色 = 不可安装

        tree_scrollbar = ttk.Scrollbar(body, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=tree_scrollbar.set)
        tree.pack(side="left", fill="both", expand=True)
        tree_scrollbar.pack(side="right", fill="y")

        selected_items = {}   # iid -> candidate dict
        iid_counter = [0]

        def add_item(parent_iid, item, row_tags):
            iid = str(iid_counter[0])
            iid_counter[0] += 1
            version_text = item["version"]
            if item["is_current"]:
                version_text += "  (%s)" % i18n.t('version_select.current_mark')
            installable_text = (
                i18n.t('version_select.status_installable')
                if item["installable"]
                else i18n.t('version_select.status_not_installable'))
            tree.insert(parent_iid, "end", iid=iid, text=version_text,
                        values=(item["tag_label"], item["published_at"],
                                installable_text),
                        tags=row_tags)
            selected_items[iid] = item
            return iid

        # 按通道顺序插入分组 + 子项
        for channel_key in ("stable", "prerelease", "history"):
            if channel_key not in groups:
                continue
            title, desc = channel_info[channel_key]
            # 通道父节点 (不可选中)
            parent_iid = str(iid_counter[0])
            iid_counter[0] += 1
            tree.insert("", "end", iid=parent_iid, text=title,
                        values=(desc, "", ""), open=True)
            # 每个版本子节点
            for item in groups[channel_key]:
                row_tags = []
                if item["is_current"]:
                    row_tags.append("current")
                if not item["installable"]:
                    row_tags.append("disabled")
                add_item(parent_iid, item, tuple(row_tags))

        def get_selected():
            selection = tree.selection()
            if not selection:
                messagebox.showwarning(i18n.t('version_select.title'),
                                       i18n.t('version_select.select_first'), parent=dialog)
                return None
            iid = selection[0]
            # 如果选的是通道父节点, 提示选子项
            if iid not in selected_items:
                messagebox.showwarning(i18n.t('version_select.title'),
                                       i18n.t('version_select.pick_channel_not_version'),
                                       parent=dialog)
                return None
            return selected_items[iid]

        def on_confirm():
            item = get_selected()
            if item is None:
                return
            if item["is_current"]:
                messagebox.showinfo(i18n.t('version_select.title'),
                                    i18n.t('version_select.already_current',
                                           version=item["version"]),
                                    parent=dialog)
                return
            if not item["installable"]:
                messagebox.showwarning(
                    i18n.t('version_select.not_installable_title'),
                    i18n.t('version_select.not_installable_detail',
                           version=item["version"]),
                    parent=dialog)
                return
            dialog.destroy()
            confirm_upgrade(current_version, item["version"],
                            item["tag_label"], item.get("body"))

        def on_open_github():
            item = get_selected()
            if item is None:
                return
            tag_name = item.get("tag_name") or item["version"]
            url = ("https://github.com/deepseek-ai/deepseek-harness/"
                   "releases/tag/%s" % urllib.parse.quote(tag_name))
            try:
                webbrowser.open(url)
                append_log("已打开 GitHub 发布页: %s" % url)
            except Exception as error:
                messagebox.showerror(i18n.t('open_fail.title'), i18n.t('open_fail.detail', error=error),
                                     parent=dialog)

        footer = ttk.Frame(dialog, padding=12)
        footer.pack(fill="x")
        _iw_footer_hint = ttk.Label(
            footer, justify="left", foreground="#888888",
            text=i18n.t('version_select.footer_hint'))
        _iw_footer_hint.pack(anchor="w")
        _i18n_widgets.append((_iw_footer_hint, 'text', 'version_select.footer_hint'))
        button_row = ttk.Frame(footer)
        button_row.pack(side="right")
        _iw_6695 = ttk.Button(button_row, text=i18n.t('version_select.close'), command=lambda: (             dialog.destroy(), append_log("用户关闭版本选择")))
        _iw_6695.pack(side="right")
        _i18n_widgets.append((_iw_6695, 'text', 'version_select.close'))
        _iw_6697 = ttk.Button(button_row, text=i18n.t('version_select.open_github_page'),                    command=on_open_github)
        _iw_6697.pack(side="right", padx=6)
        _i18n_widgets.append((_iw_6697, 'text', 'version_select.open_github_page'))
        _iw_6699 = ttk.Button(button_row, text=i18n.t('version_select.install_selected'),                    command=on_confirm)
        _iw_6699.pack(side="right", padx=(6, 0))
        _i18n_widgets.append((_iw_6699, 'text', 'version_select.install_selected'))

        # 居中于主窗口
        dialog.update_idletasks()
        pos_x = root.winfo_x() + (root.winfo_width() - dialog.winfo_reqwidth()) // 2
        pos_y = root.winfo_y() + (root.winfo_height() - dialog.winfo_reqheight()) // 2
        dialog.geometry("+%d+%d" % (pos_x, pos_y))

    # -------------------------------------------------------------------------
    # 绿色版外围更新 (自更新通道, 与上面的官方核心更新完全独立):
    # 查询 GitHub Release -> 对比版本 -> 下载 zip 到 runtime/update 暂存 ->
    # 解压并生成 update_job.json -> 启动独立更新程序 DSH_Update.exe -> 启动器退出 ->
    # 由更新程序完成覆盖安装 (等本体退出/备份/覆盖/重启), 失败时弹窗给出手动下载地址。
    # 绝不触碰 runtime/ 与用户自定义的 config.json, 保证与官方核心更新互不干扰。
    # -------------------------------------------------------------------------
    def on_check_green_update():
        # 检查绿色版是否有新版本 (全量 Release + 同版本多源合并)
        if is_busy[0]:
            return
        if app.is_server_running():
            messagebox.showinfo(i18n.t('green_update.title'), i18n.t('green_update.need_stop'))
            return
        set_busy(True)
        status_text.set(i18n.t('green_update.checking'))
        status_indicator.itemconfig(dot, fill="#f59e0b")
        append_log("--- 开始检查绿色版更新 ---")
        def worker():
            try:
                all_releases = app.green_all_releases()
                if all_releases is None:
                    root.after(0, lambda: messagebox.showerror(
                        i18n.t('green_update.title'),
                        i18n.t('green_version_select.network_fail')))
                    return
                local_version = app.green_local_version()
                candidates = []
                for grouped in all_releases:
                    version = grouped.get("version")
                    if not version:
                        continue
                    is_current = (version == local_version)
                    channel = "prerelease" if grouped.get("prerelease") else "stable"
                    sources_dict = grouped.get("sources") or {}
                    any_zip = False
                    for src, info in sources_dict.items():
                        tmp = {"source": src, "assets": info.get("assets") or []}
                        if app.green_find_zip_asset(tmp) is not None:
                            any_zip = True
                            break
                    candidates.append({
                        "version": version,
                        "channel": channel,
                        "is_current": is_current,
                        "installable": any_zip,
                        "sources": sources_dict,
                        "release_info": grouped,
                    })
                channel_order = {"stable": 0, "prerelease": 1}
                candidates.sort(key=lambda c: (
                    channel_order.get(c["channel"], 99),
                    tuple(-num for num in app._green_version_tuple(c["version"]) or (0, 0, 0, 0))
                ))
                if not candidates:
                    root.after(0, lambda: messagebox.showinfo(
                        i18n.t('green_update.title'),
                        i18n.t('green_version_select.no_candidate')))
                    return
                latest_stable = None
                for c in candidates:
                    if c["channel"] == "stable":
                        latest_stable = c["version"]
                        break
                root.after(0, lambda: ask_green_update(
                    local_version, candidates, latest_stable))
            except Exception as error:
                import traceback
                traceback.print_exc()
                append_log("检查绿色版更新异常: %s" % error)
                root.after(0, lambda: messagebox.showerror(
                    i18n.t('green_update.title'),
                    "检查更新时发生异常:\n%s" % error))
            finally:
                root.after(0, lambda: set_busy(False))
        threading.Thread(target=worker, daemon=True).start()
    def ask_green_update(current_version, candidates, latest_stable=None):
        # 每行一个版本; "来源"列显示 GitHub / Gitee / 两者都有
        channel_title = {
            "stable": (i18n.t('green_version_select.channel_stable_title'),
                       i18n.t('green_version_select.channel_stable_desc')),
            "prerelease": (i18n.t('green_version_select.channel_prerelease_title'),
                           i18n.t('green_version_select.channel_prerelease_desc')),
        }
        groups = {}
        for c in candidates:
            groups.setdefault(c["channel"], []).append(c)

        dialog = tk.Toplevel(root)
        dialog.title(i18n.t('green_version_select.title'))
        dialog.transient(root)
        _register_modal_dialog(root, dialog)   # 2026-09-25: 弹框前恢复主窗口 + 保证对话框可见
        dialog.grab_set()
        dialog.geometry("780x540")

        header = ttk.Frame(dialog, padding=12)
        header.pack(fill="x")
        channel_count = len(groups)
        version_count = len(candidates)
        _iw_green_header = ttk.Label(
            header, justify="left",
            text=i18n.t('green_version_select.header_summary',
                        current=current_version, latest=latest_stable or "?",
                        version_count=version_count, channel_count=channel_count))
        _iw_green_header.pack(anchor="w")
        _i18n_widgets.append((_iw_green_header, 'text', 'green_version_select.header_summary'))

        body = ttk.Frame(dialog)
        body.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        tree = ttk.Treeview(body, columns=("source", "time", "status"),
                            show="tree headings", height=12)
        tree.heading("#0", text=i18n.t('green_version_select.version_column'))
        tree.heading("source", text=i18n.t('green_version_select.channel_column'))
        tree.heading("time", text=i18n.t('green_version_select.published_column'))
        tree.heading("status", text=i18n.t('green_version_select.status_column'))
        tree.column("#0", width=200, anchor="w")
        tree.column("source", width=180, anchor="center")
        tree.column("time", width=140, anchor="center")
        tree.column("status", width=130, anchor="center")
        tree.tag_configure("current", foreground="#16a34a")
        tree.tag_configure("latest", foreground="#2563eb", font=("", 9, "bold"))
        tree.tag_configure("disabled", foreground="#999999")
        tree.tag_configure("current_latest", foreground="#008080", font=("", 9, "bold"))

        tree_scrollbar = ttk.Scrollbar(body, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=tree_scrollbar.set)
        tree.pack(side="left", fill="both", expand=True)
        tree_scrollbar.pack(side="right", fill="y")

        selected_items = {}
        iid_counter = [0]

        def _source_tag(sources_dict):
            has_gh = "github" in sources_dict
            has_gi = any(k.startswith("gitee") for k in sources_dict.keys())
            if has_gh and has_gi:
                return i18n.t('green_version_select.source_both')
            if has_gh:
                return i18n.t('green_version_select.source_github_only')
            if has_gi:
                return i18n.t('green_version_select.source_gitee_only')
            return i18n.t('green_version_select.source_none')

        def _has_zip(sources_dict):
            for src, info in sources_dict.items():
                tmp = {"source": src, "assets": info.get("assets") or []}
                if app.green_find_zip_asset(tmp) is not None:
                    return True
            return False

        def _pick_default_source(sources_dict):
            if "github" in sources_dict:
                info = sources_dict["github"]
                if app.green_find_zip_asset({"source": "github",
                                             "assets": info.get("assets") or []}) is not None:
                    return "github"
            for k in sources_dict.keys():
                if k.startswith("gitee"):
                    info = sources_dict[k]
                    if app.green_find_zip_asset({"source": k,
                                                 "assets": info.get("assets") or []}) is not None:
                        return k
            return None

        def add_item(parent_iid, item, row_tags):
            iid = str(iid_counter[0])
            iid_counter[0] += 1
            version_text = item["version"]
            if item["is_current"]:
                version_text += "  (%s)" % i18n.t('green_version_select.current_mark')
            if latest_stable and item["channel"] == "stable" and item["version"] == latest_stable:
                version_text += "  (%s)" % i18n.t('green_version_select.latest_mark')
            sources_dict = item.get("sources") or {}
            source_label = _source_tag(sources_dict)
            installable = _has_zip(sources_dict)
            installable_text = (
                i18n.t('green_version_select.status_installable')
                if installable
                else i18n.t('green_version_select.status_not_installable'))
            primary = sources_dict.get("github")
            if primary is None:
                for k in sources_dict.keys():
                    if k.startswith("gitee"):
                        primary = sources_dict[k]
                        break
            tree.insert(parent_iid, "end", iid=iid, text=version_text,
                        values=(source_label,
                                primary.get("published_at") if primary else "",
                                installable_text),
                        tags=row_tags)
            selected_items[iid] = item
            return iid

        for channel_key in ("stable", "prerelease"):
            if channel_key not in groups:
                continue
            title, desc = channel_title[channel_key]
            parent_iid = str(iid_counter[0])
            iid_counter[0] += 1
            tree.insert("", "end", iid=parent_iid, text=title,
                        values=(desc, "", ""), open=True)
            for item in groups[channel_key]:
                row_tags = []
                if item["is_current"] and latest_stable and item["version"] == latest_stable:
                    row_tags.append("current_latest")
                elif item["is_current"]:
                    row_tags.append("current")
                elif latest_stable and item["channel"] == "stable" and item["version"] == latest_stable:
                    row_tags.append("latest")
                if not _has_zip(item.get("sources") or {}):
                    row_tags.append("disabled")
                add_item(parent_iid, item, tuple(row_tags))

        def get_selected():
            selection = tree.selection()
            if not selection:
                messagebox.showwarning(i18n.t('green_version_select.title'),
                                       i18n.t('green_version_select.select_first'),
                                       parent=dialog)
                return None
            iid = selection[0]
            if iid not in selected_items:
                messagebox.showwarning(i18n.t('green_version_select.title'),
                                       i18n.t('green_version_select.pick_channel_not_version'),
                                       parent=dialog)
                return None
            return selected_items[iid]

        def on_confirm():
            item = get_selected()
            if item is None:
                return
            if item["is_current"]:
                messagebox.showinfo(i18n.t('green_version_select.title'),
                                    i18n.t('green_version_select.already_current',
                                           version=item["version"]),
                                    parent=dialog)
                return
            sources_dict = item.get("sources") or {}
            if not _has_zip(sources_dict):
                messagebox.showwarning(
                    i18n.t('green_version_select.title'),
                    i18n.t('green_version_select.not_installable_detail',
                           version=item["version"]),
                    parent=dialog)
                return
            preferred = _pick_default_source(sources_dict)
            dialog.destroy()
            confirm_green_upgrade(item, preferred)

        default_iid = None
        for iid, item in selected_items.items():
            if (latest_stable and item["channel"] == "stable"
                    and item["version"] == latest_stable
                    and _pick_default_source(item.get("sources") or {})):
                default_iid = iid
                break
        if default_iid is not None:
            tree.selection_set(default_iid)
            tree.see(default_iid)

        footer = ttk.Frame(dialog, padding=12)
        footer.pack(fill="x")
        _iw_green_footer = ttk.Label(footer, justify="left", foreground="#888888",
                                       text=i18n.t('green_version_select.footer_hint'))
        _iw_green_footer.pack(anchor="w")
        _i18n_widgets.append((_iw_green_footer, 'text', 'green_version_select.footer_hint'))
        button_row = ttk.Frame(footer)
        button_row.pack(side="right")
        _iw_close_btn = ttk.Button(button_row, text=i18n.t('green_version_select.close'),
                                    command=dialog.destroy)
        _iw_close_btn.pack(side="right")
        _i18n_widgets.append((_iw_close_btn, 'text', 'green_version_select.close'))
        _iw_install_btn = ttk.Button(button_row, text=i18n.t('green_version_select.install_selected'),
                                      command=on_confirm)
        _iw_install_btn.pack(side="right", padx=6)
        _i18n_widgets.append((_iw_install_btn, 'text', 'green_version_select.install_selected'))

        dialog.update_idletasks()
        pos_x = root.winfo_x() + (root.winfo_width() - dialog.winfo_reqwidth()) // 2
        pos_y = root.winfo_y() + (root.winfo_height() - dialog.winfo_reqheight()) // 2
        dialog.geometry("+%d+%d" % (pos_x, pos_y))
    def confirm_green_upgrade(candidate, preferred_source=None):
        sources_dict = candidate.get("sources") or {}
        local_version = app.green_local_version()
        target_version = candidate["version"]
        if preferred_source is None or preferred_source not in sources_dict:
            preferred_source = "github" if "github" in sources_dict else next(iter(sources_dict))
        release_info = sources_dict[preferred_source]

        detail_dialog = tk.Toplevel(root)
        detail_dialog.title(i18n.t('green_update.title'))
        detail_dialog.transient(root)
        _register_modal_dialog(root, detail_dialog)   # 2026-09-25: 弹框前恢复主窗口 + 保证对话框可见
        detail_dialog.grab_set()

        header_frame = ttk.Frame(detail_dialog, padding=12)
        header_frame.pack(fill="x")
        _iw_confirm_header = ttk.Label(
            header_frame, justify="left",
            text=i18n.t('green_version_select.confirm_header',
                        current=local_version, target=target_version))
        _iw_confirm_header.pack(anchor="w")
        _i18n_widgets.append((_iw_confirm_header, 'text', 'green_version_select.confirm_header'))

        def _has_zip_for(src_key):
            info = sources_dict.get(src_key)
            if not info:
                return False
            return app.green_find_zip_asset({"source": src_key,
                                              "assets": info.get("assets") or []}) is not None
        def _src_label(src_key):
            return (i18n.t('green_version_select.source_github')
                    if src_key == "github"
                    else i18n.t('green_version_select.source_gitee'))
        def _all_installable():
            res = []
            if "github" in sources_dict and _has_zip_for("github"):
                res.append("github")
            for k in sources_dict.keys():
                if k.startswith("gitee") and _has_zip_for(k):
                    res.append(k)
            return res
        def _source_line(cur_key):
            cur_label = _src_label(cur_key)
            avail = _all_installable()
            if len(avail) >= 2:
                return i18n.t('green_version_select.source_row_choose',
                              source=cur_label,
                              available=" / ".join(_src_label(k) for k in avail))
            return i18n.t('green_version_select.source_row_only', source=cur_label)

        _iw_source_line = ttk.Label(
            header_frame, justify="left", foreground="#2563eb",
            text=_source_line(preferred_source))
        _iw_source_line.pack(anchor="w", pady=(4, 0))

        notes_text = tk.Text(detail_dialog, height=14, width=72, wrap="word", state="disabled")
        notes_text.pack(fill="both", expand=True, padx=12)
        scrollbar = ttk.Scrollbar(detail_dialog, command=notes_text.yview)
        scrollbar.pack(side="right", fill="y")
        notes_text.configure(yscrollcommand=scrollbar.set)

        notes = (release_info.get("body") or "").strip()
        if not notes:
            notes = i18n.t('green_version_select.notes_unavailable', version=target_version)
        notes_text.configure(state="normal")
        notes_text.insert("1.0", notes)
        notes_text.configure(state="disabled")

        footer_frame = ttk.Frame(detail_dialog, padding=12)
        footer_frame.pack(fill="x")
        _iw_confirm_footer = ttk.Label(footer_frame, justify="left", foreground="#888888",
                                        text=i18n.t('green_version_select.confirm_footer'))
        _iw_confirm_footer.pack(anchor="w")
        _i18n_widgets.append((_iw_confirm_footer, 'text', 'green_version_select.confirm_footer'))

        button_row = ttk.Frame(footer_frame)
        button_row.pack(side="right")

        gh_key = "github"
        has_gh = _has_zip_for(gh_key)
        def _install_github():
            detail_dialog.destroy()
            _do_start_green_download(sources_dict[gh_key], target_version, gh_key)
        _iw_gh_btn = ttk.Button(button_row, text=i18n.t('green_version_select.install_github'),
                                  command=_install_github,
                                  state=("normal" if has_gh else "disabled"))
        _iw_gh_btn.pack(side="right", padx=4)
        _i18n_widgets.append((_iw_gh_btn, 'text', 'green_version_select.install_github'))

        gi_key = None
        for k in sources_dict.keys():
            if k.startswith("gitee"):
                gi_key = k
                break
        has_gi = _has_zip_for(gi_key) if gi_key else False
        def _install_gitee():
            detail_dialog.destroy()
            _do_start_green_download(sources_dict[gi_key], target_version, gi_key)
        _iw_gi_btn = ttk.Button(button_row, text=i18n.t('green_version_select.install_gitee'),
                                  command=_install_gitee,
                                  state=("normal" if has_gi else "disabled"))
        _iw_gi_btn.pack(side="right", padx=4)
        _i18n_widgets.append((_iw_gi_btn, 'text', 'green_version_select.install_gitee'))

        _iw_cancel_btn = ttk.Button(button_row, text=i18n.t('green_version_select.cancel'),
                                    command=detail_dialog.destroy)
        _iw_cancel_btn.pack(side="right")
        _i18n_widgets.append((_iw_cancel_btn, 'text', 'green_version_select.cancel'))

        detail_dialog.update_idletasks()
        pos_x = root.winfo_x() + (root.winfo_width() - detail_dialog.winfo_reqwidth()) // 2
        pos_y = root.winfo_y() + (root.winfo_height() - detail_dialog.winfo_reqheight()) // 2
        detail_dialog.geometry("+%d+%d" % (pos_x, pos_y))
    def _do_start_green_download(release_info, target_version, preferred_source=None):
        """confirm_green_upgrade 用户点确认后: 后台下载 + 准备 + 进入 ask_apply_green_update。
        原 confirm_green_update.download_worker 升级到此, 额外加了 source_hint 展示。"""
        asset = app.green_find_zip_asset(release_info)
        if asset is None:
            messagebox.showwarning(
                i18n.t('green_update.title'),
                i18n.t('green_version_select.not_installable_detail',
                       version=target_version))
            return
        asset_name, download_url, asset_size = asset
        is_gitee_source = (release_info.get("source") or "") in ("gitee", "gitee_release")
        prefer_gitee = (app.resolve_mirror()[0] == "cn")
        source_hint = ""
        if is_gitee_source:
            source_hint = (i18n.t('source_hint.gitee_preferred')
                           if prefer_gitee
                           else i18n.t('source_hint.gitee_fallback'))
            if source_hint:
                append_log(source_hint)
        set_busy(True)
        status_text.set(i18n.t('green_update.downloading'))
        append_log("--- 开始下载绿色版更新: %s ---" % asset_name)
        def download_worker():
            try:
                extracted_dir = os.path.join(GREEN_UPDATE_DIR, "extracted")
                content_root = app.prepare_update_content_root(
                    release_info, extracted_dir)
                source = release_info.get("source") or "github"
                content_root, job_path = app.prepare_green_update(
                    content_root, target_version, download_url, source)
                root.after(0, lambda: ask_apply_green_update(
                    content_root, job_path))
            except Exception as error:
                root.after(0, lambda: messagebox.showerror(
                    i18n.t('green_update.download_fail'), str(error)))
                root.after(0, lambda: set_busy(False))
        threading.Thread(target=download_worker, daemon=True).start()


    def ask_apply_green_update(content_root, job_path):
        """下载与准备完成: 提示用户将退出启动器并覆盖安装, 确认后启动独立更新程序并退出"""
        choose = messagebox.askyesno(
            "准备完成",
            "新版已下载并准备就绪。\n\n"
            "接下来将退出启动器, 由独立更新程序自动完成覆盖安装, 然后重新启动。\n"
            "旧文件会自动备份到 runtime/update/backup/ (可手动回退)。\n\n是否继续?",
            icon="question")
        if not choose:
            append_log("用户取消应用绿色版更新")
            set_busy(False)
            return
        try:
            # 更新完成重启后, 新启动器会自动同步一次内置插件 (见 run_post_update_bundled_sync)
            app.mark_bundled_plugin_sync_pending()
            app.launch_update_agent(job_path)
            # 脚本已分离启动, 启动器随即退出; 不重置 busy(窗口即将销毁)
            append_log("绿色版更新脚本已启动, 启动器即将退出 ...")
            on_close(confirm=False)
        except Exception as error:
            messagebox.showerror(i18n.t('green_update.start_script_fail'), str(error))
            set_busy(False)

    def on_plugin_manager():
        """打开插件管理新窗口 (需环境就绪)"""
        if is_busy[0]:
            return
        if not check_environment_ready():
            messagebox.showinfo(i18n.t('plugin.title'), "请先点击「安装环境」准备环境 (需要 Node + dsh)。")
            return
        # 窗口实现已抽为模块级 _open_plugin_manager_dialog (2026-09-23, 原为闭包嵌套函数)
        _open_plugin_manager_dialog(app, root, tk, ttk, messagebox, filedialog)

    # 八个按钮: 安装环境 / 启动服务 / 停止服务 / 打开界面 / 检查更新 / 检查绿色版更新 / 插件管理 / 刷新状态
    install_btn = ttk.Button(button_frame, text=i18n.t('buttons.install'), command=on_install)
    _i18n_widgets.append((install_btn, 'text', 'buttons.install'))
    install_btn.pack(side="left", padx=(0, 8))

    start_btn = ttk.Button(button_frame, text=i18n.t('buttons.start'), command=on_start)
    _i18n_widgets.append((start_btn, 'text', 'buttons.start'))
    start_btn.pack(side="left", padx=8)

    stop_btn = ttk.Button(button_frame, text=i18n.t('buttons.stop'), command=on_stop)
    _i18n_widgets.append((stop_btn, 'text', 'buttons.stop'))
    stop_btn.pack(side="left", padx=8)

    # 分隔: 打开界面 → 桌面窗口 / 网页窗口 两项 (可分别手动打开)
    _iw_7401 = ttk.Button(button_frame, text=i18n.t('buttons.desktop'),                command=lambda: on_open("desktop"))
    _iw_7401.pack(side="left", padx=(0, 8))
    _i18n_widgets.append((_iw_7401, 'text', 'buttons.desktop'))
    browser_btn = ttk.Button(button_frame, text=i18n.t('buttons.browser'),
               command=lambda: on_open("browser"))
    browser_btn.pack(side="left", padx=8)
    _i18n_widgets.append((browser_btn, 'text', 'buttons.browser'))

    update_btn = ttk.Button(button_frame, text=i18n.t('buttons.check_update'), command=on_check_update)
    _i18n_widgets.append((update_btn, 'text', 'buttons.check_update'))
    update_btn.pack(side="left", padx=8)

    green_update_btn = ttk.Button(button_frame, text=i18n.t('buttons.check_green_update'), command=on_check_green_update)
    _i18n_widgets.append((green_update_btn, 'text', 'buttons.check_green_update'))
    green_update_btn.pack(side="left", padx=8)

    plugin_btn = ttk.Button(button_frame, text=i18n.t('buttons.plugin_manager'), command=on_plugin_manager)
    _i18n_widgets.append((plugin_btn, 'text', 'buttons.plugin_manager'))
    plugin_btn.pack(side="left", padx=8)

    _iw_7418 = ttk.Button(button_frame, text=i18n.t('buttons.refresh'), command=refresh_status)
    _iw_7418.pack(side="left", padx=8)
    _i18n_widgets.append((_iw_7418, 'text', 'buttons.refresh'))

    # ---------- 数据维护区 (需先停止服务) ----------
    maintenance_frame = ttk.LabelFrame(root, text=i18n.t('maintenance.labelframe'))
    _i18n_widgets.append((maintenance_frame, 'labelframe_text', 'maintenance.labelframe'))
    maintenance_frame.pack(fill="x", padx=14, pady=(0, 8))
    purge_btn = ttk.Button(maintenance_frame, text=i18n.t('maintenance.session_manage'), command=on_purge)
    _i18n_widgets.append((purge_btn, 'text', 'maintenance.session_manage'))
    purge_btn.pack(side="left", padx=8, pady=6)
    maintenance_session_hint = ttk.Label(maintenance_frame,
               text=i18n.t('maintenance.session_hint'),
               foreground="#a04040")
    maintenance_session_hint.pack(side="left", padx=(12, 8))
    _i18n_widgets.append((maintenance_session_hint, 'text', 'maintenance.session_hint'))
    # 清理维护: 清空更新暂存目录 / 统一备份目录 (独立文件夹集中管理)
    cleanup_row = ttk.Frame(maintenance_frame)
    cleanup_row.pack(fill="x", padx=8, pady=(0, 6))
    cleanup_update_btn = ttk.Button(cleanup_row, text=i18n.t('maintenance.cleanup_update'),
                                    command=on_cleanup_update)
    _i18n_widgets.append((cleanup_update_btn, 'text', 'maintenance.cleanup_update'))
    cleanup_update_btn.pack(side="left", padx=(0, 8))
    cleanup_backup_btn = ttk.Button(cleanup_row, text=i18n.t('maintenance.cleanup_backup'),
                                    command=on_cleanup_backup)
    _i18n_widgets.append((cleanup_backup_btn, 'text', 'maintenance.cleanup_backup'))
    cleanup_backup_btn.pack(side="left", padx=(0, 8))
    cleanup_hint_label = ttk.Label(cleanup_row,
              text=i18n.t('maintenance.cleanup_hint'),
              foreground="#606060")
    cleanup_hint_label.pack(side="left", padx=(4, 8))
    _i18n_widgets.append((cleanup_hint_label, 'text', 'maintenance.cleanup_hint'))

    # 初始刷新状态
    refresh_status()

    # ---------- 配置区: 「网络设置」左、「常规设置」右 (左右分栏, 总宽控制在窗口默认宽 ~1280 内) ----------
    config_area = ttk.Frame(root)
    config_area.pack(fill="x", padx=14, pady=(0, 8))
    config_area.columnconfigure(0, weight=1)   # 左列: 网络设置
    config_area.columnconfigure(1, weight=1)   # 右列: 常规设置

    # ===== 左: 网络设置 (局域网远程访问) =====
    network_frame = ttk.LabelFrame(config_area, text=i18n.t('network.labelframe'))
    _i18n_widgets.append((network_frame, 'labelframe_text', 'network.labelframe'))
    network_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

    _iw_7457 = ttk.Label(network_frame, text=i18n.t('network.bind_label'))
    _iw_7457.grid(row=0, column=0, padx=8, pady=6, sticky="w")
    _i18n_widgets.append((_iw_7457, 'text', 'network.bind_label'))
    _bind_internal = "lan" if app.config.get("dsh_host", "127.0.0.1") == "0.0.0.0" else "local"
    _bind_display = i18n.t('network.bind_lan') if _bind_internal == "lan" else i18n.t('network.bind_local')
    bind_var = tk.StringVar(value=_bind_display)
    bind_choices = [i18n.t('network.bind_local'), i18n.t('network.bind_lan')]
    bind_combo = ttk.Combobox(network_frame, textvariable=bind_var,
                              values=bind_choices, state="readonly", width=30)
    bind_combo.grid(row=0, column=1, padx=8, pady=6, sticky="w")
    bind_combo._i18n_internal = _bind_internal
    bind_combo._i18n_key_map = {"local": "network.bind_local", "lan": "network.bind_lan"}
    bind_combo._i18n_values_keys = ["network.bind_local", "network.bind_lan"]
    _i18n_widgets.append((bind_combo, 'combobox', None))
    def _on_bind_change(event):
        for _int_val, _key in bind_combo._i18n_key_map.items():
            if i18n.t(_key) == bind_combo.get():
                bind_combo._i18n_internal = _int_val
                break
    bind_combo.bind('<<ComboboxSelected>>', _on_bind_change)

    _iw_7475 = ttk.Label(network_frame, text=i18n.t('network.trusted_hosts_label'))
    _iw_7475.grid(row=1, column=0, padx=8, pady=6, sticky="w")
    _i18n_widgets.append((_iw_7475, 'text', 'network.trusted_hosts_label'))
    trusted_var = tk.StringVar(
        value=", ".join(str(host) for host in app.config.get("trusted_hosts", [])))
    trusted_entry = ttk.Entry(network_frame, textvariable=trusted_var, width=30)
    trusted_entry.grid(row=1, column=1, padx=8, pady=6, sticky="w")

    trusted_hosts_hint = ttk.Label(network_frame,
              text=i18n.t('network.trusted_hosts_hint'),
              foreground="#606060", justify="left", wraplength=430)
    trusted_hosts_hint.grid(
                   row=2, column=0, columnspan=2, padx=8, pady=(0, 6), sticky="w")
    _i18n_widgets.append((trusted_hosts_hint, 'text', 'network.trusted_hosts_hint'))

    # web token 认证开关 (2026-08-31, 需求 #49):
    # DSH 0.1.2-alpha.2+ 强制 BrowserAuth, 关掉 token 层后裸地址直开 (Host/Origin 围栏仍在).
    # 默认 True (安全方向), 允许用户显式关掉. 127.0.0.1 下关了几乎无风险 (外部打不到),
    # 0.0.0.0 下关了 = 局域网任何人可直接访问, 需醒目警告.
    auth_var = tk.BooleanVar(value=bool(app.config.get("dsh_require_auth", True)))
    auth_checkbox = ttk.Checkbutton(network_frame,
                                    text=i18n.t('network.auth_label'),
                                    variable=auth_var)
    auth_checkbox.grid(row=3, column=0, columnspan=2, padx=8, pady=4, sticky="w")
    _i18n_widgets.append((auth_checkbox, 'text', 'network.auth_label'))

    # 动态安全警告: 仅当 "关 auth + 绑定 0.0.0.0" 时才显示 (红色醒目)
    auth_warning_label = ttk.Label(network_frame, text="",
                                   foreground="#c03030", justify="left",
                                   wraplength=430)
    auth_warning_label.grid(row=4, column=0, columnspan=2, padx=8, pady=(0, 6), sticky="w")

    def _refresh_auth_warning(*_args):
        """auth_var / bind_var 任一变化时刷新安全警告标签的内容与可见性。"""
        require_auth = bool(auth_var.get())
        is_lan = bind_combo._i18n_internal == "lan"
        if not require_auth and is_lan:
            auth_warning_label.config(
                text=i18n.t('network.auth_warning_lan_off'),
                foreground="#c03030")
        elif not require_auth and not is_lan:
            auth_warning_label.config(
                text=i18n.t('network.auth_warning_local_off'),
                foreground="#b07030")
        else:
            auth_warning_label.config(text="")   # auth 开启时清空警告

    # 监测两个变量的变化, 实时刷新警告 (用户在 GUI 上改绑定地址或 auth 开关时立即反馈)
    auth_var.trace_add("write", _refresh_auth_warning)
    bind_var.trace_add("write", _refresh_auth_warning)
    _refresh_auth_warning()   # 初始渲染

    # ===== 右: 常规设置 =====
    settings_frame = ttk.LabelFrame(config_area, text=i18n.t('settings.labelframe'))
    _i18n_widgets.append((settings_frame, 'labelframe_text', 'settings.labelframe'))
    settings_frame.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

    _mirror_internal = app.config.get("mirror", "auto")
    if _mirror_internal not in ("auto", "cn", "official"):
        _mirror_internal = "auto"
    _mirror_key_map = {"auto": "settings.mirror_auto", "cn": "settings.mirror_cn", "official": "settings.mirror_official"}
    _mirror_display = i18n.t(_mirror_key_map.get(_mirror_internal, "settings.mirror_auto"))
    mirror_var = tk.StringVar(value=_mirror_display)
    mirror_choices = [i18n.t('settings.mirror_auto'), i18n.t('settings.mirror_cn'), i18n.t('settings.mirror_official')]
    mirror_combo = ttk.Combobox(settings_frame, textvariable=mirror_var,
                                values=mirror_choices, state="readonly", width=30)
    _iw_7536 = ttk.Label(settings_frame, text=i18n.t('settings.mirror_label'))
    _iw_7536.grid(row=0, column=0, padx=8, pady=6, sticky="w")
    _i18n_widgets.append((_iw_7536, 'text', 'settings.mirror_label'))
    # 常规设置里让「镜像源」与「端口」同一行并列, 善用横向宽度, 压缩纵向高度
    mirror_combo.grid(row=0, column=1, padx=8, pady=6, sticky="w")
    mirror_combo._i18n_internal = _mirror_internal
    mirror_combo._i18n_key_map = _mirror_key_map
    mirror_combo._i18n_values_keys = ["settings.mirror_auto", "settings.mirror_cn", "settings.mirror_official"]
    _i18n_widgets.append((mirror_combo, 'combobox', None))
    def _on_mirror_change(event):
        for _int_val, _key in mirror_combo._i18n_key_map.items():
            if i18n.t(_key) == mirror_combo.get():
                mirror_combo._i18n_internal = _int_val
                break
    mirror_combo.bind('<<ComboboxSelected>>', _on_mirror_change)

    _iw_7549 = ttk.Label(settings_frame, text=i18n.t('settings.port_label'))
    _iw_7549.grid(row=0, column=2, padx=(16, 0), pady=6, sticky="w")
    _i18n_widgets.append((_iw_7549, 'text', 'settings.port_label'))
    port_var = tk.StringVar(value=str(app.config["dsh_port"]))
    port_entry = ttk.Entry(settings_frame, textvariable=port_var, width=10)
    port_entry.grid(row=0, column=3, padx=8, pady=6, sticky="w")

    # 打开哪些界面 (2026-11-30, 需求「桌面端和网页版应该并列选择」):
    # 桌面端 / 网页版是两个独立复选框, 不再是互斥的下拉单选——可只开其一, 也可两个都勾
    # (两个都勾则启动后两个界面都打开); 都不勾则只起服务、不开界面(按钮区仍可手动打开)。
    _open_targets_now = resolve_open_targets(app.config)
    _iw_7561 = ttk.Label(settings_frame, text=i18n.t('settings.open_method_label'))
    _iw_7561.grid(row=1, column=0, padx=8, pady=6, sticky="w")
    _i18n_widgets.append((_iw_7561, 'text', 'settings.open_method_label'))
    open_targets_frame = ttk.Frame(settings_frame)
    open_targets_frame.grid(row=1, column=1, columnspan=3, padx=8, pady=6, sticky="w")
    desktop_open_var = tk.BooleanVar(value=("desktop" in _open_targets_now))
    browser_open_var = tk.BooleanVar(value=("browser" in _open_targets_now))
    desktop_open_checkbox = ttk.Checkbutton(open_targets_frame,
                     text=i18n.t('settings.open_desktop'),
                     variable=desktop_open_var)
    desktop_open_checkbox.grid(row=0, column=0, padx=(0, 18), pady=0, sticky="w")
    _i18n_widgets.append((desktop_open_checkbox, 'text', 'settings.open_desktop'))
    browser_open_checkbox = ttk.Checkbutton(open_targets_frame,
                     text=i18n.t('settings.open_browser'),
                     variable=browser_open_var)
    browser_open_checkbox.grid(row=0, column=1, padx=0, pady=0, sticky="w")
    _i18n_widgets.append((browser_open_checkbox, 'text', 'settings.open_browser'))

    auto_open_var = tk.BooleanVar(value=bool(app.config.get("auto_open_browser", True)))
    auto_open_checkbox = ttk.Checkbutton(settings_frame,
                     text=i18n.t('settings.auto_open_label'),
                     variable=auto_open_var)
    auto_open_checkbox.grid(row=2, column=0, columnspan=4,
                                              padx=8, pady=4, sticky="w")
    _i18n_widgets.append((auto_open_checkbox, 'text', 'settings.auto_open_label'))

    # 最小化到任务栏时是否保留任务栏图标 (2026-09-15, 托盘始终常驻, 桌面窗口图标独立)
    taskbar_var = tk.BooleanVar(value=bool(app.config.get("show_taskbar_on_minimize", True)))
    taskbar_checkbox = ttk.Checkbutton(settings_frame,
                     text=i18n.t('settings.taskbar_on_minimize_label'),
                     variable=taskbar_var)
    taskbar_checkbox.grid(row=3, column=0, columnspan=4,
                                              padx=8, pady=4, sticky="w")
    _i18n_widgets.append((taskbar_checkbox, 'text', 'settings.taskbar_on_minimize_label'))

    # 升级 dsh 核心前是否自动备份当前版本 (2026-10-09, 需求):
    # 默认开启, 保留回退能力; 关闭后升级更快且不占额外磁盘, 但无法回退旧版。
    upgrade_backup_var = tk.BooleanVar(
        value=bool(app.config.get("auto_backup_on_dsh_upgrade", True)))
    upgrade_backup_checkbox = ttk.Checkbutton(settings_frame,
                     text=i18n.t('settings.upgrade_backup_label'),
                     variable=upgrade_backup_var)
    upgrade_backup_checkbox.grid(row=4, column=0, columnspan=4,
                                              padx=8, pady=4, sticky="w")
    _i18n_widgets.append((upgrade_backup_checkbox, 'text', 'settings.upgrade_backup_label'))

    def sync_gui(silent=False):
        """把界面当前填入的值("所见")同步进 config 并落盘("所得")。

        统一了「保存设置 / 启动服务前 / 安装下载前」三处的同步逻辑, 保证
        "界面上看到的值就是实际在用的值"——用户改了没点保存, 启动或安装时
        也会按最新输入自动落盘后再操作。

        silent=True (启动/安装前的自动同步): 端口非法时只记警告不阻断(沿用旧端口),
        不弹对话框; 否则(手动保存)端口非法弹错误框并返回 False 中止。
        """
        try:
            raw_port = port_var.get().strip()
            new_port = int(raw_port) if raw_port else None
            if new_port is not None and not (1 <= new_port <= 65535):
                raise ValueError(i18n.t('settings.port_invalid'))
            if new_port is not None:
                app.config["dsh_port"] = new_port
        except ValueError as error:
            if not silent:
                messagebox.showerror(i18n.t('settings.settings_error'), i18n.t('settings.port_invalid_detail', error=error))
                return False
            append_log("[警告] 端口无效, 本次未改动端口: %s" % error)
        # 网络设置: 服务绑定 (仅允许 127.0.0.1 / 0.0.0.0) + 受信任主机 (逗号/空白分隔, 去空)
        app.config["dsh_host"] = "0.0.0.0" if bind_combo._i18n_internal == "lan" else "127.0.0.1"
        trusted_list = []
        for item in trusted_var.get().replace("，", ",").split(","):
            item = item.strip()
            if item:
                trusted_list.append(item)
        app.config["trusted_hosts"] = trusted_list
        # web token 认证开关 (2026-08-31, 需求 #49):
        # 关掉 auth 后启动服务前 patch_auth 会跳过 BrowserAuth, 裸地址直开.
        app.config["dsh_require_auth"] = bool(auth_var.get())
        # 常规设置: 镜像源 / 默认打开方式 / 自动打开 / 背景视频目录
        app.config["mirror"] = mirror_combo._i18n_internal
        # 打开方式: 桌面端 / 网页版两个并列开关, 互不排斥 (2026-11-30)。
        # open_method 仍回写一个等价取值, 兼容 open_web.bat 等读取旧字段的地方。
        app.config["open_desktop"] = bool(desktop_open_var.get())
        app.config["open_browser"] = bool(browser_open_var.get())
        app.config["open_method"] = open_targets_to_legacy(
            resolve_open_targets(app.config))
        app.config["auto_open_browser"] = bool(auto_open_var.get())
        app.config["show_taskbar_on_minimize"] = bool(taskbar_var.get())
        app.config["auto_backup_on_dsh_upgrade"] = bool(upgrade_backup_var.get())
        # 记住主窗口当前尺寸 (2026-11-01): 下限=最小尺寸, 不限制最大值。
        # 窗口最小化/未映射时 winfo_width 可能异常, 低于下限就跳过, 保留上次值。
        try:
            current_width = root.winfo_width()
            current_height = root.winfo_height()
            if current_width >= LAUNCHER_WINDOW_MIN_WIDTH \
                    and current_height >= LAUNCHER_WINDOW_MIN_HEIGHT:
                app.config["launcher_window_width"] = current_width
                app.config["launcher_window_height"] = current_height
        except Exception:
            pass  # 读取尺寸失败不影响设置保存
        # 桌面窗口的尺寸/最大化由 desktop-shell 进程在关闭时写盘; 这里先从
        # config.json 读回最新值, 避免用启动时的旧值覆盖桌面窗口刚记录的结果。
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as file_handle:
                latest_config = json.load(file_handle)
            for desktop_key in ("desktop_window_width", "desktop_window_height",
                                "desktop_window_maximized"):
                if desktop_key in latest_config:
                    app.config[desktop_key] = latest_config[desktop_key]
        except Exception:
            pass  # 读取失败沿用内存值, 不阻断保存
        app.save_config()
        return True

    def on_save():
        """手动「保存设置」: 同步两块并将结果落盘"""
        if sync_gui(silent=False):
            messagebox.showinfo(i18n.t('settings.settings_saved'), i18n.t('settings.settings_saved_detail'))

    # ===== 保存设置 (「网络设置」与「常规设置」共同, 放在两块下方统一提交) =====
    settings_action = ttk.Frame(root)
    settings_action.pack(fill="x", padx=14, pady=(0, 8))
    _iw_7630 = ttk.Label(settings_action, text=i18n.t('settings.save_hint'),               foreground="#606060")
    _iw_7630.pack(side="left", padx=8)
    _i18n_widgets.append((_iw_7630, 'text', 'settings.save_hint'))
    _iw_7632 = ttk.Button(settings_action, text=i18n.t('settings.save_button'), command=on_save)
    _iw_7632.pack(side="right", padx=8)
    _i18n_widgets.append((_iw_7632, 'text', 'settings.save_button'))

    # ---------- 日志文本框 ----------
    log_frame = ttk.LabelFrame(root, text=i18n.t('log.labelframe'))
    _i18n_widgets.append((log_frame, 'labelframe_text', 'log.labelframe'))
    log_frame.pack(fill="both", expand=True, padx=14, pady=(0, 12))

    # 内容多的运行日志需要用滚动条上下翻看 (消息多了自动换行成很长的滚动区,
    # 不加速滚动的话只能靠鼠标滚轮, 回看早期输出很费劲)。
    log_inner = ttk.Frame(log_frame)
    log_inner.pack(fill="both", expand=True, padx=6, pady=6)
    # Text 与滚动条互相引用, 需先建控件、再双向绑定命令 (见下方 config)
    log_scrollbar = ttk.Scrollbar(log_inner, orient="vertical")
    log_text = tk.Text(log_inner, height=14, state="disabled",
                       font=("Consolas", 9), wrap="word",
                       yscrollcommand=log_scrollbar.set)
    log_scrollbar.config(command=log_text.yview)   # 拖滚动条 → 文本上下滚动
    log_scrollbar.pack(side="right", fill="y")
    log_text.pack(side="left", fill="both", expand=True)

    # ---------- 关闭窗口时选择: 退出 / 最小化到托盘 / 取消 ----------
    # 弹窗实现已抽为模块级 _ask_close_choice_dialog (2026-09-23, 原为闭包嵌套函数)

    def on_close(confirm=True):
        """按 X 关闭窗口: 先弹三选一, 避免误关
        - 退出并停止服务: 移除托盘 + 停止服务 + 退出;
        - 最小化到托盘: dsh 服务继续运行, 保留任务栏/托盘入口可恢复;
        - 取消: 保持现状。
        :param confirm: True 为普通手动关闭 (按 X); False 用于绿色版自更新流程
                        (此前已确认过, 不再重复询问, 直接退出)。
        """
        if confirm:
            close_choice = _ask_close_choice_dialog(root, tk, ttk)
            if close_choice == "tray":
                minimize_to_tray()   # 服务继续运行, 任务栏/托盘入口保留
                return
            if close_choice is None:   # 取消
                return
            # close_choice == "exit" → 继续往下执行退出
        status_text.set(i18n.t('status.exiting'))
        tray_icon.dispose()   # 先移除托盘图标并还原窗口过程, 避免残留
        app.on_exit()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)

    # ---------- 托盘右键菜单 (2026-09-10) ----------
    # 懒构建: 每次右键时重建, 以便反映最新的服务/界面状态 (如"启动/停止服务"
    # 的可用性)。因 on_start/on_stop/on_plugin_manager/on_close 均已定义,
    # 在此注入给托盘; 同时闭包在正常 Tk 上下文通过 poll() 触发, 无 GIL 问题。
    def build_tray_menu():
        """托盘右键菜单构建器 (2026-09-15):
        返回 [(label, action, state), ...] 列表, 由 SysTrayIcon 用 Win32 原生
        TrackPopupMenu 渲染 (系统原生菜单, 点外部自动关闭, 不依赖 Tk 窗口状态)。
        label=="" 或 action=None 表示分隔线。
        """
        items = []
        server_running = app.is_server_running()
        items.append((i18n.t('tray.menu.start_service'), on_start,
                      "disabled" if server_running else "normal"))
        items.append((i18n.t('tray.menu.stop_service'), on_stop,
                      "normal" if server_running else "disabled"))
        items.append(("", None, None))  # 分隔线
        items.append((i18n.t('tray.menu.open_desktop'),
                      lambda: app.open_ui(force=True, method="desktop"), "normal"))
        items.append((i18n.t('tray.menu.open_web'),
                      lambda: app.open_ui(force=True, method="browser"), "normal"))
        items.append(("", None, None))  # 分隔线
        items.append((i18n.t('tray.menu.plugin_manager'), on_plugin_manager, "normal"))
        items.append((i18n.t('tray.menu.restore_launcher'), restore_from_tray, "normal"))
        items.append((i18n.t('tray.menu.exit'),
                      lambda: on_close(confirm=False), "normal"))
        return items

    # 关键 (2026-09-14 修复): 必须把菜单构建器注入托盘, 否则 poll() 里
    # builder=False, 右键弹不出任何菜单。此前只定义了 build_tray_menu 却
    # 忘了调用 set_menu_builder, 导致右键菜单完全失效。
    tray_icon.set_menu_builder(build_tray_menu)

    def poll_tray_loop():
        """定时轮询托盘待办标志 (2026-08-16):
        WndProc 回调里只置位 _minimize_pending/_restore_pending, 不直接碰 Tk;
        这里在正常的 Tk 事件上下文里执行最小化/恢复, 彻底避开 WndProc 重入 Tcl。

        2026-09-15 关键修复: poll() 内部任一步抛异常都不能中断 after 轮询链,
        否则托盘右键/最小化/恢复一次性全部失效 (曾因 builder 异常杀死整条链,
        表现为"右键弹不出菜单")。
        """
        try:
            tray_icon.poll()
        except Exception:
            pass   # poll 内部异常不能中断 after 轮询链
        root.after(80, poll_tray_loop)
    root.after(80, poll_tray_loop)

    def on_main_window_reshown(event=None):
        """主窗口重新显示时, 把仍打开的模态对话框一并抬回最前 (2026-09-25)。

        覆盖「点任务栏图标恢复」这条路径 (点托盘走 restore_from_tray, 已单独处理):
        Windows 在 owner 最小化时会把 transient 子窗口一起隐藏, 但 owner 恢复后
        不会自动把它们显示回来; 此时子窗口的 grab 仍在, 界面看起来就像卡死。

        <Map> 只绑定在主窗口自身的显示事件上, 子控件/对话框的 Map 事件不会触发
        本回调 (event.widget 判断是二次保险); 启动时注册表为空, 无副作用。
        """
        if event is not None and event.widget is not root:
            return
        _reshow_active_modal_dialogs()

    root.bind("<Map>", on_main_window_reshown, add="+")

    # 启动时: 检测到绿色版本体更新 (更新标记 或 版本号变化) 即后台同步一次内置插件。
    # 放在这里 (所有按钮/控件已创建) 才安全: 同步期间会置 busy 态禁用「启动服务」,
    # 避免插件文件正被镜像到 node_modules 时服务就启动, 出现"插件加载失败"。
    try:
        _bundled_sync_pending, _ = app.bundled_sync_pending()
    except Exception:
        _bundled_sync_pending = False
    if _bundled_sync_pending:
        threading.Thread(target=sync_bundled_after_green_update, daemon=True).start()

    append_log(i18n.t('log.launch_hint'))
    root.mainloop()


# ---------------------------------------------------------------------------
# 无界面模式: 静默安装 (--silent-install) / 静默启动 (--start)
# 背景 (2026-11-28): 安装包需要在安装阶段一次做完"环境 + 插件 + 认证 + 升级",
# 全程不出现 tkinter 窗口、对话框与托盘; 装完直接由安装包调用 --start 后台起服务
# 并唤起系统浏览器, 用户看到的就是网页版 dsh。
#
# 本段为纯新增代码, 不改动既有 GUI / 托盘逻辑, 只复用 Launcher 的既有方法:
#   ensure_runtime_dirs / seed_default_workspace / find_python_exe / prepare_python
#   prepare_node / find_node_exe / dsh_installed / dsh_version / dsh_latest_version
#   prepare_dsh / update_dsh / _apply_all_patches / install_bundled_plugins
#   install_preset_plugins / reconcile_bundles / run_post_update_bundled_sync
#   start_server / _ensure_ui_beacon_server / wait_ready / _web_auth_url / open_ui
#   is_server_running / config 读写 (load_config / save_config)
# ---------------------------------------------------------------------------
SILENT_INSTALL_TOTAL_STEPS = 11          # 静默安装总阶段数 (进度文件 total 字段)
WEB_TOKEN_FILE = os.path.join(RUNTIME_DIR, "web_token.txt")      # 认证 token 落盘副本
HEADLESS_PID_FILE = os.path.join(RUNTIME_DIR, "launcher_headless.pid")
_HEADLESS_MUTEX_HANDLE = None            # 静默启动单实例互斥量句柄 (须常驻, 见下行)
_HEADLESS_MUTEX_SUFFIX = "_headless"     # 与 GUI 单实例互斥量区分, 互不干扰


class SilentInstallArgumentError(ValueError):
    """静默安装命令行参数不合法 (缺少 --progress-file / --port 非法等)"""


class ProgressWriter:
    """把静默安装进度按"单行 JSON"追加写入进度文件 (JSONL)。

    设计约束:
        1. 一行一个独立 JSON 对象, 写完立即 flush + fsync, 安装器可实时 tail 读到;
        2. 只追加不覆盖: 中途异常退出时, 已写入的阶段记录仍可回溯;
        3. 写盘失败直接抛 OSError: 进度文件是安装器唯一的信息来源, 写不进去
           就等于装了个黑盒, 不能静默降级。

    每行字段: step(阶段序号) / total(总阶段数) / percent(百分比) / status(状态)
              / message(中文说明) / time(时间戳), 失败行额外带 error。
    """

    def __init__(self, path, total=SILENT_INSTALL_TOTAL_STEPS):
        self.path = os.path.abspath(path)
        self.total = int(total)
        parent = os.path.dirname(self.path)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        # 提前以追加模式打开一次: 尽早暴露"目录只读/路径非法"这类问题
        with open(self.path, "a", encoding="utf-8") as file_handle:
            file_handle.flush()

    def emit(self, step, status, message, extra=None):
        """写一行进度记录, 返回该行字典 (便于调用方复用)。"""
        step = int(step)
        if status == "running":
            percent = (step - 1) * 100.0 / self.total
        else:
            percent = step * 100.0 / self.total
        record = {
            "step": step,
            "total": self.total,
            "percent": int(max(0, min(100, round(percent)))),
            "status": status,
            "message": message,
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        if extra:
            record.update(extra)
        line = json.dumps(record, ensure_ascii=False)
        with open(self.path, "a", encoding="utf-8") as file_handle:
            file_handle.write(line + "\n")
            file_handle.flush()
            try:
                os.fsync(file_handle.fileno())
            except OSError:
                pass
        print(line, flush=True)   # 同时打到控制台, 便于手工排错
        return record

    def stage_begin(self, step, message):
        return self.emit(step, "running", message)

    def stage_ok(self, step, message, extra=None):
        return self.emit(step, "ok", message, extra)

    def stage_warn(self, step, message, extra=None):
        return self.emit(step, "warning", message, extra)

    def stage_fail(self, step, message, error):
        detail = {"error": "%s: %s" % (type(error).__name__, error) if error is not None else ""}
        return self.emit(step, "failed", message, detail)

    def done(self, message, extra=None):
        """收尾行: step=total, status=done, percent=100"""
        return self.emit(self.total, "done", message, extra)


def parse_silent_install_args(args):
    """解析 --silent-install 的附加参数, 返回 (progress_file, port, with_desktop)。

    port 缺省为 None (沿用 config.json 现有端口), with_desktop 表示本次是否
    同时安装桌面客户端版 (由安装包的「同时安装桌面客户端版」勾选项传入)。
    支持两种写法:
        --progress-file <路径>   与   --progress-file=<路径>   (--port 同理)
    参数不合法时抛 SilentInstallArgumentError, 由 main() 以退出码 2 结束。
    """
    progress_file = ""
    port_text = ""
    with_desktop = "--with-desktop" in args
    for index, token in enumerate(args):
        if token == "--progress-file":
            progress_file = args[index + 1] if index + 1 < len(args) else ""
        elif token.startswith("--progress-file="):
            progress_file = token.split("=", 1)[1]
        elif token == "--port":
            port_text = args[index + 1] if index + 1 < len(args) else ""
        elif token.startswith("--port="):
            port_text = token.split("=", 1)[1]
    progress_file = (progress_file or "").strip().strip('"')
    if not progress_file:
        raise SilentInstallArgumentError("缺少 --progress-file <json路径> 参数")
    port = None
    if (port_text or "").strip():
        raw_port = (port_text or "").strip().strip('"')
        try:
            port = int(raw_port)
        except ValueError:
            raise SilentInstallArgumentError("--port 必须是整数: %r" % raw_port)
        if not 1 <= port <= 65535:
            raise SilentInstallArgumentError("--port 超出范围 (1-65535): %d" % port)
    return progress_file, port, with_desktop


def apply_silent_config(app, port=None, with_desktop=False):
    """静默模式统一配置口径: 绑定本机 + 开启 token 认证 + 按所选版本设定默认打开方式。

    只在无界面模式下调用 (静默安装收尾), 不改变 GUI 的其他设置项; 返回本次真正
    发生变化的字段, 供进度文件/自检报告展示。

    with_desktop=True 表示安装时勾选了「同时安装桌面客户端版」: 桌面端开关打开
    (网页版开关保持打开, 二者并列不互斥, 装完想只留一种可在设置里取消勾选),
    并落盘 desktop_client 标记, 供安装向导完成页与后续启动判断。
    """
    keys = ("dsh_port", "dsh_host", "dsh_require_auth", "open_method",
            "open_desktop", "open_browser", "auto_open_browser", "desktop_client")
    before = {key: app.config.get(key) for key in keys}
    if port:
        app.config["dsh_port"] = int(port)
    app.config["dsh_host"] = "127.0.0.1"        # 仅本机可访问 (安装包面向小白, 不暴露局域网)
    app.config["dsh_require_auth"] = True        # 保留 token 认证
    app.config["desktop_client"] = bool(with_desktop)
    # 并列开关 (2026-11-30): 装了桌面版就勾上桌面端; 网页版始终可用(浏览器人人都有)。
    # 两者不再互斥——装完可在设置里同时勾选(启动后两个界面都开), 或只留其一。
    app.config["open_desktop"] = bool(with_desktop)
    app.config["open_browser"] = True
    app.config["open_method"] = open_targets_to_legacy(
        resolve_open_targets(app.config))
    app.config["auto_open_browser"] = True
    app.save_config()
    return {key: app.config.get(key) for key in keys if before.get(key) != app.config.get(key)}


def ensure_web_token(app):
    """生成/复用 Web 认证 token 并落盘 (config.json + runtime/web_token.txt)。

    说明: dsh 0.1.2+ 的 ?token= 是 dsh 启动时自己生成的一次性 launchToken,
    启动器无法预先指定; 因此这里落盘的是启动器侧 token (安装完成即可被安装包/脚本
    读取, 用于紧跟其后的 --start 打开界面), --start 拿到 dsh 实际 launchToken 后
    会调用 persist_web_token() 用真实值覆盖同一份记录。
    """
    token = (app.config.get("web_token") or "").strip()
    if not token:
        token = secrets.token_urlsafe(32)
        app.config["web_token"] = token
        app.save_config()
    try:
        os.makedirs(os.path.dirname(WEB_TOKEN_FILE), exist_ok=True)
        with open(WEB_TOKEN_FILE, "w", encoding="utf-8") as file_handle:
            file_handle.write(token + "\n")
    except OSError as error:
        app.log("写入 token 文件失败 (不影响安装): %s" % error)
    return token


def persist_web_token(app, token, url=""):
    """把 dsh 实际生效的 launchToken / 访问地址落盘, 供下次启动或外部脚本读取。"""
    token = (token or "").strip()
    if not token:
        return False
    changed = app.config.get("web_token") != token
    app.config["web_token"] = token
    if url:
        if app.config.get("web_url") != url:
            changed = True
        app.config["web_url"] = url
    if changed:
        app.save_config()
    try:
        os.makedirs(os.path.dirname(WEB_TOKEN_FILE), exist_ok=True)
        with open(WEB_TOKEN_FILE, "w", encoding="utf-8") as file_handle:
            file_handle.write(token + "\n")
    except OSError as error:
        app.log("写入 token 文件失败: %s" % error)
    return True


def token_from_url(url):
    """从带 ?token= 的访问地址中取出 token, 取不到返回空串。"""
    try:
        query = urllib.parse.urlparse(url or "").query
        values = urllib.parse.parse_qs(query)
        return (values.get("token") or [""])[0]
    except Exception:
        return ""


def run_silent_install(progress_file, port=None, with_desktop=False):
    """静默安装主流程 (全程无界面)。返回进程退出码: 0=成功 / 1=失败 / 2=参数或进度文件错误。

    阶段 (与 SILENT_INSTALL_TOTAL_STEPS 对齐):
        1  初始化运行目录与配置
        2  检测并复用内置 Python (已存在则跳过下载)
        3  准备 Node 运行时
        4  安装/升级 dsh 到最新版
        5  应用运行时补丁
        6  安装内置插件
        7  安装并启用 presets.json 预置插件
        8  reconcile_bundles 同步插件编排
        9  生成并落盘认证 token / 写入 config.json
        10 安装桌面客户端版依赖 (仅勾选「同时安装桌面客户端版」时执行, 否则跳过)
        11 安装自检

    with_desktop=True 时额外把桌面客户端 (WebView2 独立窗口) 的依赖装进便携
    Python, 让用户在向导完成页可以直接选择打开桌面版; 该阶段失败只降级为 warning,
    不影响网页版可用 (desktop-shell.py 首次启动时还会自行补装)。

    失败策略: 核心阶段 (1/3/4/11) 异常立即写 failed 行并以非 0 退出码结束, 异常
    不静默吞掉 (同时打印 traceback); 网络/插件类阶段 (5/6/7/8/10) 与 Python 阶段 (2)
    失败降级为 warning 行继续安装, 由自检行汇总, 避免一次网络抖动让整个安装失败。
    """
    import traceback
    try:
        writer = ProgressWriter(progress_file)
    except Exception as error:
        print("无法写入进度文件 %s: %s" % (progress_file, error), flush=True)
        return 2

    app = Launcher()
    app.on_log = lambda message: _safe_print(message)
    warnings = []
    state = {}

    def stage(step, title, callback, fatal=True):
        writer.stage_begin(step, "开始: %s" % title)
        try:
            note = callback()
        except Exception as error:
            if fatal:
                writer.stage_fail(step, "%s失败" % title, error)
                traceback.print_exc()
                raise
            warnings.append("%s 失败: %s" % (title, error))
            writer.stage_warn(step, "%s失败 (不阻断安装), 可稍后重试" % title,
                              {"error": "%s: %s" % (type(error).__name__, error)})
            return
        note = note if isinstance(note, dict) else {}
        if note.get("warning"):
            warnings.append("%s: %s" % (title, note["warning"]))
            writer.stage_warn(step, "%s完成 (有警告)" % title, note)
        else:
            writer.stage_ok(step, "%s完成" % title, note)

    try:
        # ---- 1. 运行目录与配置 ----
        def _init():
            app.ensure_runtime_dirs()
            app.seed_default_workspace()
            changed = apply_silent_config(app, port, with_desktop)
            return {"changed": changed, "port": app.config.get("dsh_port"),
                    "host": app.config.get("dsh_host")}
        stage(1, "初始化运行目录与配置", _init)

        # ---- 2. 内置 Python (可降级: 网页版靠 Node 运行) ----
        def _python():
            existing = app.find_python_exe()
            if existing:
                state["python"] = existing
                return {"reused": True, "path": existing}
            if not app.prepare_python():
                return {"reused": False, "ok": False,
                        "warning": "内置 Python 准备失败, 已跳过 (网页版不依赖它, 可后续重试)"}
            state["python"] = app.find_python_exe()
            return {"reused": False, "ok": bool(state["python"]), "path": state["python"]}
        stage(2, "检测并复用内置 Python", _python)

        # ---- 3. Node 运行时 (核心, 失败即终止) ----
        def _node():
            app.prepare_node()
            node_exe = app.find_node_exe()
            if not node_exe:
                raise RuntimeError("Node 运行时未就绪 (下载失败或版本低于 dsh 要求)")
            state["node"] = node_exe
            return {"node": node_exe}
        stage(3, "准备 Node 运行时", _node)

        # ---- 4. dsh 安装/升级到最新版 ----
        def _dsh():
            if not app.dsh_installed():
                if not app.prepare_dsh():
                    raise RuntimeError("dsh 安装失败 (详见日志 %s)" % LOG_FILE)
                action = "install"
            else:
                current = app.dsh_version()
                latest = app.dsh_latest_version()
                if latest and current and latest != current:
                    app.update_dsh(target_version=latest)
                    action = "upgrade"
                else:
                    action = "keep"
            if not app.dsh_installed():
                raise RuntimeError("dsh 未安装成功")
            state["dsh_version"] = app.dsh_version()
            return {"action": action, "version": state["dsh_version"]}
        stage(4, "安装/升级 dsh 到最新版", _dsh)

        # ---- 5. 运行时补丁 (幂等, 失败不阻断: 服务仍可启动) ----
        def _patches():
            lan_ok = app._apply_all_patches()
            if not lan_ok:
                return {"lan_api_patched": False,
                        "warning": "Origin 兼容补丁未生效, 带 Origin 的 /api 请求可能 403"}
            return {"lan_api_patched": True}
        stage(5, "应用运行时补丁", _patches, fatal=False)

        # ---- 6. 内置插件 ----
        def _bundled():
            installed_now, skipped, failed = app.install_bundled_plugins()
            state["bundled"] = {"installed": list(installed_now), "skipped": list(skipped),
                                "failed": list(failed)}
            note = {"installed": list(installed_now), "skipped": len(list(skipped)),
                    "failed": list(failed)}
            if failed:
                note["warning"] = "内置插件安装失败: %s" % ", ".join(list(failed))
            return note
        stage(6, "安装内置插件", _bundled, fatal=False)

        # ---- 7. presets.json 预置插件 (联网从 npm 拉取, 失败可重试) ----
        def _presets():
            result = app.install_preset_plugins()
            values = list(result) if isinstance(result, (tuple, list)) else []
            while len(values) < 4:
                values.append([])
            installed_now, skipped, failed, enabled_changed = values[0], values[1], values[2], values[3]
            state["preset"] = {"installed": list(installed_now), "skipped": list(skipped),
                               "failed": list(failed), "enabled": list(enabled_changed)}
            note = {"installed": list(installed_now), "skipped": len(list(skipped)),
                    "failed": list(failed), "enabled": len(list(enabled_changed))}
            if failed:
                note["warning"] = "预置插件安装失败: %s" % ", ".join(list(failed))
            return note
        stage(7, "安装并启用 presets.json 预置插件", _presets, fatal=False)

        # ---- 8. reconcile_bundles: 让插件真正挂进 web profile 的编排列表 ----
        def _reconcile():
            changed, bundles = app.reconcile_bundles("web")
            state["bundles"] = list(bundles)
            return {"changed": bool(changed), "bundles": list(bundles)}
        stage(8, "同步插件编排 (reconcile_bundles)", _reconcile, fatal=False)

        # ---- 9. 认证 token + config.json 落盘 ----
        def _auth():
            token = ensure_web_token(app)
            apply_silent_config(app, port, with_desktop)      # 再落一次, 保证 token 与端口同文件
            web_url = "http://127.0.0.1:%d" % int(app.config.get("dsh_port", 3080))
            return {"token_saved": bool(token), "token_file": WEB_TOKEN_FILE,
                    "auth_enabled": bool(app.config.get("dsh_require_auth")),
                    "web_url": web_url}
        stage(9, "生成并落盘认证 token / 写入 config.json", _auth)

        # ---- 10. 桌面客户端版依赖 (可选, 失败只告警) ----
        def _desktop():
            if not with_desktop:
                return {"skipped": True, "reason": "未选择同时安装桌面客户端版"}
            python_exe = app.find_python_exe()
            shell_script = os.path.join(BASE_DIR, "desktop-shell.py")
            if not python_exe or not os.path.isfile(shell_script):
                warnings.append("桌面客户端版依赖未安装: 缺少便携 Python 或 desktop-shell.py")
                return {"skipped": True, "reason": "缺少便携 Python 或 desktop-shell.py"}
            creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            completed = subprocess.run(
                [python_exe, shell_script, "--ensure-deps"],
                cwd=BASE_DIR, creationflags=creation_flags, timeout=600,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            output = (completed.stdout or b"").decode("utf-8", "replace").strip()
            if output:
                _safe_print(output[-800:])
            ready = completed.returncode == 0
            if not ready:
                warnings.append("桌面客户端版依赖安装失败 (网页版不受影响, 桌面版首次启动会自动重试)")
            return {"installed": ready, "returncode": completed.returncode}
        stage(10, "安装桌面客户端版依赖", _desktop, fatal=False)

        # ---- 11. 自检 ----
        def _verify():
            report = {
                "node": app.find_node_exe(),
                "python": app.find_python_exe(),
                "dsh_installed": app.dsh_installed(),
                "dsh_version": state.get("dsh_version"),
                "host": app.config.get("dsh_host"),
                "port": app.config.get("dsh_port"),
                "auth": bool(app.config.get("dsh_require_auth")),
                "open_method": app.config.get("open_method"),
                "desktop_client": bool(app.config.get("desktop_client")),
                "desktop_deps": state.get("desktop"),
                "bundled_failed": (state.get("bundled") or {}).get("failed", []),
                "preset_failed": (state.get("preset") or {}).get("failed", []),
                "warnings": list(warnings),
            }
            if not report["node"] or not report["dsh_installed"]:
                raise RuntimeError("安装自检未通过: node=%r dsh_installed=%r"
                                   % (report["node"], report["dsh_installed"]))
            return report
        stage(11, "安装自检", _verify)
    except Exception as error:
        print("静默安装失败: %s" % error, flush=True)
        return 1

    writer.done(
        "静默安装完成, 可执行 --start 打开网页版" if not with_desktop
        else "静默安装完成, 可执行 --start 打开网页版 / --start-desktop 打开桌面版",
        {"dsh_version": state.get("dsh_version"),
         "port": app.config.get("dsh_port"),
         "open_method": app.config.get("open_method"),
         "warnings": warnings})
    return 0


# ---------------------------------------------------------------------------
# --start 极简启动提示窗 (无边框小窗, 只有产品名与一行状态; 失败才出现重试/退出)
# ---------------------------------------------------------------------------
HEADLESS_SPLASH_TIMEOUT = 180            # 秒: 超过该时长仍未就绪则判定启动超时
HEADLESS_PLUGIN_SYNC_GRACE = 600         # 秒: 插件同步/依赖安装阶段的额外预算 (实测首启 pnpm 装十余个插件耗时 385s, 远超 180s 总预算)
# v23 (2026-12-03): 首启准备环境(下载 Node + npm 安装 dsh 本体, 实测 2 分钟起步, 慢网更久)的预算。
# 安装完成页若同时拉起桌面端与网页版, 后启动的实例拿不到单实例锁, 会进"等待已运行进程"分支;
# 旧实现直接 wait_ready() 固定等 SERVER_READY_TIMEOUT(120s), 等的人必然先超时并弹
# 「等待已运行的启动进程超时」, 点重试又再起一个进程, 越点越乱。
HEADLESS_FIRST_PREPARE_BUDGET = 2400     # 秒: 首个实例准备运行环境(npm 装 dsh/插件)的宽限时长
HEADLESS_PEER_WAIT_MAX = 7200            # 秒: 等待另一个启动进程就绪的绝对上限
HEADLESS_PROGRESS_INTERVAL = 2           # 秒: 启动进度心跳写入间隔
HEADLESS_PROGRESS_STALE = 30             # 秒: 心跳超过该时长未更新则不再展示对方的阶段文案
HEADLESS_PROGRESS_FILE = os.path.join(RUNTIME_DIR, "launcher_progress.json")
HEADLESS_SPLASH_WIDTH = 386
HEADLESS_SPLASH_HEIGHT = 178
# 2026-11-30 v13 需求①: 顶部「D版兄弟专用」角标属历史定制残留, 已从闪屏移除;
#                        常量仅保留给历史引用, 不再参与任何绘制。
HEADLESS_SPLASH_BRAND = "D版兄弟专用"
HEADLESS_SPLASH_BRAND_FG = "#A78BFA"
HEADLESS_SPLASH_BRAND_STROKE = "#EDE9FE"
# 2026-11-30 v13 需求③: 闪屏图标改为原样嵌入用户提供的「紫底蓝鲸」原始 PNG(512x512),
# 下面这组颜色是旧手绘矢量图留下的, 仅作历史保留, 代码里已不再绘制任何近似图形。
HEADLESS_SPLASH_BRAND_TOP = "#EEE1FE"
HEADLESS_SPLASH_BRAND_BOTTOM = "#CBAEF7"
HEADLESS_SPLASH_WHALE = "#4D6BFE"

# 2026-11-30 v13 需求③: 用户提供的原始「紫底蓝鲸」图标 (512x512 PNG, 原样字节, 未做任何重绘),
# 编码为 base64 内联, 由 _draw_brand_icon 直接解码上屏; 解码失败就不显示图标。
HEADLESS_SPLASH_ICON_PNG_B64 = (
    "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"
)

HEADLESS_SPLASH_TIP_INTERVAL_MS = 2000
# 2026-11-30 v13 需求④: 200 条真实功能提示(原 30 条 + 170 条 agent 使用技巧), 启动时循环轮播
HEADLESS_SPLASH_TIPS = (
    "D版兄弟专用，第一次启动要下点东西，慢是正常的，别急着砸键盘。",
    "想装插件？点左下角「更多」，进「设置」，找「插件配置」，就这三步。",
    "下载卡住先看看网线，别第一时间怀疑 AI 摆烂。",
    "聊天框里说人话就行，真不用背命令。",
    "文件直接拖进对话框，它自己会读，别再复制粘贴三千字了。",
    "让它干活先说目标再说细节，顺序反了容易白聊。",
    "回答太啰嗦？直接说「说短点」，它不记仇。",
    "工作区越乱它越懵，顺手收拾一下，比骂它有用。",
    "想让它一直照规矩办事，把规矩写进说明文件，别每天重复唠叨。",
    "删文件前它会问你，别嫌烦，那是你的救命稻草。",
    "设置里能换模型，但别一天换八次，换多了它和你都会晕。",
    "报错先看红色那行，看不懂就整段复制过来问，别自己硬猜。",
    "它不会偷看你电脑，除非你把路径递到它面前。",
    "长任务丢给它慢慢跑，泡杯水回来正好。",
    "觉得答案不对，就让它重来一遍，比你自己改更快。",
    "窗口关了服务还在跑，想彻底停就去「更多」里退出。",
    "手机也能连，出门在外照样使唤，别只顾着摸鱼。",
    "第一次启动看到滚动提示别发呆，那都是给新手准备的干货。",
    "问它「这文件写了啥」，比你自己从头读快得多。",
    "想批量改文件名，一句话的事，别手动点到手抽筋。",
    "对话太长它也会累，开新对话比一直续命更清醒。",
    "让它查资料时给个明确年份，它就不容易翻旧账。",
    "插件装多了会打架，不用的就关掉，干净利落。",
    "「更多」里还有设置和历史，别只会盯着聊天框。",
    "它答得含糊，多半是你问得含糊，改个问法就好了。",
    "磁盘满了先清缓存，再考虑删珍藏，别一上来就动宝贝。",
    "重要文件先备份，AI 再稳也扛不住手滑。",
    "启动黑窗别急着关，那是它在后台忙活。",
    "想让它记住你的习惯，说一次就够，别每轮都重复。",
    "界面上找不到的东西，先点「更多」翻一翻，八成在那儿。",
    "一句话说清目标，比十句铺垫更好使，它不擅长猜谜。",
    "让它先列计划再动手，能省掉一半返工。",
    "不确定的事让它标「不确定」，比一本正经胡说好。",
    "长文档先让它出目录式摘要，再挑着细读。",
    "截图丢给它问「这界面哪里不对」，比描述十分钟快。",
    "给它一个文件夹路径，它能自己挑文件看。",
    "多文件对比直接说「对比这几份」，别一个个问。",
    "结果不满意就说「再换个思路」，它不记仇。",
    "要表格就直说「给我表格」，它默认爱写作文。",
    "让它把结论放最前面，你就不用往下翻。",
    "复杂任务拆成几步，一步步来比一口气问完稳。",
    "任务卡住时问它「现在卡在哪」，比干等有用。",
    "让它自己检查一遍答案，错误率能降不少。",
    "文件名乱就让它批量重命名，先出方案再执行。",
    "删改前让它先备份，多一层保险不吃亏。",
    "它给的命令先看一眼再回车，别闭眼照抄。",
    "报错整段贴，别只贴「报错了」三个字。",
    "要它写代码就说明用什么语言、跑在什么系统。",
    "让它解释代码时加一句「讲人话」。",
    "把常用规则存成文件，下次直接说「按规则来」。",
    "手机端也能用，拍照提问挺顺手。",
    "同一话题聊久了就开新会话，旧会话会拖后腿。",
    "重要结论让它落到文件里，别只留在聊天记录。",
    "要写周报就丢给它聊天记录，让它归纳。",
    "让它列清单时加优先级，你就不用自己排。",
    "它的表格能直接导出，别手动复制粘贴。",
    "Excel 有脏数据就直接说「先清洗再分析」。",
    "PDF 太长就让它先抽要点，别硬读。",
    "让它转格式前先问清目标格式，省得来回改。",
    "有多个方案时让它对比优缺点，再做决定。",
    "问它「为什么这么判断」，能看出有没有瞎编。",
    "让它给出处，编造会少很多。",
    "不确定数据时让它先查再答，别硬凑。",
    "让它把步骤编号，照着做不易漏。",
    "改文案就说「再口语一点」或「再正式一点」。",
    "同一段话要三种版本，一次说清它就一次给。",
    "让它检查错别字，比自己读三遍靠谱。",
    "会议纪要交给它，重点它会自己挑。",
    "让它把长句拆短，读起来不累。",
    "要翻译整篇就说明「完整翻译别省略」。",
    "合同类文件让它标出风险条款，再自己复核。",
    "发票一堆就让插件批量识别，别一张张敲。",
    "找照片就说画面内容，比记文件名靠谱。",
    "找文档用关键词描述主题，比翻目录快。",
    "把资料丢进知识库，下次直接问它。",
    "定时任务能省掉每天的重复动作。",
    "让它记住你的偏好，说一次就行。",
    "它干的活越多，越要让它汇报做了什么。",
    "让它总结今天的活儿，日志都不用写。",
    "命令跑不动就让它给降级方案，别死磕一条路。",
    "装插件前先看说明，装完重启才生效。",
    "插件互相打架就关掉不用的，界面会清爽。",
    "模型选错会答得离谱，先确认用的哪个。",
    "识图模型没配好，图片它就只能瞎猜。",
    "截图里的小字它能读，但先放大更准。",
    "让它读图片表格，再核对一遍数字。",
    "要流程图不如让它写步骤，更快更准。",
    "PPT 大纲先让它出，满意再生成文件。",
    "要演示就给它逐张结构，别一句话打发。",
    "让它把长报告压成一页，领导爱看这个。",
    "写方案前让它先问三个问题，方向不易跑偏。",
    "给它反面例子，它就知道你不想要什么。",
    "让它模仿你的语气写，改起来省劲。",
    "标题想不出就让它一次给十个，挑着用。",
    "让它检查逻辑漏洞，当半个挑刺同事。",
    "做数据分析先让它说清口径，别急着下结论。",
    "让它把图表结论写成一句话，汇报直接用。",
    "同一份数据换个角度问，往往有新发现。",
    "让它算完再验算一遍，数字更放心。",
    "不确定单位就让它标出来，免得闹笑话。",
    "让它把结论和依据分开写，方便你核对。",
    "让它列出假设条件，你才知道何时不成立。",
    "做竞品就让它按维度列表，比大段文字清楚。",
    "让它把行话翻成人话，客户也看得懂。",
    "写邮件让它给三个语气版本，随手挑。",
    "回复客户前让它挑刺，能少挨骂。",
    "让它先写提纲再扩写，结构不会散。",
    "长文分章节问，它不容易漏东西。",
    "让它把修改痕迹列出来，你才知道改了啥。",
    "要它照模板写，就把模板贴给它。",
    "要它守格式就明确说「一个字都别改」。",
    "让它把中文标点统一，排版瞬间专业。",
    "要打印效果就提醒它注意页边距。",
    "表格列太多就让它拆成两张，看着不晕。",
    "让它给每列加单位，后期不用猜。",
    "数据有空值就让它说明怎么处理的。",
    "让它把异常值单独列出来，别混进结论。",
    "要趋势就让它算环比，嘴算容易错。",
    "让它把日期统一格式，排序才不会乱。",
    "Excel 公式不会写就问它，比搜索快。",
    "让它解释公式每一步，顺手就学会了。",
    "批量处理前先用两个文件试跑，稳。",
    "让它给出回滚办法，出了事不慌。",
    "脚本让它加日志，出问题才知道卡哪。",
    "要它改配置就先让它读出当前值。",
    "让它把改动列成清单，方便你复核。",
    "同一个 bug 问两次还没好，就换个说法。",
    "让它复现问题，比继续描述有用。",
    "要它别乱猜就说「不确定就说不确定」。",
    "让它先做最小可用版，再慢慢加功能。",
    "需求越具体，返工越少。",
    "让它把待办标出来，你就知道下一步做啥。",
    "任务完成让它跑一遍自检，别只听它说好了。",
    "它说「已完成」时，让它给出证据或路径。",
    "让它把文件放进你指定的目录，省得满盘找。",
    "路径带空格容易翻车，交给它加引号。",
    "中文路径出错就让它换英文目录试。",
    "让它顺手做备份，一分钟的事。",
    "定时清理临时文件，硬盘能喘口气。",
    "让它统计文件大小，比一个个看属性快。",
    "重复文件让它找出来，别自己比对。",
    "下载文件夹乱了就让它分类归档。",
    "桌面图标太多就让它按类型收进文件夹。",
    "整理前让它出方案给你确认，安心。",
    "撤销整理比想象中容易，让它记住怎么退。",
    "让它解释每个文件夹装了什么，找东西快。",
    "给它一个例子文件，它就知道格式要什么。",
    "要它照葫芦画瓢，就把样板一起发。",
    "图片太多就让它按内容分类，比按日期有用。",
    "让它给照片起名，比 IMG_0001 好找。",
    "录屏转文字它也干，别自己抄。",
    "语音转完记得让它标时间点。",
    "让它把长音频摘成要点，通勤路上听。",
    "让它把要点变成待办，直接开工。",
    "任务多就让它排时间线，别全堆今天。",
    "让它提醒你明天要交啥，脑子留给正事。",
    "开会前让它列问题清单，问得更准。",
    "讲不清就让它用大白话重讲一遍。",
    "让它用比喻解释，往往秒懂。",
    "让它一步步演示，比只给结论有用。",
    "学新东西让它出练习题，比看教程快。",
    "要背的东西让它编口诀，虽然有点土。",
    "让它把知识点串成图，脑子里有结构。",
    "不懂就问，它不嫌你问题傻。",
    "它答错就纠正它，下一轮会好很多。",
    "同一任务换模型试试，风格差挺大。",
    "要创意就让它先给二十个点子，再筛。",
    "头脑风暴时让它先别自我审查，先量后质。",
    "方案太保守就说「再野一点」。",
    "要落地就让它标出风险和成本。",
    "让它把大目标拆成本周能做的三件事。",
    "进度卡住让它帮你找最小突破口。",
    "复盘让它提问，比只做总结有用。",
    "让它当挑剔的用户，挑你的产品。",
    "让它当面试官问专业问题，练手不错。",
    "写简历让它按岗位改，别一份投天下。",
    "面试前让它压你十分钟，挺有效。",
    "让它把冗长句砍掉三成，读着爽快。",
    "要快就让它先给结论版，细节后面补。",
    "要全就让它分两轮答，别一次憋爆。",
    "内容太多让它分批处理，稳过一口气。",
    "大批文件处理前先问它要多久，有心理准备。",
    "跑长任务别关窗口，它以为你走了。",
    "它不替你背锅，重要决定自己拍板。",
    "启动慢先别急，第一次要装不少东西。",
    "网络抽风就重试一次，别急着怀疑软件。",
    "报错截图比文字描述省一半沟通。",
    "它给的路径直接点开验证，别凭空信。",
    "让它把结果存成文件，聊天记录会滚走。",
    "文件名带上日期，回头找起来方便。",
    "版本多的文件让它标 v1/v2，别堆「最终版」。",
    "重要文件让它别覆盖，先另存一份。",
    "让它解释报错原因，比直接重启长知识。",
    "出问题先让它自查环境，八成是依赖没装。",
    "插件报错就临时关掉它，能定位问题。",
    "改完设置记得重启，不然它还不认。",
    "常用提示存起来，天天用得上。",
    "让它把常用指令写成清单，不用每次现编。",
    "用得越具体，它越像你的专属助手。",
    "记住一句话：说清楚、给例子、要验证。",
)

HEADLESS_SPLASH_FAILED_HEIGHT = 214
# 2026-12-01 v19 需求③: 超时不再是"一句冷冰冰的超时", 改为「仍在等待」面板,
# 说明在等什么 + 已等多久 + 提供「继续等待 / 重试 / 退出」。
HEADLESS_SPLASH_OVERTIME_HEIGHT = 286
# 点「继续等待」一次顺延的时长 (秒)。10 分钟一档, 可反复点。
HEADLESS_SPLASH_OVERTIME_EXTEND = 600
HEADLESS_SPLASH_ACCENT = "#d8a657"
HEADLESS_SPLASH_BG = "#1d2129"
HEADLESS_SPLASH_BORDER = "#3b4252"
HEADLESS_SPLASH_FG = "#f2f4f8"
HEADLESS_SPLASH_SUB = "#98a2b3"
HEADLESS_SPLASH_WARN = "#f0a4a4"
HEADLESS_SPLASH_BTN = "#323949"
HEADLESS_SPLASH_BTN_ACTIVE = "#3d465a"
HEADLESS_SPLASH_FONT = "Microsoft YaHei UI"
# 启动期版本检查: 查询 npm latest 的硬超时 (秒)。超时/失败一律跳过检查正常启动。
HEADLESS_UPDATE_TIMEOUT = 5
# 开始升级后给提示窗的额外宽限时间 (秒), 避免大版本升级过程被启动超时误判。
# (2026-11-29) 600 -> 900: 备份已改为同卷重命名 (秒级), 但慢磁盘/慢网络机器上
# npm 安装 + 升级后自愈仍可能超过 10 分钟, 留足余量避免被启动超时误判为失败。
HEADLESS_UPDATE_GRACE = 900


class _HeadlessSplashState(object):
    """工作线程与提示窗之间的共享状态 (加锁保护)。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.status = "正在启动 DSH"
        self.done = False
        self.failed = None      # 失败/超时的简短中文原因
        self.overtime = None    # v19: 超过预计时长但仍在等待 (含当前在等什么), 非失败
        self.decision = None    # None / "done" / "retry" / "exit"
        self.keepalive = False  # 本次启动是否需要本进程常驻保活
        # 启动超时截止时间: 升级等耗时步骤可调用 extend_deadline 顺延
        self.deadline = time.time() + HEADLESS_SPLASH_TIMEOUT
        # 升级结果 (供日志与验证使用): None / "upgraded" / "failed" / "skipped"
        self.update_state = None

    def deadline_of(self):
        with self.lock:
            return self.deadline

    def extend_deadline(self, seconds):
        with self.lock:
            self.deadline = time.time() + seconds

    def set_update_state(self, value):
        with self.lock:
            self.update_state = value

    def update_state_of(self):
        with self.lock:
            return self.update_state

    def status_of(self):
        with self.lock:
            return self.status, self.done, self.failed, self.decision

    def set_status(self, text):
        with self.lock:
            if self.failed is None and not self.done:
                self.status = text

    def set_done(self, text="已就绪，正在打开浏览器"):
        with self.lock:
            self.status = text
            self.done = True
            if self.decision is None:
                self.decision = "done"

    def set_failed(self, text):
        with self.lock:
            if self.failed is None:
                self.failed = text

    # ---- v19 需求③: 超过预计时长 -> 友好等待提示 (不等于失败) ----
    def set_overtime(self, text):
        with self.lock:
            if self.failed is None and not self.done:
                self.overtime = text

    def clear_overtime(self):
        with self.lock:
            self.overtime = None

    def overtime_of(self):
        with self.lock:
            return self.overtime


class _HeadlessSplashWindow(object):
    """极简启动提示窗: 居中显示, 窗口控制只保留系统标题栏那一套。

    - 启动过程中显示产品名与状态文字 (状态文字带进度点动画);
    - 2026-12-01 v18: 窗体内不再自建「最小化」「退出」按钮, 避免与标题栏重复;
      最小化走标题栏原生按钮; 点标题栏关闭(×) 视为取消启动;
    - 窗口不可调整大小, 最大化按钮随不可调整尺寸一并禁用;
    - 就绪并唤起浏览器后自动关闭;
    - 超过预计时长不再一句"启动超时"判死: 改为「仍在等待」面板, 说明在等什么、
      已等多久、日志在哪, 并提供「继续等待」「重试」「退出」(v19 需求③);
    - 真正失败时扩展窗口, 显示简短中文原因与日志路径, 并提供「重试」「退出」按钮
      (失败态按钮是功能性操作, 不属于窗口控制, 予以保留)。
    """

    def __init__(self, state):
        import tkinter as tk
        self.tk = tk
        self.state = state
        self.started_at = time.time()
        self.tick = 0
        self.closed = False
        self.failure_drawn = False
        self.overtime_drawn = False
        self.overtime_bar = None
        self.overtime_label = None
        self.geometry_x = 0
        self.geometry_y = 0

        root = tk.Tk()
        self.root = root
        # 2026-12-01 v17 需求①: 改回标准窗口, 原生最小化按钮即可缩到任务栏不遮挡屏幕
        root.title("DeepSeek Harness")
        # 2026-12-01 v18: 关闭(×) 视为取消启动, 由主流程停掉已启动的服务后退出
        try:
            root.protocol("WM_DELETE_WINDOW", self._on_exit)
        except tk.TclError:
            pass
        try:
            root.attributes("-topmost", True)
        except tk.TclError:
            pass
        root.configure(bg=HEADLESS_SPLASH_BG)
        # 2026-12-01 v18: 不可调整大小, 最大化按钮随之禁用 (最大化无意义)
        root.resizable(False, False)
        self._disable_maximize()

        screen_w = root.winfo_screenwidth()
        screen_h = root.winfo_screenheight()
        self.geometry_x = max(0, int((screen_w - HEADLESS_SPLASH_WIDTH) / 2))
        self.geometry_y = max(0, int((screen_h - HEADLESS_SPLASH_HEIGHT) / 2))
        root.geometry("%dx%d+%d+%d" % (HEADLESS_SPLASH_WIDTH, HEADLESS_SPLASH_HEIGHT,
                                       self.geometry_x, self.geometry_y))

        self.body = tk.Frame(root, bg=HEADLESS_SPLASH_BG,
                             highlightthickness=1, highlightbackground=HEADLESS_SPLASH_BORDER)
        self.body.pack(fill="both", expand=True)
        # hero 区: 原版品牌图标(紫底蓝鲸原图, 原样嵌入) + DeepSeek Harness
        # 2026-11-30 v13 需求①: 去掉顶部残留的「D版兄弟专用」紫色角标
        self.header = tk.Frame(self.body, bg=HEADLESS_SPLASH_BG)
        self.header.pack(fill="x", padx=20, pady=(16, 4))
        self.logo_canvas = tk.Canvas(self.header, width=32, height=32,
                                     bg=HEADLESS_SPLASH_BG, highlightthickness=0, bd=0)
        # 2026-11-30 v13 需求③: 只用原图; 加载不了就彻底不画图标, 不再手绘近似图形
        self._logo_image = None
        if self._draw_brand_icon(self.logo_canvas):
            self.logo_canvas.pack(side="left")
        self.title_label = tk.Label(self.header, text="DeepSeek Harness",
                                    bg=HEADLESS_SPLASH_BG, fg=HEADLESS_SPLASH_FG,
                                    font=(HEADLESS_SPLASH_FONT, 12, "bold"), anchor="w")
        self.title_label.pack(side="left", padx=(6, 10))
        self.status_var = tk.StringVar(value="正在启动 DSH")
        self.status_label = tk.Label(self.body, textvariable=self.status_var,
                                     bg=HEADLESS_SPLASH_BG, fg=HEADLESS_SPLASH_SUB,
                                     font=(HEADLESS_SPLASH_FONT, 9), anchor="w", justify="left",
                                     wraplength=HEADLESS_SPLASH_WIDTH - 46)
        self.status_label.pack(fill="x", padx=22)
        self.tip_var = tk.StringVar(value="")
        self.tip_label = tk.Label(self.body, textvariable=self.tip_var,
                                   bg=HEADLESS_SPLASH_BG, fg=HEADLESS_SPLASH_SUB,
                                   font=(HEADLESS_SPLASH_FONT, 9), anchor="w", justify="left",
                                   wraplength=HEADLESS_SPLASH_WIDTH - 46)
        self.tip_label.pack(fill="x", padx=22, pady=(9, 0))
        self.tip_steps = max(1, int(round(float(HEADLESS_SPLASH_TIP_INTERVAL_MS) / 180.0)))
        self.tip_offset = int(time.time()) % len(HEADLESS_SPLASH_TIPS)
        self.tip_shown = None
        self._advance_tip()
        self.detail_label = None
        self.button_bar = tk.Frame(self.body, bg=HEADLESS_SPLASH_BG)

    def _draw_brand_icon(self, canvas):
        """把用户提供的紫底蓝鲸原图 (512x512 PNG) 原样贴到 canvas 上。

        2026-11-30 v13 需求③: 只允许原样嵌入原始图标, 仅做整数倍降采样用于 32px 显示,
        不做任何描摹/重绘。解码或加载失败时返回 False, 调用方据此彻底不显示图标,
        严禁用矢量近似图形顶替 (旧的手绘鲸鱼已删除)。
        """
        b64 = HEADLESS_SPLASH_ICON_PNG_B64
        image_data = None
        try:
            image_data = base64.b64decode(b64)
        except Exception:
            image_data = None
        img = None
        try:
            img = tk.PhotoImage(data=b64, format="png")
        except Exception:
            img = None
        if img is None and image_data:
            try:
                tmp_path = os.path.join(tempfile.gettempdir(), "dsh_splash_brand_icon.png")
                with open(tmp_path, "wb") as fh:
                    fh.write(image_data)
                img = tk.PhotoImage(file=tmp_path)
            except Exception:
                img = None
        if img is None:
            return False
        try:
            factor = int(round(float(img.width()) / 32.0))
            if factor > 1:
                img = img.subsample(factor, factor)
            self._logo_image = img
            canvas.create_image(0, 0, image=img, anchor="nw")
            return True
        except Exception:
            return False

    # ---- 界面动作 ----
    def _center_for(self, height):
        self.root.geometry("%dx%d+%d+%d" % (HEADLESS_SPLASH_WIDTH, height,
                                            self.geometry_x, self.geometry_y))

    def _show_failure(self, reason):
        self.failure_drawn = True
        try:                        # 失败时若窗口被最小化, 自动还原让用户直接看到原因
            self.root.deiconify()
        except self.tk.TclError:
            pass
        self.status_var.set(reason)
        self.status_label.configure(fg=HEADLESS_SPLASH_WARN)
        try:                        # 失败界面不显示轮播提示, 让原因与按钮更清楚
            self.tip_label.pack_forget()
        except Exception:
            pass
        self.detail_label = self.tk.Label(
            self.body, text="日志: %s" % LOG_FILE, bg=HEADLESS_SPLASH_BG,
            fg=HEADLESS_SPLASH_SUB, font=(HEADLESS_SPLASH_FONT, 8), anchor="w",
            justify="left", wraplength=HEADLESS_SPLASH_WIDTH - 46)
        self.detail_label.pack(fill="x", padx=22, pady=(6, 0))
        self.button_bar.pack(fill="x", padx=22, pady=(12, 18), side="bottom")
        self.retry_button = self.tk.Button(
            self.button_bar, text="重试", width=8, relief="flat", bd=0,
            bg=HEADLESS_SPLASH_BTN, fg=HEADLESS_SPLASH_FG,
            activebackground=HEADLESS_SPLASH_BTN_ACTIVE, activeforeground=HEADLESS_SPLASH_FG,
            highlightthickness=0, font=(HEADLESS_SPLASH_FONT, 9), cursor="hand2",
            command=self._on_retry)
        self.retry_button.pack(side="left")
        self.exit_button = self.tk.Button(
            self.button_bar, text="退出", width=8, relief="flat", bd=0,
            bg=HEADLESS_SPLASH_BTN, fg=HEADLESS_SPLASH_SUB,
            activebackground=HEADLESS_SPLASH_BTN_ACTIVE, activeforeground=HEADLESS_SPLASH_FG,
            highlightthickness=0, font=(HEADLESS_SPLASH_FONT, 9), cursor="hand2",
            command=self._on_exit)
        self.exit_button.pack(side="right")
        self._center_for(HEADLESS_SPLASH_FAILED_HEIGHT)
        try:
            self.root.lift()
        except self.tk.TclError:
            pass

    # ---- v19 需求③: 超过预计时长 -> 友好等待面板 ----
    def _clear_overtime_panel(self):
        for widget_attr in ("overtime_label", "overtime_bar", "continue_button",
                            "overtime_retry_button", "overtime_exit_button"):
            widget = getattr(self, widget_attr, None)
            if widget is not None:
                try:
                    widget.pack_forget()
                    widget.destroy()
                except Exception:
                    pass
                setattr(self, widget_attr, None)
        self.overtime_drawn = False

    def _overtime_text(self, reason):
        """把"在等什么、等了多久、日志在哪"拼成面板说明文字 (随时间刷新)。"""
        waited = int(max(0, time.time() - self.started_at))
        current, _done, _failed, _decision = self.state.status_of()
        return (
            "首次启动需要先把运行环境准备好（下载并安装 Node 与 dsh 组件），"
            "网络较慢或第一次安装时，这一步花上 10~20 分钟是正常的。\n"
            "当前仍在进行：%s\n"
            "已等待 %d 分 %d 秒。可以放心让它继续，也可以重新启动一次。\n"
            "日志：%s" % (current or "准备运行环境", waited // 60, waited % 60, LOG_FILE)
        )

    def _show_overtime(self, reason):
        """超过预计时长但服务仍在准备: 说明在等什么, 给「继续等待/重试/退出」。"""
        self.overtime_drawn = True
        try:                        # 若窗口被最小化, 自动还原, 避免用户以为卡死
            self.root.deiconify()
        except self.tk.TclError:
            pass
        self.status_label.configure(fg=HEADLESS_SPLASH_ACCENT)
        try:
            self.tip_label.pack_forget()   # 让说明文字与按钮更清楚
        except Exception:
            pass
        text = self._overtime_text(reason)
        self.overtime_label = self.tk.Label(
            self.body, text=text, bg=HEADLESS_SPLASH_BG, fg=HEADLESS_SPLASH_SUB,
            font=(HEADLESS_SPLASH_FONT, 9), anchor="w", justify="left",
            wraplength=HEADLESS_SPLASH_WIDTH - 46)
        self.overtime_label.pack(fill="x", padx=22, pady=(8, 0))
        self.overtime_bar = self.tk.Frame(self.body, bg=HEADLESS_SPLASH_BG)
        self.overtime_bar.pack(fill="x", padx=22, pady=(12, 16), side="bottom")
        self.continue_button = self.tk.Button(
            self.overtime_bar, text="继续等待", width=10, relief="flat", bd=0,
            bg=HEADLESS_SPLASH_ACCENT, fg="#20160a",
            activebackground="#e3b96f", activeforeground="#20160a",
            highlightthickness=0, font=(HEADLESS_SPLASH_FONT, 9, "bold"),
            cursor="hand2", command=self._on_continue_wait)
        self.continue_button.pack(side="left")
        self.overtime_retry_button = self.tk.Button(
            self.overtime_bar, text="重试", width=8, relief="flat", bd=0,
            bg=HEADLESS_SPLASH_BTN, fg=HEADLESS_SPLASH_FG,
            activebackground=HEADLESS_SPLASH_BTN_ACTIVE, activeforeground=HEADLESS_SPLASH_FG,
            highlightthickness=0, font=(HEADLESS_SPLASH_FONT, 9), cursor="hand2",
            command=self._on_retry)
        self.overtime_retry_button.pack(side="left", padx=(8, 0))
        self.overtime_exit_button = self.tk.Button(
            self.overtime_bar, text="退出", width=8, relief="flat", bd=0,
            bg=HEADLESS_SPLASH_BTN, fg=HEADLESS_SPLASH_SUB,
            activebackground=HEADLESS_SPLASH_BTN_ACTIVE, activeforeground=HEADLESS_SPLASH_FG,
            highlightthickness=0, font=(HEADLESS_SPLASH_FONT, 9), cursor="hand2",
            command=self._on_exit)
        self.overtime_exit_button.pack(side="right")
        self._center_for(HEADLESS_SPLASH_OVERTIME_HEIGHT)
        try:
            self.root.lift()
        except self.tk.TclError:
            pass

    def _on_continue_wait(self):
        """点「继续等待」: 顺延超时预算, 回到正常启动界面继续等。"""
        self._clear_overtime_panel()
        self.state.clear_overtime()
        self.state.extend_deadline(HEADLESS_SPLASH_OVERTIME_EXTEND)
        self.status_label.configure(fg=HEADLESS_SPLASH_SUB)
        self.tip_label.pack(fill="x", padx=22, pady=(9, 0))
        self.status_var.set("继续等待中，已再给 10 分钟")
        self._center_for(HEADLESS_SPLASH_HEIGHT)
        self.root.after(300, self._poll)

    def _close(self, decision):
        if self.closed:
            return
        self.closed = True
        with self.state.lock:
            self.state.decision = decision
        try:
            self.root.destroy()
        except self.tk.TclError:
            pass

    def _finish_success(self):
        status, _done, failed, _decision = self.state.status_of()
        if failed:
            return
        self.status_var.set(status)
        self.root.after(560, lambda: self._close("done"))

    def _disable_maximize(self):
        """2026-12-01 v18: 禁用最大化按钮。

        窗口本身已 resizable(False, False), 这里再显式去掉标题栏的 WS_MAXIMIZEBOX /
        WS_THICKFRAME, 保证最大化与拖动边框调整尺寸都不可用 (失败态只是改高度, 不需要拉伸)。
        """
        if os.name != "nt":
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            user32.GetParent.restype = ctypes.c_void_p
            user32.GetParent.argtypes = [ctypes.c_void_p]
            hwnd = ctypes.c_void_p(int(self.root.winfo_id()))
            parent = user32.GetParent(hwnd) or hwnd
            GWL_STYLE = -16
            WS_MAXIMIZEBOX = 0x00010000
            WS_THICKFRAME = 0x00040000
            get_long = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
            set_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
            get_long.restype = ctypes.c_long
            get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
            set_long.restype = ctypes.c_long
            set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
            style = get_long(parent, GWL_STYLE)
            if not style:
                return
            new_style = style & ~WS_MAXIMIZEBOX & ~WS_THICKFRAME
            if new_style != style:
                set_long(parent, GWL_STYLE, new_style)
                SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER = 0x0001, 0x0002, 0x0004
                SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x0010, 0x0020
                user32.SetWindowPos(parent, None, 0, 0, 0, 0,
                                    SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER
                                    | SWP_NOACTIVATE | SWP_FRAMECHANGED)
        except Exception:
            pass

    def _on_retry(self):
        self._close("retry")

    def _on_exit(self):
        self._close("exit")

    def _advance_tip(self):
        """每隔 HEADLESS_SPLASH_TIP_INTERVAL_MS 换一条提示, 200 条循环播放。"""
        index = (self.tip_offset + self.tick // self.tip_steps) % len(HEADLESS_SPLASH_TIPS)
        if index == self.tip_shown:
            return
        self.tip_shown = index
        try:
            self.tip_var.set(HEADLESS_SPLASH_TIPS[index])
        except Exception:
            pass

    def _poll(self):
        if self.closed:
            return
        status, done, failed, _decision = self.state.status_of()
        if failed:
            if not self.failure_drawn:
                self._clear_overtime_panel()
                self._show_failure(failed)
            return
        if done:
            self._finish_success()
            return
        overtime = self.state.overtime_of()
        if overtime is None and time.time() > self.state.deadline_of():
            # v19 需求③: 超过预计时长先不判死, 转为友好「仍在等待」面板
            self.state.set_overtime("服务就绪用时超过预计时长")
            overtime = self.state.overtime_of()
        if overtime:
            if not self.overtime_drawn:
                self._show_overtime(overtime)
            elif self.overtime_label is not None:
                try:                # 已等待时长与当前阶段随时间刷新, 让用户看到进度还在走
                    self.overtime_label.configure(text=self._overtime_text(overtime))
                except self.tk.TclError:
                    pass
            waited = int(max(0, time.time() - self.started_at))
            self.status_var.set("启动比平时慢，但仍在进行（已等待 %d 分 %d 秒）"
                                % (waited // 60, waited % 60))
            self.root.after(500, self._poll)
            return
        self.tick += 1
        base = status.rstrip(".…").strip() or "正在启动 DSH"
        self.status_var.set(base + "." * (self.tick % 4))
        self._advance_tip()
        self.root.after(180, self._poll)

    def run(self):
        self.root.after(120, self._poll)
        self.root.mainloop()
        self.closed = True
        with self.state.lock:
            return self.state.decision


def _run_headless_splash(state, worker):
    """显示提示窗并在后台线程执行 worker; 返回最终决策 (done/retry/exit/None)。"""
    try:
        window = _HeadlessSplashWindow(state)
    except Exception as error:      # tkinter 不可用 -> 退回纯无界面方式
        print("启动提示窗不可用, 退回无界面启动: %s" % error, flush=True)
        thread = threading.Thread(target=worker, name="dsh-headless-start")
        thread.daemon = True
        thread.start()
        thread.join(HEADLESS_SPLASH_TIMEOUT)
        _status, done, failed, _decision = state.status_of()
        return "done" if done else ("exit" if failed else None)
    thread = threading.Thread(target=worker, name="dsh-headless-start")
    thread.daemon = True
    thread.start()
    return window.run()


# ---------------------------------------------------------------------------
# v23 (2026-12-03) 启动进度心跳与「等待另一个启动进程」的正确姿势
# 背景: 安装完成页同时勾选桌面客户端版 + 网页版时, 会同时起两个启动进程; 后起的那个拿不到
# 单实例锁, 只能等前一个把服务拉起来。旧实现是一句 app.wait_ready(port)(固定 120s),
# 而首启要下载 Node、npm 安装 dsh 本体(实测 2 分钟起步), 等待者必然先超时, 弹出
# 「等待已运行的启动进程超时」; 用户点重试又起一个新进程, 于是越点越乱。
# ---------------------------------------------------------------------------
_HEADLESS_PROGRESS_STOP = threading.Event()


def _write_headless_progress(stage):
    """把当前启动阶段写入 runtime launcher_progress.json, 供并发的另一个启动器读取。"""
    try:
        os.makedirs(RUNTIME_DIR, exist_ok=True)
        payload = {"pid": os.getpid(), "ts": time.time(), "stage": str(stage or "")}
        temp_path = HEADLESS_PROGRESS_FILE + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as file_handle:
            json.dump(payload, file_handle, ensure_ascii=False)
        os.replace(temp_path, HEADLESS_PROGRESS_FILE)
    except Exception:
        pass                       # 心跳失败绝不影响启动


def _read_headless_progress():
    """读取进度心跳 (pid/ts/stage); 文件缺失或损坏返回 {}。"""
    try:
        with open(HEADLESS_PROGRESS_FILE, "r", encoding="utf-8") as file_handle:
            data = json.load(file_handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _start_headless_progress_beacon(state):
    """启动进度心跳线程: 每 HEADLESS_PROGRESS_INTERVAL 秒刷一次当前阶段。"""
    _HEADLESS_PROGRESS_STOP.clear()

    def beat():
        while not _HEADLESS_PROGRESS_STOP.is_set():
            try:
                status = state.status_of()[0]
            except Exception:
                status = ""
            _write_headless_progress(status)
            _HEADLESS_PROGRESS_STOP.wait(HEADLESS_PROGRESS_INTERVAL)

    thread = threading.Thread(target=beat, name="dsh-headless-progress")
    thread.daemon = True
    thread.start()
    return thread


def _stop_headless_progress_beacon():
    """停掉心跳线程 (不删文件, 靠 ts 自然过期, 避免误删别的进程写的心跳)。"""
    _HEADLESS_PROGRESS_STOP.set()


def _try_takeover_headless_mutex():
    """用互斥量做权威判断: 对方启动进程还在不在。

    进程退出时系统会自动释放它持有的互斥量, 所以本实例先关掉自己那份同名句柄再重新创建:
      - 创建到 ERROR_ALREADY_EXISTS -> 还有别的启动进程活着, 返回 False;
      - 创建成功(第一个)           -> 对方已经不在了, 本实例接管启动, 返回 True。
    必须先关自己的句柄, 否则 CreateMutexW 永远返回 ALREADY_EXISTS, 判断恒为 False。
    """
    global _HEADLESS_MUTEX_HANDLE
    old_handle = _HEADLESS_MUTEX_HANDLE
    if old_handle:
        try:
            ctypes.windll.kernel32.CloseHandle(old_handle)
        except Exception:
            pass
        _HEADLESS_MUTEX_HANDLE = None
    new_handle, is_first = _acquire_single_instance(
        SINGLE_INSTANCE_MUTEX + _HEADLESS_MUTEX_SUFFIX)
    _HEADLESS_MUTEX_HANDLE = new_handle
    return bool(is_first)


def _wait_existing_headless(app, state, port, open_browser, opening_text):
    """等另一个启动进程把服务拉起来 (v23 重写, 取代固定 wait_ready)。

    做法: 边等边看对方的进度心跳, 只要对方还在推进就一直等下去 (提示窗会自动切到
    友好的「仍在等待」面板, 不判失败); 一旦对方进程真的没了 (互斥量被系统释放) 就返回
    "dead", 让调用方直接接管启动。

    Returns:
        "ready"   服务已就绪, 界面已打开
        "dead"    对方启动进程已退出且服务没起来, 调用方接管
        "timeout" 等满 HEADLESS_PEER_WAIT_MAX 仍无结果
    """
    started_at = time.time()
    last_stage = None

    def _try_open_if_ready():
        try:
            if app.port_open(port) and app._frontend_ready(port):
                state.set_status(opening_text)
                open_browser()
                state.set_done(opening_text)
                return True
        except Exception as error:
            print("探测服务就绪状态异常 (继续等待): %s" % error, flush=True)
        return False

    while True:
        if _try_open_if_ready():
            return "ready"
        if not _try_takeover_headless_mutex():
            # 对方还在跑: 顺着它的进度更新文案, 不设死线
            progress = _read_headless_progress()
            stage = str(progress.get("stage") or "").strip()
            try:
                age = time.time() - float(progress.get("ts") or 0)
            except Exception:
                age = 999999
            if stage and age <= HEADLESS_PROGRESS_STALE and stage != last_stage:
                last_stage = stage
                print("另一个启动进程正在: %s" % stage, flush=True)
            hint = stage if (stage and age <= HEADLESS_PROGRESS_STALE) else "正在准备运行环境"
            waited = int(time.time() - started_at)
            state.set_status(
                "已有一个启动进程正在准备运行环境（%s），本窗口会等它完成，已等待 %d 秒"
                % (hint, waited))
            # 对方还活着就一直顺延提示窗预算: 超时只会切成「仍在等待」面板, 不会判失败
            state.extend_deadline(HEADLESS_PEER_WAIT_MAX)
            if waited > HEADLESS_PEER_WAIT_MAX:
                print("等待另一个启动进程超过 %d 秒, 放弃等待" % HEADLESS_PEER_WAIT_MAX, flush=True)
                return "timeout"
            time.sleep(HEADLESS_PROGRESS_INTERVAL)
            continue
        # 拿到锁 = 对方进程已经退出; 服务可能刚好起来, 再确认一次
        if _try_open_if_ready():
            return "ready"
        print("之前的启动进程已退出, 由本进程接管启动", flush=True)
        return "dead"


def _notify_headless_retry_pending():
    """重试时发现另一个启动进程仍在准备环境: 明确告知用户, 免得以为点了没反应。"""
    try:
        ctypes.windll.user32.MessageBoxW(
            None,
            "另一个启动进程仍在准备运行环境（首次启动需要下载并安装 Node 与 dsh 组件，"
            "耗时较长）。\n\n请稍等 1~2 分钟，服务就绪后会自动打开界面；也可以稍后双击"
            "安装目录里的「启动 DSH 网页版」。",
            "DeepSeek Harness", 0x40)
    except Exception:
        pass


def _relaunch_headless_start():
    """失败后点击「重试」。

    v23 (2026-12-03): 不再无脑拉起新进程 —— 那样会和仍在准备环境的启动进程互等,
    越点越乱。现在分三种情况:
      1. 服务其实已经就绪 -> 直接打开界面, 不做重启;
      2. 另一个启动进程还活着(互斥量仍被占用) -> 不重复拉起, 明确提示用户稍等;
      3. 确实没人在跑 -> 释放互斥量并重新拉起一次 (沿用原参数, 无参数则 --start)。
    """
    global _HEADLESS_MUTEX_HANDLE
    # 1) 服务已就绪: 直接开界面, 不重启
    try:
        probe = Launcher()
        probe_port = int(probe.config.get("dsh_port", 3080))
        if probe.port_open(probe_port) and probe._frontend_ready(probe_port):
            print("服务其实已经就绪, 直接打开界面 (无需重启)", flush=True)
            url = probe._web_auth_url("http://127.0.0.1:%d" % probe_port)
            persist_web_token(probe, token_from_url(url), url)
            probe.open_ui(force=True)
            return True
    except Exception as error:
        print("重试前检查服务状态异常 (忽略): %s" % error, flush=True)
    # 2) 另一个启动进程还活着: 别再造一个
    if not _try_takeover_headless_mutex():
        print("另一个启动进程仍在准备运行环境, 本次重试不重复拉起 (请稍等)", flush=True)
        _notify_headless_retry_pending()
        return False
    if _HEADLESS_MUTEX_HANDLE:
        try:
            ctypes.windll.kernel32.CloseHandle(_HEADLESS_MUTEX_HANDLE)
        except Exception:
            pass
        _HEADLESS_MUTEX_HANDLE = None
    command = [sys.executable]
    if not getattr(sys, "frozen", False):
        command.append(os.path.abspath(sys.argv[0]))
    command.extend(sys.argv[1:] or ["--start"])
    try:
        subprocess.Popen(command, close_fds=True, creationflags=_SUBPROC_NO_WINDOW)
        print("正在重新启动: %s" % " ".join(command), flush=True)
        return True
    except Exception as error:
        print("重新启动失败: %s" % error, flush=True)
        return False


def _wait_headless_keepalive(app):
    """本进程常驻保活: 保持 stdin 管道不关闭, dsh 才不会被 EOF 结束。"""
    if app.server_process is None:
        return
    try:
        os.makedirs(RUNTIME_DIR, exist_ok=True)
        with open(HEADLESS_PID_FILE, "w", encoding="utf-8") as file_handle:
            file_handle.write("%d" % os.getpid())
    except OSError as error:
        print("写入静默启动进程号失败 (不影响保活): %s" % error, flush=True)
    print("服务运行中 (PID: %s)。停止服务: python launcher.py --stop"
          % app.server_process.pid, flush=True)
    while app.server_process.poll() is None:
        time.sleep(1)
    print("服务进程已退出 (退出码: %s)。" % app.server_process.returncode, flush=True)


def _safe_print(message):
    """把一行日志写到标准输出; 控制台编码不支持个别字符时降级为替换, 绝不因日志编码异常中断启动。"""
    try:
        print(message, flush=True)
        return
    except UnicodeEncodeError:
        pass
    except Exception:
        return
    try:
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(str(message).encode(encoding, "replace").decode(encoding, "replace"), flush=True)
    except Exception:
        pass

def _headless_probe_latest_version(app, timeout=HEADLESS_UPDATE_TIMEOUT):
    """在后台线程查询 npm latest 版本, 超过 timeout 秒直接放弃 (返回 None)。

    网络不可达 / registry 异常 / 超时一律返回 None —— 调用方据此静默跳过更新检查,
    绝不允许因为查不到版本而影响启动。
    """
    result = {}

    def _probe():
        try:
            result["latest"] = app.dsh_latest_version()
        except Exception as error:      # 查询异常等同于查不到
            result["error"] = error

    thread = threading.Thread(target=_probe, name="dsh-update-probe")
    thread.daemon = True
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        print("版本检查超过 %d 秒, 跳过更新检查继续启动" % timeout, flush=True)
        return None
    if "error" in result:
        print("版本检查失败, 跳过更新检查继续启动: %s" % result["error"], flush=True)
        return None
    return (result.get("latest") or "").strip() or None


def _headless_is_newer_version(app, latest, current):
    """latest 是否比 current 新; 任一侧解析不出合法版本号时返回 False (宁可不升级)。"""
    try:
        return bool(app._green_version_greater(latest, current))
    except Exception:
        return False


def _headless_auto_update(app, state):
    """启动期自动更新: 查 latest -> 与本机已装版本比对 -> 需要时后台升级。

    返回 True 表示确实做过升级 (调用方需继续同步内置插件)。任何失败只记日志,
    不抛异常、不阻断启动; 本机版本不低于 latest 时静默跳过, 不额外停留。
    """
    try:
        current = str(app.dsh_version() or "").strip()
    except Exception:
        current = ""
    if not current or current == "未知":
        return False
    latest = _headless_probe_latest_version(app)
    if not latest:
        print("未取到 npm 最新版本, 跳过本次更新检查", flush=True)
        return False
    if not _headless_is_newer_version(app, latest, current):
        print("版本检查完成: 本机 %s 不低于最新 %s, 无需升级" % (current, latest), flush=True)
        return False
    print("检测到 dsh 新版本: %s -> %s, 开始升级" % (current, latest), flush=True)
    state.set_update_state("upgrading")
    state.extend_deadline(HEADLESS_UPDATE_GRACE)
    # 带预估时长, 让用户知道要等多久, 而不是干等一个"正在升级"的静态文案
    state.set_status("发现新版本 %s → %s，正在升级，预计约 1-3 分钟，请稍候"
                     % (current, latest))
    upgrade_started_at = time.time()
    try:
        app.update_dsh(latest)
    except Exception as error:
        elapsed = time.time() - upgrade_started_at
        print("dsh 升级失败 (已尝试回滚, 改用当前版本继续启动, 耗时 %.1f 秒): %s"
              % (elapsed, error), flush=True)
        state.set_update_state("failed")
        state.set_status("升级失败，已回滚到原版本，继续启动")
        return False
    print("dsh 升级完成: %s -> %s (耗时 %.1f 秒)" % (current, latest, time.time() - upgrade_started_at), flush=True)
    state.set_update_state("upgraded")
    state.set_status("升级完成，正在继续启动")
    return True


def run_headless_start(open_method=None):
    """静默启动 (无 GUI 主窗口, 仅一个极简启动提示窗)。返回进程退出码。

    Args:
        open_method (str|None): 就绪后用哪种方式打开界面。"browser"=只弹系统默认浏览器
            (网页版), "desktop"=只弹 WebView2 独立窗口(桌面客户端版); 传 None 则按
            设置里的并列开关走 (桌面端 / 网页版可同时勾选, 两个都勾就两个都打开)。
            由 --start(按设置) / --start-desktop(仅桌面) / --start-browser(仅网页) 决定。

    行为:
        1. 服务已在运行 (用户重复双击) -> 直接用带 token 的地址按所选方式打开界面,
           全程不弹任何窗口, 本进程立即退出;
        2. 已有另一个静默启动进程正在起服务 (互斥量已被占用) -> 提示窗显示等待状态,
           等它就绪后打开界面并自动关闭窗口, 本进程退出, 避免多实例抢端口;
        3. 都没有 -> 提示窗显示启动状态, 后台启动服务, 就绪后用带 token 的地址按所选
           方式打开, 窗口自动关闭, 随后本进程常驻保活 (dsh 需要 stdin 管道保持
           打开, 本进程一退出服务就会跟着退);
        4. 启动超时或失败 -> 同一个提示窗内显示简短中文原因与日志路径, 只提供
           「重试」「退出」两个按钮。
    """
    global _HEADLESS_MUTEX_HANDLE
    # 互斥量句柄必须常驻模块级, 否则 Python 释放句柄后互斥量消失, 单实例失效
    _HEADLESS_MUTEX_HANDLE, is_first = _acquire_single_instance(
        SINGLE_INSTANCE_MUTEX + _HEADLESS_MUTEX_SUFFIX)
    app = Launcher()
    app.on_log = lambda message: _safe_print(message)
    port = int(app.config.get("dsh_port", 3080))
    # 打开方式并列 (2026-11-30): 传了 desktop/browser 就按指定的开; 否则按配置里的
    # 并列开关解析——两个都勾就两个界面都打开。
    if open_method == "both":
        # v23: 安装完成页两个界面都勾选时只拉一个进程, 由它两个都打开,
        # 从根上避免装完同时起两个启动器互相等锁
        headless_targets = ["desktop", "browser"]
    elif open_method in ("desktop", "browser"):
        headless_targets = [open_method]
    else:
        headless_targets = resolve_open_targets(app.config)
    if len(headless_targets) >= 2:
        opening_text = "已就绪，正在打开桌面窗口和浏览器"
        headless_target_text = "桌面窗口和浏览器"
    elif headless_targets == ["desktop"]:
        opening_text = "已就绪，正在打开桌面窗口"
        headless_target_text = "桌面窗口"
    elif headless_targets == ["browser"]:
        opening_text = "已就绪，正在打开浏览器"
        headless_target_text = "浏览器"
    else:
        opening_text = "已就绪，未勾选打开方式，只启动服务"
        headless_target_text = "界面(未勾选打开方式)"
    is_desktop = headless_targets == ["desktop"]

    def open_browser():
        """按并列开关打开界面 (desktop=WebView2 独立窗口 / browser=系统默认浏览器)。"""
        url = app._web_auth_url("http://127.0.0.1:%d" % port)
        persist_web_token(app, token_from_url(url), url)
        # method=None 时由 open_ui 按配置里的并列开关逐个打开 (可能是两个都开)
        if open_method == "both":
            app.open_ui(force=True, method="both")
        else:
            app.open_ui(force=True,
                        method=open_method if open_method in ("desktop", "browser") else None)
        print("界面地址: %s" % url, flush=True)
        if app.config.get("dsh_host", "127.0.0.1") == "0.0.0.0":
            for lan_ip in app.lan_addresses():
                print("局域网访问地址: %s" % app._web_auth_url("http://%s:%d" % (lan_ip, port)), flush=True)
        return url

    # 快速路径: 服务已在线 -> 不弹窗, 直接唤起界面后退出
    try:
        if app.is_server_running():
            print("服务已在运行, 直接唤起%s (不重复启动)"
                  % headless_target_text, flush=True)
            open_browser()
            return 0
    except Exception as error:
        print("检测服务状态失败 (按未启动继续处理): %s" % error, flush=True)

    state = _HeadlessSplashState()

    def _full_start():
        """首个实例(或接管后)的真正启动: 版本检查 -> 同步插件 -> 起服务 -> 打开界面。"""
        # 启动前自动检查 dsh 版本: 超时/网络失败/已最新都静默跳过, 绝不阻断启动
        state.extend_deadline(HEADLESS_SPLASH_TIMEOUT)
        try:
            upgraded = _headless_auto_update(app, state)
        except Exception as error:
            upgraded = False
            print("启动期版本检查异常 (忽略): %s" % error, flush=True)
        if upgraded:
            state.extend_deadline(HEADLESS_SPLASH_TIMEOUT)
        # 绿色版更新后自动同步一次内置插件 (与 GUI 行为一致)
        # 首启插件同步耗时可达数十秒甚至数分钟, 必须顺延超时预算,
        # 否则会烧光总预算后误判"启动超时"(2026-11-30 实测首启必失败)
        state.extend_deadline(HEADLESS_PLUGIN_SYNC_GRACE)
        state.set_status("正在同步内置插件")
        try:
            sync_result = app.run_post_update_bundled_sync()
            if sync_result:
                print("内置插件同步: 新装 %d 个, 更新 %d 个, 失败 %d 个"
                      % (len(sync_result["new"]), len(sync_result["updated"]),
                         len(sync_result["failed"])), flush=True)
        except Exception as error:
            print("内置插件同步失败 (不阻断启动): %s" % error, flush=True)
        # v23: 首启要下载 Node 并 npm 安装 dsh 本体 (实测 2 分钟起步, 慢网更久),
        # 单独给足预算并明示阶段, 避免被 180s 总预算判成"启动超时"
        state.extend_deadline(HEADLESS_FIRST_PREPARE_BUDGET)
        state.set_status("正在准备运行环境(下载 Node 与 dsh 组件, 首次启动较慢)")
        started = app.start_server(open_browser=False)
        app._ensure_ui_beacon_server()
        state.set_status("正在等待服务就绪")
        if not app.wait_ready(port):
            state.set_failed("启动没有完成：服务没有在预期时间内响应")
            print("服务启动后未能就绪, 请查看日志 %s" % LOG_FILE, flush=True)
            return
        state.set_status(opening_text)
        open_browser()
        state.keepalive = bool(started and app.server_process is not None)
        state.set_done(opening_text)

    def worker():
        try:
            if not is_first:
                # v23: 不再固定等 120s 判死, 而是按对方进度心跳持续等待;
                # 对方进程真的退出后由本实例接管启动。
                outcome = _wait_existing_headless(app, state, port, open_browser, opening_text)
                if outcome == "ready":
                    return
                if outcome == "timeout":
                    state.set_failed("等待已运行的启动进程超时：另一个启动进程长时间没有进展")
                    print("等待另一个启动进程超时, 请稍后重试或手动运行「启动 DSH 网页版」",
                          flush=True)
                    return
                state.set_status("之前的启动进程已退出，正在重新启动")
            _start_headless_progress_beacon(state)
            try:
                _full_start()
            finally:
                _stop_headless_progress_beacon()
        except Exception as error:
            import traceback as _traceback
            _traceback.print_exc()
            print("启动失败: %s" % error, flush=True)
            state.set_failed("启动失败：%s" % error)

    decision = _run_headless_splash(state, worker)
    _status, done, failed, final_decision = state.status_of()

    if decision == "retry" or final_decision == "retry":
        _relaunch_headless_start()
        return 1
    if decision == "exit" and not done:
        # 2026-12-01 v17 需求①: 用户点「退出」= 取消本次启动, 顺带收掉已拉起的服务进程
        print("已取消启动", flush=True)
        try:
            stop_app = app            # noqa: F821  (worker 内创建, 可能尚未赋值)
        except Exception:
            stop_app = None
        if stop_app is not None:
            try:
                stop_app.stop_server()
            except Exception as error:
                print("清理已启动的服务失败 (忽略): %s" % error, flush=True)
        return 1
    if failed:
        print("启动失败: %s (日志: %s)" % (failed, LOG_FILE), flush=True)
        return 1
    if not done:
        print("启动未完成, 已退出 (日志: %s)" % LOG_FILE, flush=True)
        return 1
    if state.keepalive:
        _wait_headless_keepalive(app)
    return 0


def main():
    args = sys.argv[1:]
    # 隐藏 flag: 发布脚本 release_upload.py 用它读取 launcher.py 当前的 GREEN_VERSION,
    # 并与打包 exe 内的版本做一致性校验. 这里直接 import GREEN_VERSION 常量即可,
    # 不走 Launcher() 初始化 (省启动开销).
    if "--print-green-version" in args:
        print(GREEN_VERSION)
        return 0
    if "--stop" in args:
        app = Launcher()
        app.on_log = lambda message: print(message)   # 命令行模式把日志打印到终端
        app.stop_server()
        return 0
    if "--silent-install" in args:
        # 静默安装模式: 全程无界面, 进度写 --progress-file, 供安装包实时读取
        try:
            progress_file, silent_port, with_desktop = parse_silent_install_args(args)
        except SilentInstallArgumentError as error:
            print("参数错误: %s" % error)
            print("用法: python launcher.py --silent-install "
                  "--progress-file <json路径> [--port 3080] [--with-desktop]")
            return 2
        return run_silent_install(progress_file, silent_port, with_desktop)
    if "--start-desktop" in args:
        # 静默启动模式(仅桌面客户端版): 后台起服务 + WebView2 独立窗口, 不弹系统浏览器
        return run_headless_start("desktop")
    if "--start-browser" in args:
        # 静默启动模式(仅网页版): 后台起服务 + 只弹系统浏览器, 不开桌面窗口
        return run_headless_start("browser")
    if "--start-both" in args:
        # v23: 安装完成页两个界面都勾选时只拉这一个进程, 由它同时打开桌面窗口和浏览器,
        # 避免起两个启动进程互相等锁导致「等待已运行的启动进程超时」
        return run_headless_start("both")
    if "--start" in args:
        # 静默启动模式(按设置里的并列开关来): 勾了哪个开哪个, 两个都勾就两个都开
        return run_headless_start(None)
    # 2026-11-30 需求: D版兄弟专属给小白用, 双击启动器不再弹控制面板,
    # 直接按设置里的界面进入; 需要环境配置/排障时才显式带 --panel 打开控制面板.
    if not args:
        return run_headless_start(None)
    if "--purge-session" in args:
        app = Launcher()
        app.on_log = lambda message: print(message)   # 命令行模式把日志打印到终端
        try:
            index = args.index("--purge-session")
            session_id = args[index + 1] if index + 1 < len(args) else ""
            session_id = (session_id or "").strip()
            if not session_id:
                print("用法: python launcher.py --purge-session <会话ID>")
                return 2
            if app.is_server_running():
                print("服务正在运行, 请先停止服务: python launcher.py --stop")
                return 1
            return 0 if app.purge_session(session_id) else 1
        except Exception as error:
            print("永久删除失败: %s" % error)
            return 1
    if "--purge-archived" in args:
        app = Launcher()
        app.on_log = lambda message: print(message)   # 命令行模式把日志打印到终端
        try:
            if app.is_server_running():
                print("服务正在运行, 请先停止服务: python launcher.py --stop")
                return 1
            deleted, missing = app.purge_archived_sessions()
            print("归档会话清理完成: 删除 %d 个, 未找到日志 %d 个" % (deleted, missing))
            return 0
        except Exception as error:
            print("清理归档失败: %s" % error)
            return 1
    if "--restore-session" in args:
        app = Launcher()
        app.on_log = lambda message: print(message)   # 命令行模式把日志打印到终端
        try:
            index = args.index("--restore-session")
            session_id = args[index + 1] if index + 1 < len(args) else ""
            session_id = (session_id or "").strip()
            if not session_id:
                print("用法: python launcher.py --restore-session <会话ID>")
                return 2
            if app.is_server_running():
                print("服务正在运行, 请先停止服务: python launcher.py --stop")
                return 1
            return 0 if app.restore_session(session_id) else 1
        except Exception as error:
            print("复原会话失败: %s" % error)
            return 1
    if "--install-plugin" in args or "--remove-plugin" in args:
        app = Launcher()
        app.on_log = lambda message: print(message)   # 命令行模式把日志打印到终端
        try:
            if "--install-plugin" in args:
                index = args.index("--install-plugin")
                spec = args[index + 1] if index + 1 < len(args) else ""
                spec = (spec or "").strip()
                if not spec:
                    print("用法: python launcher.py --install-plugin <本地插件目录或npm包名>")
                    return 2
                if app.is_server_running():
                    print("提示: 服务正在运行, 插件将在重启服务后生效。")
                # 本地目录: 归一化为 file: 形式的绝对路径 (pnpm 可识别), 不改动目录本身
                if os.path.isdir(spec):
                    spec = "file:" + os.path.abspath(spec).replace("\\", "/")
                app.install_plugin(spec)
                print("插件已安装: %s (重启服务后生效)" % spec)
                return 0
            else:
                index = args.index("--remove-plugin")
                package_name = args[index + 1] if index + 1 < len(args) else ""
                package_name = (package_name or "").strip()
                if not package_name:
                    print("用法: python launcher.py --remove-plugin <包名>")
                    return 2
                if app.is_server_running():
                    print("提示: 服务正在运行, 插件移除将在重启服务后生效。")
                app.remove_plugin(package_name)
                print("插件已移除: %s" % package_name)
                return 0
        except Exception as error:
            print("插件操作失败: %s" % error)
            return 1
    # 默认: 图形界面
    run_gui()
    return 0


if __name__ == "__main__":
    sys.exit(main())
