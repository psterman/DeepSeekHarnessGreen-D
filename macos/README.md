# DSH 网页版 · macOS 版

> 当前版本 **2.2.10** ｜ 产物 `DSH-Web-Online-macOS-2.2.10-universal.dmg` ｜ 约 **1.5 MB**（universal：Apple Silicon + Intel）
> 下载：[Release `macos-v2.2.10`](https://github.com/psterman/DeepSeekHarnessGreen-D/releases/tag/macos-v2.2.10) ｜ SHA256 `453cf4492e2c6d70ed996f94c98f4472e215ea234c200e4754b6b19e9539b58b`
> Windows 版见仓库根目录，本目录是 macOS 分支的源码与打包脚本。

---

## 一、这是什么

一句话：把官方 DSH 打包成 macOS 上双击就能装的 App，不用自己装 Node.js 和 Python。

引导器（Swift，`DSHInstaller`）负责装环境、装 13 个插件、2 个技能、拉起本地服务，并用 launchd `LaunchAgent app.dsh.web.online.agent` 托管后台服务。浏览器打开的地址是 `http://127.0.0.1:3080/`。

和 Windows 版一样是在线包，第一次启动必须联网下载 Node.js 与 DSH 本体。

---

## 二、装法（只有三步）

1. 打开 DMG，双击 **`0-首次安装-双击我-装到应用程序.command`**
   它会把 App 复制到 `/Applications/DSH.app`、清掉 `com.apple.quarantine`、然后直接启动。
2. 若被系统拦住（“无法验证开发者”）：双击 **`1-打不开先双击我-自动放行.command`**，或到「系统设置 → 隐私与安全性」点「仍要打开」。
3. 之后从「应用程序」正常打开即可。

DMG 根目录附带 5 份说明，遇到问题按症状对号入座：

| 文档 | 解决什么 |
|---|---|
| `2-被拦住怎么办-按弹窗对号入座.md` | Gatekeeper 各类拦截弹窗 |
| `3-装了什么-插件与技能清单.md` | 装了哪些插件/技能、放在哪 |
| `4-还显示重新连接中-点这里.md` | 左下角一直「重新连接中」 |
| `5-断线了-现在会自己恢复.md` | 断线自愈机制说明 |
| `6-装了旧版怎么办-多版本不再打架.md` | 装了多个版本互相抢端口 |

---

## 三、目录结构

```
macos/
├── Sources/                # Swift 引导器源码
│   ├── main.swift          # 入口
│   ├── AppDelegate.swift   # 首装引导、窗口、版本守卫、弹窗
│   └── Installer.swift     # 环境安装、服务托管、插件部署
├── Resources/
│   ├── Info.plist          # Bundle 信息（版本号在这里改）
│   ├── AppIcon.icns
│   ├── 0-首次安装-双击我-装到应用程序.command
│   ├── 1-打不开先双击我-自动放行.command
│   ├── plugins/            # 随包分发的 13 个插件
│   └── skills/             # 随包分发的 2 个技能
├── docs/                   # 打进 DMG 的用户文档
├── build.sh                # 一条命令出 DMG
└── dist/                   # 构建产物（已 gitignore）
```

---

## 四、自己构建

要求：macOS 11+，装好 Xcode Command Line Tools（`xcode-select --install`）。

```bash
bash macos/build.sh
```

脚本做的事：`swiftc` 分别编译 arm64 / x86_64 → `lipo` 合成 universal → 组装 `DSH.app` → ad-hoc 签名 → 组装 staging → `hdiutil` 出 UDZO 格式 DMG。
产物：`macos/dist/DSH-Web-Online-macOS-2.2.10-universal.dmg`。

改版本号：`Resources/Info.plist` 与 `build.sh` 里的 `DMG` 变量。

---

## 五、2.2.6 → 2.2.10 修了什么

| 版本 | 关键修复 |
|---|---|
| 2.2.7 | 服务交给 launchd `LaunchAgent` 托管，安装器窗口关闭不再把服务带走 |
| 2.2.8 | 前端断线自愈补丁：检测到「重新连接中」持续 6 秒自动 reload（20 秒冷却、最多 4 次）；正常渲染后清掉地址栏 `?token=` |
| 2.2.9 | 多版本守卫：版本关系判定（upgrade / downgrade / same）、旧进程收口 `terminateStrays()`、禁止反向降级、重复 App 点名 |
| 2.2.10 | 首次安装引导：从只读卷（DMG）运行时弹窗「先装进应用程序」；新增 0 号一键安装脚本；`runningFromInstallerVolume()` 用卷只读属性判定，不再只看 `/Volumes/` 前缀 |

---

## 六、已知限制

- **未做 Apple 公证**：ad-hoc 签名，`spctl` 判定 rejected。首次打开必须手动放行，这是本地签名无法绕过的；根治需要 Developer ID + `notarytool` + `stapler`。
- **在线安装**：首启必须联网，否则装不了 Node.js 与 DSH 本体。
- **端口固定 3080**：被别的进程占用时会提示端口冲突，按 `6-装了旧版怎么办` 处理。

---

本分支基于上游 [LiuJunheng/DeepSeekHarnessGreen](https://github.com/LiuJunheng/DeepSeekHarnessGreen) 派生，遵循仓库 Apache-2.0 许可。
