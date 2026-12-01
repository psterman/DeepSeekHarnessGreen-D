# DeepSeek Harness 桌面绿色整合版 · D 版兄弟定制分支

> **本仓库是 [LiuJunheng/DeepSeekHarnessGreen](https://github.com/LiuJunheng/DeepSeekHarnessGreen) 的派生分支（fork）。**
> 项目主体由原作者 **LiuJunheng** 开发，遵循 **Apache License 2.0**。
> 本分支在其基础上做了安装包与启动链路的工程化修复，未改变项目定位与核心功能。
> 本文档已把**原作者的完整项目介绍**与**本分支的改动说明**合并在一起，原始版本另存于 [docs/README-original.md](docs/README-original.md)。

| 项 | 值 |
|---|---|
| 上游仓库 | https://github.com/LiuJunheng/DeepSeekHarnessGreen |
| 上游 Gitee 镜像 | https://gitee.com/liujunheng/DeepSeekHarnessGreen |
| 本分支基线版本 | `1.0.60`（v21） |
| 本分支当前版本 | `1.0.61`（v22） |
| 开源协议 | Apache License 2.0 |

---

## 目录

- [一、本分支做了什么（v22 / 1.0.61）](#一本分支做了什么v22--1061)
- [二、项目介绍（原作者 LiuJunheng）](#二项目介绍原作者-liujunheng)
  - [亮点速览](#亮点速览)
  - [快速上手](#快速上手)
  - [主要界面按钮](#主要界面按钮)
  - [绿色整合与数据](#绿色整合与数据)
  - [内置插件](#内置插件)
  - [数据维护（恢复 / 永久删除归档会话）](#数据维护恢复--永久删除归档会话)
  - [双通道独立更新](#双通道独立更新)
  - [局域网远程访问](#局域网远程访问)
  - [常见问题](#常见问题)
  - [DSH 经验 Skill](#dsh-经验-skill)
- [三、本分支目录结构](#三本分支目录结构)
- [四、从源码构建](#四从源码构建)
- [五、与上游的同步](#五与上游的同步)
- [六、许可证与致谢](#六许可证与致谢)

---

## 一、本分支做了什么（v22 / 1.0.61）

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

## 二、项目介绍（原作者 LiuJunheng）

> 以下内容出自原作者 README，除版式与链接指向外未做删改。

本项目把 [DeepSeek Harness](https://github.com/deepseek-ai)（命令 `dsh`）封装成 Windows 上**双击即用**的绿色整合版：不用敲命令、不用单独装 Python / Node、不用手动开浏览器，整合包拿走就能用。

> **下载**：[**本分支 Release v1.0.61**](https://github.com/psterman/DeepSeekHarnessGreen-D/releases/latest)（安装包 `DSH-Setup-Online-1.0.61-D-v22.exe`）
> 从源码自行构建见[第四章](#四从源码构建)。上游原项目发布页：[GitHub Release](https://github.com/LiuJunheng/DeepSeekHarnessGreen/releases/latest) ｜ [Gitee Release](https://gitee.com/liujunheng/DeepSeekHarnessGreen/releases)。

### 亮点速览

- **⚡ 双击即用**：用 `DSH_Launcher.exe`（无需装 Python）或 `start.bat`，首次点「安装环境」即可自动就绪。
- **🖥️ 桌面版界面**：默认以**独立桌面窗口**打开（内嵌 WebView2，完全脱离浏览器，像原生桌面 App 一样独立成窗）；也可一键切回 **原始 WebUI**（用系统浏览器打开）。「桌面窗口 / 网页窗口」随时切换，默认方式可在设置里改。
- **🐳 绿色便携**：Node、dsh、npm/pnpm 缓存、会话数据、临时文件**全部在本目录 `runtime/`**——不写用户主目录、不装系统、不写注册表；内置便携 Node/Python，下载国内镜像优先、连不上自动回退官方。整个文件夹拷到任意电脑即可继续用。
- **📦 内置 13 款实用插件**：会话回退 / 导入、用量统计、文件浏览、清理归档、侧边栏、背景影画、**Ollama 本地大模型接入**、**祖宗记忆库（跨会话自动记忆，v3 默认关闭）**、**用户规则注入（类似 TRAE 规则功能，v4 支持 WebUI 内编辑）**、**技能中心（左侧入口 + 官方/个人技能分组管理 + 聊天栏技能选择器）**、**局域网可见性（工作区 / 对话的仅本机可见权限）** 等。
- **🔒 两通道独立自更新**：官方核心（dsh）与绿色版外围互不干扰，各查各的、各备各的；dsh 核心升级默认自动备份（可在常规设置关闭），失败给出手动地址，**不丢你的设置与会话**。
- **🎯 局域网远程访问**：一键把服务绑定到 `0.0.0.0` 并**自动放行 Windows 防火墙**，手机 / 其它电脑可直接打开 WebUI。
- **🌐 中英双语界面**：启动器右上角一键切换中文 / English，所有按钮、下拉框、弹窗、状态实时刷新，无需重启。语言偏好自动保存到 `config.json`。

### 快速上手

1. 解压后双击 `DSH_Launcher.exe` 或 `start.bat`。
2. 点【安装环境】：自动下载便携 Node → 本地安装 dsh → 补齐内置 Python（需联网，npm 进度逐行显示）。
3. 点【启动服务】→ 自动打开独立桌面窗口（也可切到网页窗口）。
4. 网页：设置 → 模型 → 填入 DeepSeek API Key，选择工作区。
5. 之后双击启动器，点【启动服务】即可。

### 主要界面按钮

| 按钮 | 作用 |
|------|------|
| 安装环境 | 下载便携 Node + 安装 dsh + 补齐内置 Python |
| 启动/停止服务 | 拉起/停止 dsh 服务（启动后自动打开界面） |
| 桌面窗口/网页窗口 | 手动打开：桌面窗口 = 内嵌 WebView2 独立窗口；网页窗口 = 系统浏览器打开 WebUI |
| 检查更新 | 检测官方 dsh 最新版本，更新前自动备份旧版 |
| 检查绿色版更新 | 检测绿色版外围更新，由独立更新程序 `DSH_Update.exe` 覆盖安装并重启 |
| 插件管理 | 查看/搜索/安装/移除插件 |
| 数据维护 | 服务停止后：恢复（取消归档）或永久删除归档会话 |
| 设置 | 镜像源、端口、局域网绑定等 |

### 绿色整合与数据

- 全部本地化：便携 Node、dsh 包、npm/pnpm 缓存、会话数据、临时文件，全在 `runtime/` 下，不产生用户目录残留。
- 不污染系统：不装全局包、不改 PATH、不写注册表。
- 整目录迁移：停止服务 → 复制文件夹到新电脑 → 双击即用。
- 彻底卸载：直接删除文件夹，无残留。
- 轻量分发 zip：发布包不含 `runtime/`，体积小；新机联网后自动下载 Node/Python/dsh。

### 内置插件

全部为纯插件（不修改官方文件），采用 Apache License 2.0 开源。

| 插件 | 一句话功能 |
|------|-----------|
| `dsh-file-browser` | WebUI 内文件浏览/预览/右键塞进对话 |
| `dsh-archive-purge` | 查看归档会话（清理归档只读页） |
| `dsh-session-rewind` | 会话被工具崩溃回退到某可行回合 |
| `dsh-session-import` | 导出的会话 ZIP/JSONL 导回本机 |
| `dsh-usage-stats` | 用量统计 + 每条消息的 token/预估费用 |
| `dsh-sidebar-extend` | 官方右侧栏 tab 类型插件（默认启用），接管文件树、右键 @引用、编辑、另存为、复制路径 |
| `dsh-sidebar-lite` | 旧版侧栏（默认停用），自建完整右侧面板 |
| `dsh-media-background` | 本地目录视频作为 WebUI 背景播放 |
| `dsh-ollama` | 自动识别本机 Ollama 服务并接入，模型选择器直接选 Ollama 模型 |
| `dsh-memory` | 祖宗记忆库：SQLite 沉淀对话关键信息，下次自动召回注入 system prompt（v3 默认关闭，省 token） |
| `dsh-rules` | 用户规则注入：类似 TRAE 规则，每次对话自动注入 system prompt（v4 支持 WebUI 内编辑） |
| `dsh-skill-center` | 技能中心：左侧栏技能入口 + 聊天输入框技能选择器（点选插入 `/name`） |
| `dsh-lan-visibility` | 局域网可见性：设置工作区/对话是否为"仅本机可见"（默认）或"局域网可见" |

各插件详细用法见 `plugins/<插件名>/README.md`。

### 数据维护（恢复 / 永久删除归档会话）

dsh 官方**没有**"永久删除会话"和"取消归档"功能——网页里的"归档"只是把会话隐藏（日志全保留）。本启动器在**停止服务**后直接操作本地数据，做到：

- **恢复（取消归档）**：会话重新出现在列表，日志与内容不受影响（召回放逐的武将，既往不咎）；
- **永久删除**：彻底删除日志 + 工作区注册表条目 + **新旧两种投影缓存**，不可恢复（削籍夺职，永不叙用）；
- **缓存残留（幻影会话）**：升级过 dsh 后，个别早已删除的会话仍会在投影缓存里留下标题缓存（`storages/session_projcache/sessions/session-*.json`），它们没有日志、不属于任何工作区、在 WebUI 里也看不到。会话管理会把它们标成「缓存残留」，底部显示"共 N 个会话，其中 M 个缓存残留"，勾选「删除选中」即可一并清除（2026-10-27 修复：此前只清旧版缓存，新版缓存漏删导致这类行删不掉；无标题的残留也已纳入列表）。

入口：主窗口「数据维护 → 会话管理」，勾选会话后点「恢复选中 / 删除选中」。

### 双通道独立更新

两条**完全独立、互不干扰**的更新通道：

| 通道 | 更新对象 | 入口 | 更新源 |
|------|----------|------|--------|
| 官方核心 | dsh 本体（npm 包） | 「检查更新」 | 官方 npm / GitHub（动态检测所有标签） |
| 绿色版外围 | 启动器 / exe / 插件 / 文档 | 「检查绿色版更新」 | GitHub Release（连不通自动转 Gitee 镜像） |

核心更新只动 `runtime/dsh/`，外围更新只动程序根目录并**跳过 `config.json` 与 `runtime/`**（你的设置与会话数据不被动）；覆盖前旧文件自动备份到 `runtime/update/backup/`，新版有问题可手动复制回退。

**更新后内置插件会自动同步一次**：外围更新完成、启动器重启后，会自动补装本版新增的内置插件、并把已装插件更新到随包源码（结果**写在启动器日志里**，不必自己记着去点「插件管理」）。判断依据是 `runtime/last_run_version.txt` 里记录的版本号 —— 所以**手动下载 zip 解压覆盖**这种更新方式同样会触发；同步失败会保留标记，下次启动自动重试。

### 局域网远程访问

主窗口「网络设置」→ 服务绑定选 **局域网 (0.0.0.0)** → 保存并【启动服务】，就绪日志会显示 `局域网访问地址: http://<本机IP>:3080`，其它电脑/手机打开即可使用。受信任主机不填 = 自动信任全部局域网 IP；填了只信任填写的地址。**凭据（API Key）类特权操作仍仅本机可改**，属官方安全保护。本机模式（默认 `127.0.0.1`）与以往完全一致。

> 常用设置（镜像源 / 端口 / 局域网）也可在 `config.json` 里改：`mirror`（auto/cn/official）、`dsh_port`、`dsh_host`、`trusted_hosts`。

### 常见问题

| 问题 | 处理 |
|------|------|
| 提示找不到 Python | 内置便携 Python 缺失且下载失败（多为网络问题），按 start.bat 提示手动装 Python 3 勾选 Add to PATH 兜底 |
| 下载 Node / 安装 dsh 慢 | 界面设置把镜像源切到「国内」或「官方」再试（默认已 `mirror=cn`） |
| 端口被占用 | 设置里改端口（如 3090）后保存重启动 |
| shell 工具报 `Windows ACL temp root must be outside the workspace` | 该会话工作区包含了 `runtime/tmp`；开新会话时在工作区选择器里选 **workspace** 目录（启动器会自动预置） |
| 网页打不开 | 看 `runtime/server.log`；确认防火墙没拦 127.0.0.1 |
| 设置 API Key 报 `EPERM: rename denied` | 偶发，属安全软件实时扫描冲突，重试一次即可；频繁出现则把目录加入安全软件白名单 |
| 绿色版更新失败 | 更新程序会弹窗给出手动下载地址（GitHub / Gitee 发布页 + 直链），解压后覆盖到程序根目录（**不要**覆盖 `config.json` 与 `runtime/`） |
| `Failed to start embedded python interpreter!` / `%TEMP%` 下 `_MEI*` 堆积 | v21 及更早版本的已知缺陷，**本分支 v22 已通过 onedir 打包修复**，请使用 1.0.61 及以上 |
| 升级后任务栏图标还是旧图 | 已固定的任务栏项有独立缓存，取消固定后重新固定一次即可 |

### DSH 经验 Skill

本项目部署 / 维护 / 插件开发经验已沉淀为 TRAE Skill **`dsh-deploy-maintain`**（源文件在 `skills/dsh-deploy-maintain/`，含 51 条避坑速查），已安装到 TRAE 全局 skills，新会话可直接使用。

---

## 三、本分支目录结构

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

本项目整体（启动器 `launcher.py`、绿色版外壳、内置插件）统一采用 **Apache License 2.0**：

- 原始作品：`Copyright (c) 2026 LiuJunheng`（[DeepSeekHarnessGreen](https://github.com/LiuJunheng/DeepSeekHarnessGreen)）
- 本分支修改部分同样以 Apache-2.0 发布

协议副本见 [LICENSE](LICENSE)。依据 Apache-2.0 第 4 条，本分支保留上游 LICENSE 全文与版权声明，并在本文档中明确标注修改来源与修改内容。
若上游作者认为本分支存在不当之处，请提交 Issue，将及时调整或撤下。

运行时依赖（`@deepseek-ai/dsh`、Node.js、便携 Python 等）为各第三方项目自己的许可证，仅在本地运行时目录内安装使用，不随源码分发。
