# DeepSeek Harness D 版兄弟专属 · 安装包使用手册

> **平台支持**：Windows（本文，根目录 `.exe` 安装包，下载见 [Release `win-v25`](https://github.com/psterman/DeepSeekHarnessGreen-D/releases/tag/win-v25)） ｜ macOS（[`macos/`](./macos/)，下载见 [Release `macos-v2.3.0`](https://github.com/psterman/DeepSeekHarnessGreen-D/releases/tag/macos-v2.3.0)，universal 支持 Apple Silicon 与 Intel）
> macOS 2.3.0 起同一个 App 内提供两种打开方式：App 内客户端窗口 + 在浏览器打开网页版，两条路并存。
> macOS 版的装法、源码结构与自建方式见 [macos/README.md](./macos/README.md)。

> 这份文件讲的是**你下载到的那个 exe**：怎么装、装完长什么样、每个按钮干什么、安装目录里每个文件是干什么的。
>
> 版本 **1.0.61（v22）** ｜ 安装包 `DSH-Setup-Online-1.0.61-D版兄弟专属-v22.exe` ｜ 约 **33.4 MB** ｜ Windows 10 / 11 x64
>
> 安装目录里的 `README.md` 就是本文件。

---

## 一、这是个什么东西

一句话：把官方 DSH（DeepSeek Harness）——一个能读你电脑里的文件、能写代码、能跑命令的 AI 助手——打包成双击就能装的 Windows 软件。

官方原版要自己装 Node.js、配 Python、敲命令行。这个包把这些全替你办了：

- **装的时候**：Python 运行时、启动器、13 个插件、图标、快捷方式，一次到位；
- **第一次打开时**：自动联网下载 Node.js 和 DSH 本体，你不用碰任何命令；
- **用的时候**：两种界面任选——浏览器里的**网页版**，或独立窗口的**桌面客户端版**，数据互通。

代价只有一个：它是**在线包**（所以只有 33 MB），第一次启动必须联网。

---

## 二、安装全流程

### 第 1 步：下载

到 Release 页下载附件 `DSH-Setup-Online-1.0.61-D-v22.exe`。

想核对文件完整性（可选）：

| 项目 | 值 |
| --- | --- |
| 字节数 | 35060153 |
| SHA256 | `915D4C94DA5E27AD2BA60B77C0354018944F369348BC30051E228F447379A78A` |

PowerShell 核对命令：

```powershell
Get-FileHash .\DSH-Setup-Online-1.0.61-D-v22.exe -Algorithm SHA256
```

### 第 2 步：双击安装包，走完 5 个页面

向导全中文，一路「下一步」即可。

| 页面 | 你要做的 | 说明 |
| --- | --- | --- |
| 欢迎 | 下一步 | — |
| 选择安装位置 | 一般不改 | 默认 `C:\DSH`。**升级安装会自动沿用你上次的目录**，不会再出现 `C:\DSH` 和 `D:\dsh` 装两份互相抢端口的情况。路径建议不带空格和中文。 |
| 快捷方式 | 勾或不勾都行 | 两组：桌面、开始菜单。默认全部勾选。全部取消也不影响使用，安装目录里能直接启动。 |
| 准备安装 | 点「安装」 | 底部会显示"正在结束正在运行的 DSH 服务，最多约 20 秒"——老版本升级时它在收拾旧进程，属正常。 |
| 完成 | 选要打开的界面 | 两个复选框「桌面客户端版」「网页版（用系统默认浏览器打开）」，可多选，**勾哪个装完就开哪个**；默认只勾网页版。下方一行蓝字「使用说明：点这里打开」直接打开 txt 说明。 |

安装过程中它还会**自动**做三件你看不到的事（v22 修复项）：

1. 清掉 `%TEMP%` 里旧版打包残留的 `_MEIxxxxxx` 解包目录——老版本启动器是单文件自解压，反复被强杀会堆这些垃圾，堆多了启动器就报 `Failed to start embedded python interpreter!`；
2. 结束正在运行的旧 DSH 进程（`DSH_Launcher.exe` / `DSH_Update.exe` / node 服务），避免覆盖文件时提示"文件正在使用"；
3. 安装完成后刷新 Windows 图标缓存（`ie4uinit.exe -show`），让桌面和开始菜单立刻显示新图标，而不是缓存里的旧图标。

### 第 3 步：首次启动，它会自己下东西

第一次打开时：

1. 弹出一个小窗口，边下载边滚动提示（内置 200 条，等的时候可以看）；
2. 下载 **Node.js 24.22.3** 和 **DSH 本体（`@deepseek-ai/dsh`）**，合计几百 MB，**耗时取决于网速**，只需要等；
3. 服务默认监听 `127.0.0.1:3080`，**端口被占用会自动换一个**；
4. 启动完成后按你在完成页勾的选择打开界面：浏览器（地址带 token，免登录）或独立窗口。

之后每次启动都是秒开，不会重复下载。

---

## 三、两种界面怎么选

| | 网页版 | 桌面客户端版 |
| --- | --- | --- |
| 入口 | 桌面/开始菜单「启动 DSH 网页版」 | 桌面/开始菜单「启动 DSH 桌面客户端版」 |
| 实际运行 | `open_web.bat` → 系统默认浏览器打开 `http://127.0.0.1:<端口>/?token=...` | `DSH_Launcher.exe --start-desktop` |
| 长相 | 就是浏览器里的一个标签页 | 独立窗口，有自己的任务栏图标 |
| 图标 | 浅紫渐变底 + 蓝鲸 + 地球角标 | 深靛渐变底 + 蓝鲸 + 显示器角标 |
| 适合 | 边刷网页边用、要投屏、想多开窗口 | 想要"像个正经软件"、不想混在浏览器标签里 |

两者**底层是同一个服务、同一份数据**：网页版里开的会话，桌面版里能接着用，随时切换。

> 兼容性提醒：v22 把 `DSH_Launcher.exe` 从"单文件自解压（onefile）"改成了"目录式（onedir）"，所以安装目录多了 `_internal_launcher\` 文件夹（1000 多个文件）。**不能删、也不能只把 exe 单独拷到别处用**，否则启动器直接打不开。换来的是启动更快、不再往 `%TEMP%` 解压、不会再出现解包失败。

---

## 四、软件能干什么

### 4.1 本体能力（官方 DSH）

- **对话式干活**：指定一个工作区（文件夹），它就能在里面读文件、改文件、跑命令、装依赖；
- **多会话 + 归档**：不同任务分开聊，用完归档；
- **`@` 引用**：把文件或目录直接拖进上下文；
- **模型自由配**：DeepSeek 官方 API，或任何兼容 OpenAI 协议的服务，都在「设置 → 模型」里填。

### 4.2 这个包额外装的 13 个插件（开箱可用）

全部默认装好，不需要额外配置。

| 插件 | 干什么 | 在哪找 |
| --- | --- | --- |
| `dsh-d-brand` | 品牌定制：左上角 logo 换成「D版兄弟专用」淡紫鲸鱼徽标，设置入口带一次动画引导 | 界面左上角 / 更多→设置 |
| `dsh-sidebar-lite` | 右侧栏全家桶：文件资源管理器、文件预览与编辑、内嵌浏览器、CMD 终端、后台任务管理 | 界面右侧栏 |
| `dsh-sidebar-extend` | 增强官方右侧文件页签：任意路径上溯浏览、路径框跳转、右键菜单（@引用 / 编辑 / 另存为 / 复制路径），并新增"可编辑文本"页签（官方预览是只读的） | 界面右侧栏 |
| `dsh-file-browser` | 输入框工具行按钮 → 右侧浮层浏览目录、预览文本与图片、右键把文件插成 @ 引用 / 路径 / 内容 | 输入框上方工具行 |
| `dsh-memory` | 祖宗记忆库：SQLite 记忆引擎 + MCP 桥 + 自动记忆钩子 + 记忆库管理卡片 | 设置页「记忆库」 |
| `dsh-rules` | 用户规则注入：每次对话自动带上你自定义的 system prompt | 设置页「规则」 |
| `dsh-usage-stats` | 用量统计：按模型汇总 token 与费用估算（价格表可改）、逐回合明细；每条回复上方常驻显示本次消耗 token | 设置页「用量统计」/ 消息行 |
| `dsh-session-rewind` | 会话分析师：逐回合/错误统计，并能从某一回合"回退"出一个干净的续接会话 | 设置页 |
| `dsh-session-import` | 会话传输：导出走系统「另存为」对话框，也支持导入 ZIP / JSONL 回写 | 设置页 + 官方「Session 日志」按钮 |
| `dsh-archive-purge` | 一键永久删除所有已归档会话（日志 + 工作区注册表条目），不动任何官方文件 | 设置页 |
| `dsh-skill-center` | 技能中心：左侧技能入口、官方/个人技能分组管理、聊天栏技能选择器 | 左侧栏 |
| `dsh-lan-visibility` | 局域网可见性：每个工作区/会话单独设「仅本机可见」（默认）或「局域网可见」，外部设备以受限身份接入 | 设置页「局域网可见性」 |
| `dsh-ollama` | 自动发现本机 Ollama，把本地模型注册成 OpenAI 兼容 Provider，WebUI 里直接选、直接调参 | 设置页「Ollama 设置」 |

### 4.3 内置技能

`skills\` 目录自带两个：`dsh-deploy-maintain`（部署与维护）、`website-skill`（网站）。更多技能在「技能中心」里装。

---

## 五、日常怎么用

### 开一次对话

1. 打开界面，点左侧「新建会话」；
2. 选工作区——也就是**你允许它动手的那个文件夹**（不选就是默认工作区）；
3. 直接说人话，比如"把这个目录里的发票整理成一张表格"；
4. 它要跑命令或改文件时会先征求你同意，看清楚再点允许。

### 装 / 卸插件

左下角「更多 → 设置 → 插件配置」，勾选即装、取消即卸（v22 在这里加了动画引导箭头）。

### 改端口 / 改默认打开方式

编辑安装目录下的 `config.json`：

| 字段 | 默认 | 含义 |
| --- | --- | --- |
| `dsh_port` | `3080` | 服务端口，被占用会自动换 |
| `dsh_host` | `127.0.0.1` | 监听地址，只本机 |
| `ui_beacon_port` | `3081` | 界面通信用端口 |
| `auto_open_browser` | `true` | 启动后自动开浏览器 |
| `open_desktop` / `open_browser` | `false` / `true` | 启动默认打开哪个界面 |
| `language` | `zh` | 界面语言 |
| `mirror` | `auto` | 下载镜像策略（国内慢可换） |
| `auto_backup_on_dsh_upgrade` | `true` | 升级 DSH 本体前自动备份 |
| `web_token` | 随机串 | 网页版登录令牌，**别乱改**，改了浏览器里的旧地址会失效 |

改完必须**完全重启**：先「停止 DSH 服务」，再重新启动。

`config.json` 只在第一次安装时写入，**覆盖安装不会覆盖你的配置**。

### 局域网里用手机或别的电脑访问

1. 设置页「局域网可见性」，把要共享的工作区设为「局域网可见」；
2. `config.json` 里把 `dsh_host` 从 `127.0.0.1` 改成 `0.0.0.0`；
3. 重启后，用 `http://<本机IP>:3080/?token=<你的web_token>` 访问。

默认只本机可见。改成 `0.0.0.0` 意味着同一网段的设备都能连——公共 WiFi 下别开。

### 更新

两条通道，各管各的：

| 更新什么 | 怎么更新 |
| --- | --- |
| DSH 本体、界面 | 界面里官方的更新提示，或双击 `DSH_Update.exe`；升级前会自动备份 |
| 启动器、插件、图标、安装流程 | 重新跑一遍新版安装包，装到**同一个目录**覆盖即可，配置、会话、工作区都保留 |

### 关掉它（重要）

**关窗口 ≠ 停服务。** 界面关了，后台 node 服务还在跑，占一点内存和 3080 端口。

真停：开始菜单「停止 DSH 服务」，或双击 `停止 DSH 服务.bat`，或命令行 `launcher.py --stop`。

### 卸载

开始菜单 / 桌面「卸载 DSH」，或安装目录里 `卸载 DSH.bat`。流程是这样的：

1. 先弹一个说明框，讲清楚**数据存在哪、卸载会删什么、备份放哪、以后怎么恢复**；
2. 选「是（推荐）」= **先备份再卸载**，备份到 `文档\DSH备份\DSH备份_年月日-时分秒`，里面附一份「备份说明.txt」；
3. 再单独问一次**「用户目录里的数据是否一起删」**——选「否（推荐）」则保留 `%USERPROFILE%\.dsh`、`%APPDATA%\DSH`、`%LOCALAPPDATA%\DSH`，重装后登录和记忆还在；
4. 卸载开始前自动结束 python / node / 启动器进程，不会再出现"文件正在使用、请重启"；
5. `runtime\`、`plugins\`、`workspace\`、`skills\`、`pages\`、`locales\`、`_internal_launcher\` 会一并清干净——这些是运行期下载/生成的，普通卸载器默认不管，v22 专门加了清理规则。

---

## 六、包内文件说明

### 6.1 安装目录顶层（装完就有）

| 文件 / 目录 | 干什么 | 能删吗 |
| --- | --- | --- |
| `DSH_Launcher.exe` | 启动器主程序（约 11 MB，onedir）。双击按设置打开界面；支持 `--start-desktop` / `--start-browser` / `--stop` / `--panel` | 别删 |
| `_internal_launcher\` | 启动器的运行库目录（1000+ 文件，含 `python310.dll`）。v22 从 onefile 改 onedir 的产物 | **绝对不能删** |
| `DSH_Update.exe` | 升级助手（约 9.7 MB），单独升级 DSH 本体 | 别删 |
| `launcher.py` | 启动器源码，中文注释。服务启停、端口、下载、静默安装全在这 | 可读，别改 |
| `desktop-shell.py` | 桌面客户端的外壳程序（独立窗口、托盘、菜单） | 可读，别改 |
| `update_agent.py` | 更新代理，检查并拉取 DSH 本体新版 | 别改 |
| `apply_profile_defaults.py` | 首次启动写入默认配置 | 别改 |
| `i18n.py` | 多语言兜底 | 别改 |
| `config.json` | **主配置**：端口、token、语言、窗口尺寸、打开方式、镜像 | 可改，改前复制一份 |
| `presets.json` | 界面预设（提示词/参数模板） | 可改 |
| `plugins\` | 13 个内置插件，一个子目录一个插件 | 可增删 |
| `skills\` | 技能目录 | 可增删 |
| `pages\` | 界面静态资源与配套网页（`zh` / `en` / `zh-Hant`、`assets`、`index.html` 等） | 别改 |
| `locales\` | 语言包 `en.json` / `zh.json` | 可改 |
| `workspace\` | 会话的工作目录，你让它改的文件在这 | 数据，自己管理 |
| `runtime\` | 运行时（见 6.2） | 别手动删 |
| `.internal\` | 卸载时用来停服务的脚本 | 别删 |
| `unins000.exe` / `unins000.dat` | 卸载程序本体 | 别删 |
| `使用说明（先看我）.txt` | 极简版说明，安装完成页的蓝字直接打开它 | 可读 |
| `启动 DSH 网页版.bat`<br>`启动 DSH 桌面客户端版.bat`<br>`停止 DSH 服务.bat`<br>`卸载 DSH.bat` | 四个中文批处理，快捷方式指向它们和 exe | 别删 |
| `open_web.bat` / `start.bat` / `stop.bat` | 老版批处理；**`open_web.bat` 是「网页版」快捷方式的真实入口，别删** | `start.bat`/`stop.bat` 可留可删 |
| `build_exe.bat` | 打包脚本（从源码构建用） | 可删 |
| `README.md` / `README_EN.md` | 本说明 / 英文版 | 可读 |
| `LICENSE` | Apache License 2.0 全文 | 别删 |
| 6 个 `.ico` | 网页版（浅紫+地球）、桌面版（深靛+显示器）、说明、停止、卸载、启动器 | 别删 |
| `build\` / `dist\` / `__pycache__\` | 打包中间产物。安装包里**只建目录、不含内容**，装完通常是空的 | 可删 |

### 6.2 `runtime\` 里面是什么

| 路径 | 是什么 | 备注 |
| --- | --- | --- |
| `runtime\python\` | 内置便携 Python 3.10.20，启动器靠它运行 | 别删 |
| `runtime\node\` | Node.js 24.22.3 | **首次启动后才出现** |
| `runtime\dsh\` | DSH 本体（`@deepseek-ai/dsh`） | **首次启动后才出现** |
| `runtime\dsh-home\` | **你的数据**：会话记录 `*.sqlite`、账号与密钥 `.credentials.yaml`、记忆 `memory`、日志、缓存 | 最重要。卸载前务必确认已备份 |
| `runtime\npm-cache\` / `runtime\pnpm-home\` | npm / pnpm 缓存 | 可删，会自动重建 |
| `runtime\tmp\` 和 `runtime\tmp\mei\` | 安装时创建的专用临时目录（v22 不再用系统 `%TEMP%`，避免解包残留） | 可清空 |
| `runtime\web_token.txt`<br>`runtime\ui-beacon.token`<br>`runtime\ui_open_method.txt`<br>`runtime\last_run_version.txt`<br>`runtime\bundled_plugins_fingerprint.txt`<br>`runtime\launcher_headless.pid` | 运行时状态文件：令牌、上次打开方式、上次运行版本、插件指纹、后台进程号 | 别手改 |
| `runtime\npm-userconfig` | npm 用户级配置 | 别改 |

> 安装包**不含** Node.js 和 DSH 本体——这就是"33 MB 在线包"的原因，也是第一次启动必须联网的原因。

### 6.3 安装目录之外还会用到的地方

| 路径 | 内容 | 卸载时 |
| --- | --- | --- |
| `%USERPROFILE%\.dsh` | 用户级配置、登录态 | 默认保留 |
| `%APPDATA%\DSH` | 用户级数据 | 默认保留 |
| `%LOCALAPPDATA%\DSH` | 缓存与桌面端状态 | 默认保留 |
| `文档\DSH备份\DSH备份_<时间戳>` | 卸载时生成的备份（含「备份说明.txt」） | 不删 |
| `%TEMP%\dsh-install-trace.log` | 安装过程日志，排障用 | — |

### 6.4 快捷方式对应关系

| 快捷方式 | 实际指向 | 图标 |
| --- | --- | --- |
| 启动 DSH 网页版 | `open_web.bat` | 浅紫底 + 蓝鲸 + 地球 |
| 启动 DSH 桌面客户端版 | `DSH_Launcher.exe --start-desktop` | 深靛底 + 蓝鲸 + 显示器 |
| 使用说明（先看我） | `使用说明（先看我）.txt` | 说明图标 |
| 停止 DSH 服务 | `停止 DSH 服务.bat` | 停止图标 |
| 卸载 DSH | `unins000.exe` | 卸载图标 |

---

## 七、命令行速查

用内置 Python 驱动启动器（在安装目录下执行）：

```bat
cd /d C:\DSH
runtime\python\python\python.exe launcher.py                  :: 按设置打开界面
runtime\python\python\python.exe launcher.py --start-browser  :: 只开网页版
runtime\python\python\python.exe launcher.py --start-desktop  :: 只开桌面版
runtime\python\python\python.exe launcher.py --panel          :: 打开控制面板（环境配置 / 排障）
runtime\python\python\python.exe launcher.py --stop           :: 停止服务
runtime\python\python\python.exe launcher.py --purge-archived :: 清理已归档会话
runtime\python\python\python.exe launcher.py --print-green-version
```

静默安装（脚本化部署用）：

```bat
DSH_Launcher.exe --silent-install --progress-file <进度json路径> --port 3080 --with-desktop
```

---

## 八、常见问题

| 现象 | 原因 | 怎么办 |
| --- | --- | --- |
| 提示"启动器文件不完整（缺少 DSH_Launcher.exe 或 `_internal_launcher` 目录）" | exe 和它的依赖目录被分开了 | 重跑安装包覆盖安装。**别单独拷 exe** |
| 开始菜单 / 任务栏还是旧图标 | Windows 图标缓存 | 装完会自动刷新；仍有残留就取消固定再重新固定 |
| 首次启动一直卡在下载 | 网络问题 | 换镜像（`config.json` 的 `mirror`）；或挂代理后重开 |
| 报端口被占用 | 3080 被别的程序占了 | 会自动换端口；也可手动改 `dsh_port` |
| 覆盖安装 / 卸载时报"文件正在使用" | 后台 node 服务还在跑 | 先「停止 DSH 服务」；v22 已自动处理，一般不会再遇到 |
| 浏览器打不开界面 | 服务没起来，或 token 不对 | 「停止 DSH 服务」后重开；地址里的 token 必须和 `config.json` 的 `web_token` 一致 |
| 关掉窗口后电脑好像变慢了 | 服务还在后台跑 | 这是正常后台服务，不占多少；不用时「停止 DSH 服务」 |
| 双击 exe 没反应 | 可能已有实例在运行（启动器单实例） | 看任务栏 / 托盘；或先 `--stop` 再启动 |

---

## 九、版本与合规

- 当前版本：**1.0.61（v22）**
- 安装包：`DSH-Setup-Online-1.0.61-D版兄弟专属-v22.exe`，35060153 字节，SHA256 见第二节
- v22 相对 v21 的改动：启动器 `onefile → onedir`；安装前清理 `%TEMP%\_MEI*` 残留；升级时沿用上次安装目录（消除双份安装）；安装前结束旧进程；安装后刷新图标缓存。已知遗留：`DSH_Update.exe` 仍为 onefile 打包。
- 技术细节见 `docs/v22修复说明与验证报告_20261201.md` 与 `docs/v21故障现场诊断_20261201.md`。

### 开源与许可证

本项目 fork 自 [LiuJunheng/DeepSeekHarnessGreen](https://github.com/LiuJunheng/DeepSeekHarnessGreen)，遵循 **Apache License 2.0**。

- 上游基线：v21 / 1.0.60；本分支当前：v22 / 1.0.61
- 上游原始 README 已归档至 `docs/README-original.md`、`docs/README-original_EN.md`
- 运行期依赖（Node.js、Python、`@deepseek-ai/dsh`）适用各自第三方许可证，不随源码仓库分发
- 对上游的异议请通过 Issue 提出

```
Copyright 2026 LiuJunheng

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
```

D 版打包与插件定制：D 版兄弟。
