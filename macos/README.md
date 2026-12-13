# DSH · macOS 版

> 当前版本 **2.3.0** ｜ 产物 `DSH-macOS-2.3.0-universal.dmg` ｜ 约 **1.6 MB**（universal：Apple Silicon + Intel）
> 下载：[Release `macos-v2.3.0`](https://github.com/psterman/DeepSeekHarnessGreen-D/releases/tag/macos-v2.3.0) ｜ SHA256 `58abe6ca8cc98d87275a5edaf55f78f6e469362a552c299e012a14a716bcdb16`
> Windows 版见仓库根目录，本目录是 macOS 分支的源码与打包脚本。

---

## 一、这是什么

一句话：把官方 DSH 打包成 macOS 上双击就能装的 App，不用自己装 Node.js 和 Python。

引导器（Swift，`DSHInstaller`）负责装环境、装 13 个插件、2 个技能、拉起本地服务，并用 launchd `LaunchAgent app.dsh.web.online.agent` 托管后台服务。服务地址是 `http://127.0.0.1:3080/`。

2.3.0 起 App 内有两种打开方式，且**同时保留**：

| 按钮 | 打开位置 | 说明 |
|---|---|---|
| **启动客户端** | App 自己的窗口（`WKWebView`） | 不依赖 Safari / Chrome，窗口内有前进/后退/刷新/复制地址/用浏览器打开/切回安装器 |
| **在浏览器打开** | 系统默认浏览器 | 2.2.x 的老路子，仍完整可用 |

两条路连的是同一个本地服务和同一份数据；客户端窗口只允许在本机回环地址内导航，外链会自动交给系统默认浏览器。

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
│   ├── AppDelegate.swift   # 首装引导、窗口、版本守卫、弹窗、两个启动入口
│   ├── ClientWindow.swift  # 2.3.0 新增：WKWebView 客户端窗口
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

脚本做的事：`swiftc`（链接 AppKit + WebKit）分别编译 arm64 / x86_64 → `lipo` 合成 universal → 组装 `DSH.app` → ad-hoc 签名 → 组装 staging → `hdiutil` 出 UDZO 格式 DMG。
产物：`macos/dist/DSH-macOS-2.3.0-universal.dmg`。

改版本号：`Resources/Info.plist`、`Sources/Installer.swift` 的 `Cfg.appVersion` 与 `build.sh` 里的 `DMG` 变量。

---

## 五、版本历史（2.2.7 → 2.3.0）

| 版本 | 关键修复 |
|---|---|
| 2.2.7 | 服务交给 launchd `LaunchAgent` 托管，安装器窗口关闭不再把服务带走 |
| 2.2.8 | 前端断线自愈补丁：检测到「重新连接中」持续 6 秒自动 reload（20 秒冷却、最多 4 次）；正常渲染后清掉地址栏 `?token=` |
| 2.2.9 | 多版本守卫：版本关系判定（upgrade / downgrade / same）、旧进程收口 `terminateStrays()`、禁止反向降级、重复 App 点名 |
| 2.2.10 | 首次安装引导：从只读卷（DMG）运行时弹窗「先装进应用程序」；新增 0 号一键安装脚本；`runningFromInstallerVolume()` 用卷只读属性判定，不再只看 `/Volumes/` 前缀 |
| 2.3.0 | 新增 App 内客户端窗口（`ClientWindow.swift`，WKWebView）：文件上传/下载、外链交系统浏览器、登录态持久化；安装器窗口新增「启动客户端」，「在浏览器打开」保留；`build.sh` 链接 WebKit |

---

## 六、已知限制

- **未做 Apple 公证**：ad-hoc 签名，`spctl` 判定 rejected。首次打开必须手动放行，这是本地签名无法绕过的；根治需要 Developer ID + `notarytool` + `stapler`。
- **在线安装**：首启必须联网，否则装不了 Node.js 与 DSH 本体。
- **端口固定 3080**：被别的进程占用时会提示端口冲突，按 `6-装了旧版怎么办` 处理。
- **客户端窗口只认本机地址**：`127.0.0.1` / `localhost` 之外一律交系统浏览器，避免客户端被外站顶掉。

---

本分支基于上游 [LiuJunheng/DeepSeekHarnessGreen](https://github.com/LiuJunheng/DeepSeekHarnessGreen) 派生，遵循仓库 Apache-2.0 许可。
