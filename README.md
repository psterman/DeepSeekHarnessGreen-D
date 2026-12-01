# DeepSeek Harness 桌面绿色整合版 · D 版兄弟定制分支

> 本仓库是 [LiuJunheng/DeepSeekHarnessGreen](https://github.com/LiuJunheng/DeepSeekHarnessGreen) 的**派生分支（fork）**。
> 上游项目版权归原作者 LiuJunheng 所有，遵循 **Apache License 2.0**。
> 本分支仅在上游基础上做了安装包与启动链路的工程化修复，**未改变上游项目的核心定位与功能**。

- 上游仓库：https://github.com/LiuJunheng/DeepSeekHarnessGreen
- 上游 Gitee 镜像：https://gitee.com/liujunheng/DeepSeekHarnessGreen
- 本分支基线版本：`1.0.60`（v21）
- 本分支当前版本：`1.0.61`（v22）

上游项目的完整功能介绍请见 [docs/README-original.md](docs/README-original.md)（原样保留，未做删改）。

---

## 一、这是什么

把 [DeepSeek Harness](https://github.com/deepseek-ai)（命令 `dsh`）封装成 Windows 上**双击即用**的绿色整合版：

- 不装 Python、不装 Node、不敲命令
- 便携 Node / dsh / npm 缓存 / 会话数据全部收在 `runtime/` 内，不写注册表
- 默认以内嵌 WebView2 的独立桌面窗口启动，可一键切回网页模式
- 内置 13 款纯插件（文件浏览、会话回退、用量统计、Ollama 接入、技能中心等）

以上能力均来自上游项目，本分支不做改动。

---

## 二、本分支做了什么（v22 / 1.0.61）

v21 在实际分发中暴露出四类安装与启动故障，本分支针对性做了修复：

| # | 问题现象 | 根因 | 本分支的处理 |
|---|----------|------|--------------|
| 1 | `Failed to start embedded python interpreter!`，`%TEMP%\_MEIxxxx` 残留堆积 | `DSH_Launcher.exe` 用 PyInstaller `--onefile` 打包，每次启动都要解压到 `%TEMP%`，失败即崩 | 改为 **onedir** 打包，依赖放入 `_internal_launcher/`，不再解包临时目录 |
| 2 | `等待已运行的启动进程超时` | 第一个实例解包崩溃后，第二个实例 `app.wait_ready(port)` 空等超时 | 随第 1 项一并消除；安装与启动前先终止残留进程 |
| 3 | 安装目录分裂，用户被装到 `C:\DSH`，旧版却仍在 `D:\dsh` | `UsePreviousAppDir=no` + `DisableDirPage=no` | 改为 `UsePreviousAppDir=yes`，并在向导期探测注册表与常见盘符下的既有安装目录，静默安装自动沿用 |
| 4 | 图标已换成品牌蓝鲸，任务栏仍显示旧羽毛笔 | Explorer / 任务栏固定项图标缓存未刷新 | 安装完成后执行 `ie4uinit.exe -show` 并重建 `IconCache.db` |

附加修复：

- 安装前清理历史 `%TEMP%\_MEI*` 残留、停止残留服务、终止 `DSH_Launcher.exe` / `DSH_Update.exe`
- 卸载流程不再依赖控制面板，快捷方式与安装目录全部中文化
- 安装包体积从 38.1 MB 降至 35.0 MB

验证报告：[docs/v22修复说明与验证报告_20261201.md](docs/v22修复说明与验证报告_20261201.md)
故障诊断过程：[docs/v21故障现场诊断_20261201.md](docs/v21故障现场诊断_20261201.md)

### 已知遗留

- `DSH_Update.exe` 仍是 `--onefile` 打包，更新程序体积小、执行频率低，暂未调整
- 任务栏已固定旧图标的机器，升级后仍需手动「取消固定 → 重新固定」一次

---

## 三、目录结构

```
.
├── launcher.py                  # 启动器主程序（Tkinter GUI + 服务编排）
├── desktop-shell.py             # WebView2 桌面壳
├── i18n.py                      # 中英文案
├── update_agent.py              # 绿色版外围更新程序
├── apply_profile_defaults.py    # 浏览器 profile 默认值注入
├── config.json                  # 默认配置（镜像源、端口等）
├── presets.json                 # 启动提示 / 预设文案
├── build_exe.bat                # PyInstaller 打包脚本
├── *.bat                        # 启动 / 停止 / 卸载入口
├── *.ico                        # 全套品牌图标
├── plugins/                     # 13 款内置插件（纯插件，不改官方文件）
├── pages/                       # 内置网页资源
├── locales/                     # 语言包
├── skills/                      # 内置技能
├── installer/
│   └── setup_v22.iss            # Inno Setup 安装包脚本（v22）
└── docs/                        # 上游 README 归档与故障/修复文档
```

`runtime/`、`_internal_launcher/`、`build/`、`dist/` 及各类 `.exe` 均为运行依赖或构建产物，已在 `.gitignore` 中排除，不入库。

---

## 四、从源码构建

### 1. 准备

- Python 3.11+
- Inno Setup 6（编译安装包需要）
- 依赖：`pip install pyinstaller pywebview`

### 2. 打包启动器

```bat
build_exe.bat
```

产物为 `dist\DSH_Launcher\`（onedir 目录，含 `_internal_launcher\` 依赖）。
**注意：请勿改回 `--onefile`**，否则会重新引入 `%TEMP%\_MEI*` 解包失败问题。

### 3. 编译安装包

```bat
"C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\setup_v22.iss
```

产物为 `installer\Output\DSH-Setup-Online-1.0.61-D版兄弟专属-v22.exe`。

---

## 五、与上游的同步

本分支只改动了安装与启动链路，插件与界面层跟随上游。合并上游更新时，重点关注：

- `plugins/`、`pages/`、`locales/`、`skills/` —— 可直接采用上游版本
- `launcher.py` —— 本分支对服务编排、进程清理、目录探测有改动，需手动合并
- `build_exe.bat` / `installer/` —— 本分支独有，冲突时保留本分支

---

## 六、许可证与致谢

本项目遵循 **Apache License 2.0**，完整协议见 [LICENSE](LICENSE)。

- 原始作品：Copyright 2026 **LiuJunheng**（[DeepSeekHarnessGreen](https://github.com/LiuJunheng/DeepSeekHarnessGreen)）
- 本分支修改部分同样以 Apache-2.0 发布

依据 Apache-2.0 第 4 条，本分支保留上游 LICENSE 与版权声明、在本文档中明确标注修改来源与修改内容。
若上游作者认为本分支存在不当之处，请提交 Issue，将及时调整或撤下。
