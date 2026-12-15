---
AIGC:
    Label: "1"
    ContentProducer: 001191440300708461136T1XGW3
    ProduceID: 5e318c29291f5a67de4fd03be45f5834_f6947fceed7e11f1961f525400f8a581
    ReservedCode1: Gwugln1u0ledgePTIs+G67rvV9yPPm5qlWG6B9eL+iL0BDY5saigfI4igSSrWGv0dFxIRJv4bSn7iM6DU5GPcWye2TLOCLPp1JSMVSNVHG1iHXZj87hSO980NkY3M/Y1efBZcCyBzG2fVdCml/aTxaUzWmwoeU48neqiJ/nSOVblsa8pitapQfRy9Ig=
    ContentPropagator: 001191440300708461136T1XGW3
    PropagateID: 5e318c29291f5a67de4fd03be45f5834_f6947fceed7e11f1961f525400f8a581
    ReservedCode2: Gwugln1u0ledgePTIs+G67rvV9yPPm5qlWG6B9eL+iL0BDY5saigfI4igSSrWGv0dFxIRJv4bSn7iM6DU5GPcWye2TLOCLPp1JSMVSNVHG1iHXZj87hSO980NkY3M/Y1efBZcCyBzG2fVdCml/aTxaUzWmwoeU48neqiJ/nSOVblsa8pitapQfRy9Ig=
---

# Changelog

本分支基于上游 [LiuJunheng/DeepSeekHarnessGreen](https://github.com/LiuJunheng/DeepSeekHarnessGreen) 派生。
以下记录本分支自身引入的改动。

## [1.0.61] - 2026-12-15（v25）

### 修复

- **全屏「准备工作台」闸门遮挡**：浏览器扩展未连接（`bridgeIssues`）、`hostGap`、`diyGap` 时，`@dsh-workbench/core` 前端产物里的 `gateActionOf()` 会把判定置为 `hold`，随后轮询停止，全屏遮罩永久驻留并让 `#root` 保持 `inert`，点击、滚动、指针事件全部失效。v25 在 `launcher.py` 的 `apply_runtime_hotfixes()` 中新增 `bootgate-downgrade` 补丁：`phase=ready` 或 `phase=failed` 立即 `close`，其余状态只做 `wait` 提示，最多 60 次轮询（约 24 秒）后无条件 `close`。
- **`preflight.json` 写入 EPERM 导致整轮探测被判 `failed`**：`@dsh-workbench/adapter-probe` 的 `preflight-snapshot.js` 中 `writeJsonFile(...)` 改为 `__v25WriteJsonRetry(...)`，8 次退避重试（20/40/.../160 ms），彻底失败只记一条 warn，不再把瞬时文件占用放大成 `failed` 相位。

### 说明

- 两处补丁均为运行时自愈，`prepare_all()` 与 `start_server()` 两个入口幂等执行，重复启动不会重复修改；原文件自动备份为 `*.v24bak`，改回扩展名即可回退。
- 安装包品牌、图标、快捷方式、卸载备份流程与 v24 一致；`runtime\dsh-home` 等用户数据继续从安装包排除，启动后自愈落盘。
- 浏览器扩展（OpenCLI 桥接）仍需单独加载才能使用依赖登录态的面板，未加载时不再锁死整页。
- 详细验证过程见 `docs/v25修复说明与验证报告_20261215.md`。

## [macOS 2.3.0] - 2026-12-13

在 2.2.10 的基础上新增 App 内客户端窗口，同时**保留网页版入口**，两条路并存。

### 新增
- `macos/Sources/ClientWindow.swift`：基于 `WKWebView` 的客户端窗口 `DSHClientWindowController`
  - 只允许本机回环地址在窗口内导航，外链一律交给系统默认浏览器
  - 实现 `WKUIDelegate` 文件选择回调，插件里的 `<input type="file">` 可用
  - 非网页响应走下载，存到「下载」目录并自动去重
  - `WKWebsiteDataStore.default()` 持久化，登录态重启后保留
  - 顶部工具栏：后退 / 前进 / 刷新 / 复制地址 / 用浏览器打开 / 切回安装器

### 变更
- 安装器窗口按钮重排为 6 个：`安装 / 修复环境`、`启动客户端`、`在浏览器打开`、`停止服务`、`打开安装目录`、`隐私与安全性`
- 原「启动并打开网页」改名为「在浏览器打开」，行为不变
- `macos/build.sh` 链接 `WebKit`、编译列表加入 `ClientWindow.swift`，产物改名 `DSH-macOS-2.3.0-universal.dmg`，卷名 `DSH`
- 版本号 2.2.10 → 2.3.0（`Cfg.appVersion`、`Info.plist` 两处）
- 文档 `2-被拦住怎么办`、`3-装了什么` 按双入口口径重写，保留 0 号一键安装脚本等 2.2.10 内容

### 保留（未回退 2.2.7～2.2.10 的修复）
- launchd `LaunchAgent app.dsh.web.online.agent` 托管服务，关窗不停服务
- 前端断线自愈（「重新连接中」6 秒自动 reload）
- 多版本守卫：`terminateStrays()`、禁止反向降级、重复 App 点名
- 首装引导：只读卷运行时提示「先装进应用程序」

### 验证
- `swiftc` 双架构编译通过，`lipo` 产物 `x86_64 arm64`
- 产物 `DSH-macOS-2.3.0-universal.dmg`，1,650,240 bytes，SHA256 `58abe6ca8cc98d87275a5edaf55f78f6e469362a552c299e012a14a716bcdb16`
- `hdiutil verify` VALID；`codesign` ad-hoc；`spctl` rejected（与 2.2.x 一致，未公证）

## [macOS 2.2.10] - 2026-12-05

首次把 macOS 分支纳入本仓库，源码位于 `macos/`。

### 新增
- 首次安装引导：从只读卷（DMG）启动时弹窗提示「先装进应用程序」，提供「安装到应用程序 / 稍后，先试用」两个按钮，选择安装后自动 `ditto` 到 `/Applications/DSH.app`、清隔离属性并重启；已存在旧版时先说明版本差异，确认后才替换，旧版移入废纸篓。
- DMG 根目录新增 `0-首次安装-双击我-装到应用程序.command`，排在最靠上，一键完成「复制到 /Applications + 清 `com.apple.quarantine` + 回读校验 + 启动」。
- 卷判定改用 `.volumeIsReadOnlyKey`，修复自定义挂载点下首次安装引导不弹窗的问题（原实现只看 `/Volumes/` 前缀）。

### 修复（累计至 2.2.10）
- 2.2.7：服务改为 launchd `LaunchAgent app.dsh.web.online.agent` 托管，安装器退出不再连带杀死服务。
- 2.2.8：前端断线自愈，检测到「重新连接中」持续 6 秒自动刷新（20 秒冷却、最多 4 次），并在正常渲染后清除地址栏 `?token=`。
- 2.2.9：多版本守卫，新增版本关系判定、旧进程收口 `terminateStrays()`、禁止降级、重复 App 点名。

### 已知限制
- ad-hoc 签名，未做 Apple 公证，首次打开需手动放行。
- 在线安装，首启必须联网。

## [1.0.61] - 2026-12-01（v22）

### 修复

- **启动器不再解包临时目录**：`DSH_Launcher.exe` 由 PyInstaller `--onefile` 改为 onedir，依赖置于 `_internal_launcher/`。彻底消除 `Failed to start embedded python interpreter!` 与 `%TEMP%\_MEI*` 残留堆积。
- **消除启动超时**：前序实例崩溃导致的 `等待已运行的启动进程超时` 不再出现。
- **安装目录不再分裂**：安装脚本改用 `UsePreviousAppDir=yes`，并在向导期探测注册表及 `C:\DSH`、`D:\dsh`、`D:\DSH`、`E:\DSH` 等常见路径，静默安装自动沿用既有目录，不再强制新建 `C:\DSH`。
- **图标缓存及时刷新**：安装完成阶段执行 `ie4uinit.exe -show` 并重建 `IconCache.db` / `iconcache*`。
- **安装前环境清理**：自动清理历史 `%TEMP%\_MEI*`、停止残留服务、终止 `DSH_Launcher.exe` 与 `DSH_Update.exe`。

### 优化

- 快捷方式名称与安装目录全面中文化。
- 卸载流程不依赖控制面板入口。
- 安装包体积 38.1 MB → 35.0 MB。

### 已知问题

- `DSH_Update.exe` 仍为 `--onefile` 打包。
- 已固定旧版任务栏图标的机器，升级后需手动取消固定再重新固定一次。

## [1.0.60] - 上游基线（v21）

本分支的起点，功能与上游 `1.0.60` 一致，未作额外改动。
*（内容由AI生成，仅供参考）*
