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
