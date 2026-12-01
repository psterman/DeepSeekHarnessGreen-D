# -*- coding: utf-8 -*-
"""安装后应用新手默认配置：把新手用不上的插件写入 profile 的 disabled 列表。

由安装包在完成后台调用一次，幂等；也适用于绿色包手动运行。
判定依据：DSH 内核以 <profile>/package.json 中 dsh.profile.disabled 作为插件停用唯一有效开关。
"""
import io
import json
import os
import shutil
import subprocess
import sys
import time

# 新手用不上的插件：模型本地推理、局域网可见性、归档清理、会话导入/回溯、用量统计、
# 插件市场聚合入口、观星/媒体背景装饰、以及会与官方 files 标签冲突的 better-sidebar
ROOKIE_DISABLED = [
    "dsh-ollama",
    "dsh-lan-visibility",
    "dsh-archive-purge",
    "dsh-session-import",
    "dsh-session-rewind",
    "dsh-usage-stats",
    "dsh-plugin-hub",
    "dsh-media-background",
    "dsh-better-sidebar",
]

APP = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(APP, "runtime", "dsh-home", "profiles", "web", "package.json")
MARK = os.path.join(APP, "runtime", ".profile-defaults-applied")
LOG = os.path.join(APP, "runtime", "apply_defaults.log")


def log(msg):
    try:
        with io.open(LOG, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def apply_once():
    j = json.loads(io.open(PROFILE, encoding="utf-8").read())
    prof = j.setdefault("dsh", {}).setdefault("profile", {})
    cur = [str(x) for x in (prof.get("disabled") or [])]
    merged = list(dict.fromkeys(cur + ROOKIE_DISABLED))
    if merged == cur:
        return False
    shutil.copy2(PROFILE, PROFILE + ".bak-defaults")
    prof["disabled"] = merged
    io.open(PROFILE, "w", encoding="utf-8", newline="\n").write(
        json.dumps(j, ensure_ascii=False, indent=2)
    )
    log("disabled 已写入 %d 项" % len(merged))
    return True


def restart_service():
    exe = os.path.join(APP, "DSH_Launcher.exe")
    if not os.path.exists(exe):
        return
    try:
        subprocess.run([exe, "--stop"], timeout=90, creationflags=0x08000000)
        time.sleep(4)
        subprocess.Popen([exe, "--start"], creationflags=0x08000000)
        log("已重启服务使配置生效")
    except Exception as e:
        log("重启失败: %s" % e)


def main():
    if os.path.exists(MARK):
        log("已应用过，跳过")
        return
    # 首次安装时 profile 由 launcher 首次启动创建，轮询等待最多 150 秒
    for _ in range(50):
        if os.path.exists(PROFILE):
            try:
                changed = apply_once()
                if changed:
                    restart_service()
                io.open(MARK, "w", encoding="utf-8").write(time.strftime("%Y-%m-%d %H:%M:%S"))
                return
            except Exception as e:
                log("写入失败: %s" % e)
                return
        time.sleep(3)
    log("等待 profile 超时，未应用")


if __name__ == "__main__":
    main()
