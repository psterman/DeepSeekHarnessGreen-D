; ===========================================================================
; v25 (2026-12-15) 打包说明
; ---------------------------------------------------------------------------
; v25 相对 v24 只加两处运行时自愈补丁, 都写在 launcher.py 的 apply_runtime_hotfixes
; 里, prepare_all / start_server 两个入口幂等执行, 不覆盖用户数据:
;   1) bootgate-downgrade: @dsh-workbench/core 前端产物里的 gateActionOf 由 hold
;      降级为 close —— 未连接浏览器扩展 / hostGap / diyGap 不再把整页盖住并锁死
;      点击, 只有启动初期保持进度提示, 且最多约 24 秒后无条件放行。
;      改动文件自动备份为 *.v24bak。
;   2) preflight-write-retry: adapter-probe 写 preflight.json 的原子写加 8 次退避
;      重试, Windows 上偶发 EPERM rename 不再把整轮探测判成 failed。
; 其余(品牌 / 图标 / 快捷方式 / 卸载备份流程 / 排除清单)与 v24 完全一致。
; ===========================================================================

; ===========================================================================
; v24 (2026-12-14) 打包说明
; ---------------------------------------------------------------------------
; v24 相对 v23 的实质变化集中在 launcher.py: 新增 apply_runtime_hotfixes() 运行时自愈,
; 在 prepare_all() 与 start_server() 两个入口幂等执行, 固化本轮已验证的 5 处修复:
;   1) pnpm 供应链校验: 按需向 profile 的 pnpm-workspace.yaml 补齐
;      minimumReleaseAgeExclude 条目, 避免新发布包被 minimumReleaseAge 拦下后
;      "正在准备运行环境"无限重试卡死; 不关闭供应链保护, 不设 minimumReleaseAge=0。
;   2) profile 级 registry 固定为 npmmirror, 不受用户级 .npmrc 指向 npmjs 影响。
;   3) dshmarket 市场 403: host gate 抛异常时按 sameOrigin 回落放行(仍校验回环 Host、
;      同源 Origin、sec-fetch-site), 不再把内部异常变成"不受信任的地址, 已拒绝"。
;   4) dsh-rewind 插件同步: ctx 属性访问改 try/catch, 修 conversationEvents without inject。
;   5) hyperframes-studio 注册检查: 产物缺少 __ModuleLoader__.load 包装时给出明确提示。
; 升级安全性沿用 v23: 同一 AppId 覆盖升级 + UsePreviousAppDir; [Files] 继续排除
; runtime\dsh-home(用户会话数据) 与 runtime\dsh / node / pnpm-home / npm-cache 等运行时目录,
; config.json 使用 onlyifdoesntexist 保护, 因此覆盖安装不会丢用户数据。
; 另: 包内 runtime\python 的 pip 已修复为完整版(原 ensurepip/operations\build 缺失导致 pip 不可用)。
; ===========================================================================

#define MyAppName "DeepSeek Harness"
#define MyAppVersion "1.0.61"
#define SrcDir "C:\Users\pstem\AppData\Roaming\Tencent\Marvis\User\oAN1i2VepNsAvnAEgyq59xh6fz7g\workspace\conv_2c101faf43d44ae58597bf6fd4ed9cad\temp\v25src"
#define HelperDir "C:\Users\pstem\AppData\Roaming\Tencent\Marvis\User\oAN1i2VepNsAvnAEgyq59xh6fz7g\workspace\conv_2c101faf43d44ae58597bf6fd4ed9cad\temp"
#define OutDir "C:\Users\pstem\AppData\Roaming\Tencent\Marvis\User\oAN1i2VepNsAvnAEgyq59xh6fz7g\workspace\conv_ced798ec6af04965b439527df9d59685\output"

[Setup]
AppId={{8F3A2C71-5D64-4C2B-9E11-A1B2C3D4E5F6}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion} D版兄弟专属
AppPublisher=D版兄弟
DefaultDirName=C:\DSH
DisableProgramGroupPage=yes
OutputDir={#OutDir}
OutputBaseFilename=DSH-Setup-Online-1.0.61-D版兄弟专属-v25
SetupIconFile={#SrcDir}\DSH_Launcher_purple.ico
UninstallDisplayIcon={app}\DSH_Launcher.ico
UninstallDisplayName={#MyAppName} {#MyAppVersion} D版兄弟专属
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; v5: 安装/卸载时检测并提醒关闭占用中的程序, 避免文件被占用导致残留
CloseApplications=yes
RestartApplications=no
DisableWelcomePage=no
; v22: 升级时默认沿用上次安装目录, 消除 C:\DSH 与 D:\dsh 双份安装导致的目录分裂
UsePreviousAppDir=yes
DisableDirPage=no

[Languages]
Name: "chs"; MessagesFile: "compiler:Default.isl"

[Tasks]
; ---- v19 需求②: 向导新增「快捷方式」勾选页, 由用户自己决定是否创建桌面/开始菜单快捷方式 ----
; checkedonce: 默认勾选; 若用户取消过, 以后升级安装会记住不再勾选
Name: "desktopicon"; Description: "在桌面创建快捷方式（启动 DSH 网页版 / 桌面客户端版 / 卸载 DSH）"; GroupDescription: "快捷方式："; Flags: checkedonce
Name: "menuicon"; Description: "在开始菜单创建快捷方式（含使用说明、停止 DSH 服务）"; GroupDescription: "快捷方式："; Flags: checkedonce

[Dirs]
; v22: 安装目录内固定创建临时目录, 供启动器/更新程序使用, 不再依赖 %TEMP%
Name: "{app}\runtime\tmp"
Name: "{app}\runtime\tmp\mei"

[Files]
Source: "{#SrcDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "build\*,dist\*,__pycache__\*,*.bak,*.bak-*,build-update.log,runtime\pip-cache\*,runtime\dsh\*,runtime\node\*,runtime\pnpm-home\*,runtime\npm-cache\*,runtime\dsh-home\*,runtime\server.log,runtime\apply_defaults.log,runtime\tmp\*,runtime\dsh-home\integrations\*,runtime\dsh-home\dsh-market\*,runtime\dsh-home\*.log,runtime\dsh-home\.credentials.yaml,runtime\dsh-home\.dshw-size.json,runtime\dsh-home\*.sqlite,runtime\dsh-home\*.sqlite-*,runtime\dsh-home\*.db,runtime\dsh-home\*.db-*,runtime\dsh-home\logs\*,runtime\dsh-home\memory\*,runtime\dsh-home\cache\*,runtime\dsh-home\dshw\*,runtime\pyinstaller\*,runtime\python\python\ensurepip\*,runtime\python\python\Lib\lib2to3\*,runtime\python\python\Lib\idlelib\*,runtime\python\python\Lib\unittest\test\*,runtime\python\python\include\*,runtime\python\python\libs\*,runtime\python\python\Tools\*,runtime\python\python\NEWS.txt"
Source: "{#SrcDir}\config.json"; DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "{#HelperDir}\stop_dsh.ps1"; DestDir: "{tmp}"; Flags: dontcopy
Source: "{#SrcDir}\启动 DSH 网页版.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SrcDir}\启动 DSH 桌面客户端版.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SrcDir}\停止 DSH 服务.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SrcDir}\卸载 DSH.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SrcDir}\使用说明（先看我）.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#HelperDir}\stop_dsh_uninstall.ps1"; DestDir: "{tmp}"; Flags: dontcopy
Source: "{#HelperDir}\stop_dsh_uninstall.ps1"; DestDir: "{app}\.internal"; Flags: ignoreversion
Source: "{#HelperDir}\stop_dsh_uninstall.py"; DestDir: "{app}\.internal"; Flags: ignoreversion

[Icons]
; ---- v19 需求①: 所有快捷方式统一配图标, 网页版与桌面客户端版一眼可区分 ----
;   DSH_Web.ico     = 浅紫渐变底 + 蓝鲸 + 右下地球角标   (网页版)
;   DSH_Desktop.ico = 深靛渐变底 + 蓝鲸 + 右下显示器角标 (桌面客户端版)
;   DSH_Readme.ico  / DSH_Stop.ico / DSH_Uninstall.ico  = 说明 / 停止 / 卸载
; 是否创建桌面、开始菜单快捷方式, 由安装向导里的「快捷方式」勾选页(标准任务页)决定。
Name: "{userdesktop}\启动 DSH 网页版"; Filename: "{app}\open_web.bat"; WorkingDir: "{app}"; IconFilename: "{app}\DSH_Web.ico"; Comment: "DSH 网页版：用系统默认浏览器打开完整界面"; Tasks: desktopicon
Name: "{userdesktop}\启动 DSH 桌面客户端版"; Filename: "{app}\DSH_Launcher.exe"; Parameters: "--start-desktop"; WorkingDir: "{app}"; IconFilename: "{app}\DSH_Desktop.ico"; Comment: "DSH 桌面客户端版：独立窗口运行"; Tasks: desktopicon
Name: "{userdesktop}\卸载 DSH"; Filename: "{uninstallexe}"; IconFilename: "{app}\DSH_Uninstall.ico"; Comment: "卸载 DSH：卸载前可先备份会话记录与配置"; Tasks: desktopicon
Name: "{userprograms}\启动 DSH 网页版"; Filename: "{app}\open_web.bat"; WorkingDir: "{app}"; IconFilename: "{app}\DSH_Web.ico"; Comment: "DSH 网页版：用系统默认浏览器打开完整界面"; Tasks: menuicon
Name: "{userprograms}\启动 DSH 桌面客户端版"; Filename: "{app}\DSH_Launcher.exe"; Parameters: "--start-desktop"; WorkingDir: "{app}"; IconFilename: "{app}\DSH_Desktop.ico"; Comment: "DSH 桌面客户端版：独立窗口运行"; Tasks: menuicon
Name: "{userprograms}\使用说明（先看我）"; Filename: "{app}\使用说明（先看我）.txt"; IconFilename: "{app}\DSH_Readme.ico"; Comment: "安装目录中文说明"; Tasks: menuicon
Name: "{userprograms}\停止 DSH 服务"; Filename: "{app}\停止 DSH 服务.bat"; WorkingDir: "{app}"; IconFilename: "{app}\DSH_Stop.ico"; Comment: "停止后台运行中的 DSH 服务"; Tasks: menuicon
Name: "{userprograms}\卸载 DSH"; Filename: "{uninstallexe}"; IconFilename: "{app}\DSH_Uninstall.ico"; Comment: "卸载 DSH：卸载前可先备份会话记录与配置"; Tasks: menuicon

[UninstallRun]
Filename: "{app}\runtime\python\python\python.exe"; Parameters: "launcher.py --stop"; WorkingDir: "{app}"; Flags: runhidden waituntilterminated skipifdoesntexist; RunOnceId: "V5StopDSHService"
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im DSH_Launcher.exe"; Flags: runhidden waituntilterminated; RunOnceId: "V5KillDesktopShell"
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im DSH_Update.exe"; Flags: runhidden waituntilterminated; RunOnceId: "V5KillUpdater"

[UninstallDelete]
; 运行时下载的 Node/DSH 本体不属安装清单, 默认卸载不会删 -> 之前"卸载不干净"的原因
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\plugins"
Type: filesandordirs; Name: "{app}\workspace"
Type: filesandordirs; Name: "{app}\skills"
Type: filesandordirs; Name: "{app}\locales"
Type: filesandordirs; Name: "{app}\pages"
Type: files; Name: "{app}\setup_trace.log"
; v22: onedir 依赖目录与安装目录内临时目录需要一并清理
Type: filesandordirs; Name: "{app}\_internal_launcher"
Type: filesandordirs; Name: "{app}\runtime\tmp"
Type: filesandordirs; Name: "{app}"

[Messages]
UninstallAppFullTitle=卸载 DeepSeek Harness
ConfirmUninstall=确定要完全卸载 %1 及其所有组件吗？
UninstalledAll=%1 已卸载完成。程序文件、快捷方式与开始菜单入口均已移除。若您在卸载前选择了备份，会话记录与配置文件已保存到「文档」目录下的 DSH备份 文件夹中。
UninstalledMost=%1 卸载完成，但部分文件未能删除，可能仍被占用，请重启后再手动清理。
UninstalledAndNeedsRestart=%1 已卸载完成，需重启电脑以彻底清除被占用的文件。
SetupAppTitle=安装 DeepSeek Harness
SetupWindowTitle=安装 DeepSeek Harness
WelcomeLabel1=欢迎使用 DeepSeek Harness 安装向导
WelcomeLabel2=这个向导将指引你完成 DeepSeek Harness 的安装。%n%n继续之前，建议关闭其它正在运行的程序。
WizardSelectTasks=快捷方式
SelectTasksDesc=勾选后就在对应位置创建带图标的快捷方式。网页版是浅紫底+地球图标，桌面客户端版是深靛底+显示器图标，一眼就能分出来。取消勾选也不影响使用，随时可以从安装目录启动。
SelectDirLabel3=安装程序将把 DeepSeek Harness 安装到下列文件夹。
SelectDirBrowseLabel=点击「下一步」继续。如需选择其它文件夹，请点击「浏览」。
; ---- v19 补充: 清掉安装向导里残留的英文默认文案, 让整个向导全中文 ----
WizardSelectDir=选择安装位置
SelectDirDesc=DeepSeek Harness 要安装到哪个文件夹？
ButtonBrowse=浏览(&R)...
DiskSpaceMBLabel=至少需要 [mb] MB 可用磁盘空间。
DiskSpaceGBLabel=至少需要 [gb] GB 可用磁盘空间。
SelectTasksLabel2=勾选下面需要在哪些位置创建快捷方式，然后点击「下一步」。全部不勾选也不影响使用，安装后随时可以从安装目录启动。
ClickNext=点击「下一步」继续，或点击「取消」退出安装。
WizardReady=准备安装
ConfirmExitTitle=退出安装
ConfirmExit=安装还没完成。现在退出将不会安装 %1。%n%n你可以稍后重新运行安装程序完成安装。%n%n确定要退出安装吗？
ExitSetupTitle=退出安装
ExitSetupMessage=安装还没完成。现在退出将不会安装 %1。
ReadyLabel1=安装程序已准备好，即将在你的电脑上安装 DeepSeek Harness。
ReadyLabel2a=点击「安装」开始安装；如需检查或更改设置，请点击「上一步」。
InstallingLabel=正在安装 DeepSeek Harness，请稍候……
FinishedHeadingLabel=正在完成 DeepSeek Harness 安装向导
FinishedLabel=DeepSeek Harness 已安装完成。请在下方选择启动方式。
ButtonNext=下一步(&N)
ButtonBack=上一步(&B)
ButtonInstall=安装(&I)
ButtonFinish=完成(&F)
ButtonCancel=取消
ButtonYes=是(&Y)
ButtonNo=否(&N)
ButtonOK=确定

[Code]
var
  RbDesktop, RbWeb: TNewCheckBox;   { 2026-11-30: 桌面端/网页版并列可多选; 控制面板选项已彻底移除 }
  LblText: TNewStaticText;
  LblHelp: TNewStaticText;   { v17 需求②: 「使用说明」改为独立说明链接文字, 不再与界面选项并列为复选框 }
  Built, Done: Boolean;
  RemoveUserData: Boolean;
  { v19 需求④: 卸载前的会话记录/配置备份 }
  BackupRequested: Boolean;
  BackupDone: Boolean;
  BackupTarget: String;

// ---- v10 新增: 卸载期静默判断 ----
// 原来直接判断 IsSilentMode(), 该变量只在安装期有向导, 卸载期调用会抛
// Runtime error (at 40:45): Internal error: Cannot call "IsSilentMode()" function during Uninstall.
function IsSilentMode(): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if (CompareText(ParamStr(I), '/SILENT') = 0) or (CompareText(ParamStr(I), '/VERYSILENT') = 0) then
      Result := True;
end;

// ---- v10 新增: 卸载前彻底结束占用进程 (解决「文件正在使用」) ----
procedure KillRunningDSH();
var
  ResultCode: Integer;
  PyExe, TraceFile, PS, AppDir: String;
begin
  AppDir := ExpandConstant('{app}');
  TraceFile := GetEnv('TEMP') + '\dsh-uninstall-trace.log';
  SaveStringToFile(TraceFile, '[' + GetDateTimeString('hh:nn:ss', ':', ':') + '] start app=' + AppDir + #13#10, True);

  PyExe := AppDir + '\runtime\python\python\python.exe';
  if FileExists(PyExe) and FileExists(AppDir + '\launcher.py') then
  begin
    Exec(PyExe, 'launcher.py --stop', AppDir, SW_HIDE, ewWaitUntilTerminated, ResultCode);
    SaveStringToFile(TraceFile, '  launcher --stop rc=' + IntToStr(ResultCode) + #13#10, True);
  end;

  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im DSH_Launcher.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im DSH_Update.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);

  if FileExists(AppDir + '\.internal\stop_dsh_uninstall.py') and FileExists(PyExe) then
  begin
    Exec(PyExe, '"' + AppDir + '\.internal\stop_dsh_uninstall.py" "' + AppDir + '"', AppDir, SW_HIDE, ewWaitUntilTerminated, ResultCode);
    SaveStringToFile(TraceFile, '  py-stop rc=' + IntToStr(ResultCode) + #13#10, True);
  end
  else
    SaveStringToFile(TraceFile, '  py-stop missing' + #13#10, True);
  Sleep(800);
end;

// v22: 本段位于 Trace 声明之前, 使用独立日志函数, 避免前向引用
procedure V22Log(const S: String);
var
  Line: String;
begin
  Line := GetDateTimeString('hh:nn:ss', #0, #0) + ' ' + S + #13#10;
  SaveStringToFile(GetEnv('TEMP') + '\dsh-install-trace.log', Line, True);
  SaveStringToFile(ExpandConstant('{app}\setup_trace.log'), Line, True);
end;

// ---------------------------------------------------------------------------
// v22 新增: 清理 PyInstaller onefile 遗留的临时解包目录
// v21 及更早的 DSH_Launcher.exe / DSH_Update.exe 是 onefile 打包, 每次运行都会在
// %TEMP% 解包出 _MEIxxxxxx 目录。启动被打断或被强杀时会残留, 堆积后解包容易失败,
// 表现为 "Failed to start embedded python interpreter!" /
// "Failed to remove temporary directory: ..."。安装前统一清掉, 只清理 _MEI 开头的目录。
// ---------------------------------------------------------------------------
procedure CleanLegacyPyInstallerTemp();
var
  TempDir, SubDir: String;
  FindRec: TFindRec;
  Removed: Integer;
begin
  TempDir := GetEnv('TEMP');
  if TempDir = '' then
    Exit;
  Removed := 0;
  if FindFirst(TempDir + '\_MEI*', FindRec) then
  begin
    try
      repeat
        if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
        begin
          SubDir := TempDir + '\' + FindRec.Name;
          if DelTree(SubDir, True, True, True) then
            Removed := Removed + 1;
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
  V22Log('v22: 已清理残留 _MEI 临时目录 ' + IntToStr(Removed) + ' 个');
end;

// ---------------------------------------------------------------------------
// v22 新增: 刷新 Windows 图标缓存
// 图标文件被覆盖后, 资源管理器/任务栏/开始菜单可能仍缓存旧图标(用户看到的羽毛笔),
// 安装完成时重建图标缓存并通知外壳刷新。
// ---------------------------------------------------------------------------
procedure RefreshIconCache();
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\ie4uinit.exe'), '-show', '', SW_HIDE,
    ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{cmd}'),
    '/c del /a /f /q "%LOCALAPPDATA%\IconCache.db" >nul 2>nul & ' +
    'del /a /f /q "%LOCALAPPDATA%\Microsoft\Windows\Explorer\iconcache*" >nul 2>nul & ' +
    'ie4uinit.exe -show',
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  V22Log('v22: 已请求刷新图标缓存 rc=' + IntToStr(ResultCode));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  R: Integer;
begin
  Result := '';
  NeedsRestart := False;
  { v22: 先清理 onefile 残留的 %TEMP%\_MEI* 解包目录, 再停服务 }
  try
    CleanLegacyPyInstallerTemp();
  except
  end;
  { v19 需求③: 等待过程要说明"在等什么", 不要让进度条空转 }
  try
    WizardForm.StatusLabel.Caption := '正在结束正在运行的 DSH 服务，最多约 20 秒，请稍候……';
  except
  end;
  try
    ExtractTemporaryFile('stop_dsh.ps1');
    Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' +
      ExpandConstant('{tmp}\stop_dsh.ps1') + '" -TargetDir "' + ExpandConstant('{app}') + '"',
      '', SW_HIDE, ewWaitUntilTerminated, R);
  except
  end;
  Sleep(800);
  try
    WizardForm.StatusLabel.Caption := '正在复制程序文件，文件较多时请耐心等待，不要关闭窗口……';
  except
  end;
end;

procedure Trace(const S: String);
begin
  SaveStringToFile(ExpandConstant('{app}\setup_trace.log'),
    GetDateTimeString('hh:nn:ss', #0, #0) + ' ' + S + #13#10, True);
end;

// ---- v17 需求②: 完成页重排 ----
// 旧版「桌面客户端版 / 使用说明 / 网页版」三项混排且文字被裁切, 现改为:
//   1) 只留两项界面选择(桌面客户端版 / 网页版), 复选框高度放大到 26px 不再裁切文字;
//   2) 「使用说明」改为独立的一行说明文字(蓝字下划线可点击), 不再是并列复选框;
//   3) 按最下方控件底部自适应增高向导窗口, 杜绝半截控件与截断文字。
procedure OpenReadme(Sender: TObject);
var
  ResultCode: Integer;
begin
  ShellExec('open', ExpandConstant('{app}\使用说明（先看我）.txt'), '',
    ExpandConstant('{app}'), SW_SHOWNORMAL, ewNoWait, ResultCode);
end;

procedure BuildFinishOptions;
var
  Top0, L, W, Need, Extra: Integer;
begin
  if Built then Exit;
  Built := True;
  { v19: WantDesk/WantMenu 由「快捷方式」页决定, 这里不再覆盖 }

  WizardForm.FinishedHeadingLabel.Caption := 'DeepSeek Harness 安装完成';
  WizardForm.FinishedLabel.Visible := False;

  L := WizardForm.FinishedLabel.Left;
  W := WizardForm.FinishedPage.ClientWidth - L - 12;
  Top0 := WizardForm.FinishedLabel.Top;
  if Top0 < 40 then Top0 := 40;

  LblText := TNewStaticText.Create(WizardForm.FinishedPage);
  LblText.Parent := WizardForm.FinishedPage;
  LblText.Left := L;
  LblText.Top := Top0;
  LblText.Width := W;
  LblText.Height := 40;
  LblText.WordWrap := True;
  LblText.Caption := 'DeepSeek Harness 已安装完成。' + #13#10 +
    '安装完成后要打开的界面（可多选，勾哪个开哪个）：';

  RbDesktop := TNewCheckBox.Create(WizardForm.FinishedPage);
  RbDesktop.Parent := WizardForm.FinishedPage;
  RbDesktop.Left := L + 10;
  RbDesktop.Width := W - 10;
  RbDesktop.Height := 26;
  RbDesktop.Top := Top0 + 46;
  RbDesktop.Caption := '桌面客户端版';
  RbDesktop.Checked := False;

  RbWeb := TNewCheckBox.Create(WizardForm.FinishedPage);
  RbWeb.Parent := WizardForm.FinishedPage;
  RbWeb.Left := L + 10;
  RbWeb.Width := W - 10;
  RbWeb.Height := 26;
  RbWeb.Top := RbDesktop.Top + 30;
  RbWeb.Caption := '网页版（用系统默认浏览器打开）';
  RbWeb.Checked := True;

  { v17: 使用说明 = 独立说明文字(可点击打开), 不与上面两项并列 }
  LblHelp := TNewStaticText.Create(WizardForm.FinishedPage);
  LblHelp.Parent := WizardForm.FinishedPage;
  LblHelp.Left := L + 10;
  LblHelp.Top := RbWeb.Top + RbWeb.Height + 14;
  LblHelp.Width := W - 10;
  LblHelp.Height := 20;
  LblHelp.AutoSize := False;
  LblHelp.WordWrap := False;
  LblHelp.Caption := '使用说明：点这里打开「使用说明（先看我）.txt」';
  LblHelp.Font.Color := clBlue;
  LblHelp.Font.Style := [fsUnderline];
  LblHelp.Cursor := crHand;
  LblHelp.OnClick := @OpenReadme;

  Need := LblHelp.Top + LblHelp.Height + 10;
  if Need > WizardForm.FinishedPage.ClientHeight then
  begin
    Extra := Need - WizardForm.FinishedPage.ClientHeight;
    WizardForm.Height := WizardForm.Height + Extra;
  end;
  SaveStringToFile(ExpandConstant('{app}\finish_geom.txt'),
    'top0=' + IntToStr(Top0) + ' pageH=' + IntToStr(WizardForm.FinishedPage.ClientHeight) +
    ' wizH=' + IntToStr(WizardForm.Height) + ' need=' + IntToStr(Need) +
    ' rbWebTop=' + IntToStr(RbWeb.Top) + ' rbWebBottom=' + IntToStr(RbWeb.Top + RbWeb.Height) +
    ' helpTop=' + IntToStr(LblHelp.Top) + ' helpBottom=' + IntToStr(LblHelp.Top + LblHelp.Height), False);
end;

procedure TrimShortcuts;
begin
  // v19: 只清理历史遗留的旧名字快捷方式。新版快捷方式(启动 DSH 网页版 /
  // 启动 DSH 桌面客户端版 / 使用说明（先看我）/ 停止 DSH 服务 / 卸载 DSH)
  // 由 [Icons] 按 Check 函数创建, 这里绝不能删, 否则用户刚装完桌面图标就消失。
  DeleteFile(ExpandConstant('{userdesktop}\DSH.lnk'));
  DeleteFile(ExpandConstant('{userdesktop}\DSH 桌面版.lnk'));
  DeleteFile(ExpandConstant('{userdesktop}\DSH 控制面板.lnk'));
  DeleteFile(ExpandConstant('{userdesktop}\DSH 网页版.lnk'));
  DeleteFile(ExpandConstant('{userdesktop}\DSH 桌面客户端版.lnk'));
  DeleteFile(ExpandConstant('{userprograms}\DSH.lnk'));
  DeleteFile(ExpandConstant('{userprograms}\DSH 桌面版.lnk'));
  DeleteFile(ExpandConstant('{userprograms}\DSH 控制面板.lnk'));
  DeleteFile(ExpandConstant('{userprograms}\DSH 网页版.lnk'));
  DeleteFile(ExpandConstant('{userprograms}\DSH 桌面客户端版.lnk'));
  DeleteFile(ExpandConstant('{userprograms}\卸载 DeepSeek Harness.lnk'));
  Trace('旧名字快捷方式已清理; 新版快捷方式按向导任务页勾选创建');
end;

procedure DoLaunchActions;
var
  ResultCode: Integer;
  Ok: Boolean;
  WantDesktop: Boolean;
  WantWeb: Boolean;
  LaunchParam: String;
begin
  { v23 (2026-12-03): 完成页只拉起一个启动进程。
    旧版两个都勾时会同时起 --start-desktop 和 open_web.bat: 后起的那个拿不到单实例锁,
    只能干等前一个把服务拉起来; 而首启要下载 Node + npm 安装 dsh 本体, 实测 2 分钟起步,
    等待方 120 秒就判死, 弹出「等待已运行的启动进程超时」; 用户点重试又起新进程, 越点越乱。
    现在: 两个都勾 -> --start-both (同一进程把桌面窗口和浏览器都打开);
          只勾一个 -> 对应的单个参数。.bat 快捷方式保持原样, 供日后单独启动。 }
  WantDesktop := (RbDesktop <> nil) and RbDesktop.Checked;
  WantWeb := (RbWeb <> nil) and RbWeb.Checked;
  if (not WantDesktop) and (not WantWeb) then
  begin
    Trace('两个都没勾, 安装完成后不启动任何界面');
    Exit;
  end;
  // v22: onedir 版启动器依赖 _internal_launcher 目录, 缺失时不要裸启动
  if (not FileExists(ExpandConstant('{app}\DSH_Launcher.exe'))) or
     (not DirExists(ExpandConstant('{app}\_internal_launcher'))) then
  begin
    Trace('v23: 启动器文件不完整, 放弃自动启动');
    MsgBox('启动器文件不完整（缺少 DSH_Launcher.exe 或 _internal_launcher 目录）。' + #13#10#13#10 +
           '请重新运行安装包覆盖安装，或到安装目录手动运行 DSH_Launcher.exe。', mbError, MB_OK);
    Exit;
  end;
  if WantDesktop and WantWeb then
    LaunchParam := '--start-both'
  else if WantDesktop then
    LaunchParam := '--start-desktop'
  else
    LaunchParam := '--start-browser';
  Trace('v23: 单入口启动, 参数=' + LaunchParam +
        ' (桌面=' + IntToStr(Ord(WantDesktop)) + ', 网页=' + IntToStr(Ord(WantWeb)) + ')');
  Ok := ShellExec('open', ExpandConstant('{app}\DSH_Launcher.exe'), LaunchParam,
    ExpandConstant('{app}'), SW_SHOWMINIMIZED, ewNoWait, ResultCode);
  Trace('v23: 启动器 ShellExec=' + IntToStr(Ord(Ok)));
end;

procedure DoAllFinishActions;
begin
  if Done then Exit;
  Done := True;
  Trace('=== DoAllFinishActions 开始 ===');
  { v19: 快捷方式是否创建已由「快捷方式」页 + [Icons] Check 决定, 此处不再强制 }
  TrimShortcuts;
  { v22: 图标文件已就位, 刷新系统图标缓存, 避免仍显示旧羽毛笔图标 }
  RefreshIconCache();
  DoLaunchActions;
  Trace('=== DoAllFinishActions 结束 ===');
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpFinished then
    BuildFinishOptions;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpFinished then
  begin
    Trace('NextButtonClick(wpFinished) 触发');
    DoAllFinishActions;
  end;
end;

procedure DeinitializeSetup();
begin
  if Built and (not Done) then
  begin
    Trace('DeinitializeSetup 兜底触发');
    DoAllFinishActions;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    Trace('ssPostInstall 完成');
end;

{ ============================================================
   v19 需求④: 卸载前备份会话记录与配置 + 明确告知管理方式
   老版本只有一句「是否同时删除会话记录与配置文件？」, 用户不知道
   数据存在哪、不备份会怎样、卸载后会怎么处理。现在改为:
     1) 卸载一开始弹一个说明框: 列出全部存放路径、卸载会发生什么、
        备份去哪里、如何长期保留;
     2) 默认「先备份再卸载」, 备份到「文档\DSH备份\DSH备份_时间戳」;
     3) 额外勾选项才删除用户目录(.dsh / AppData\DSH), 默认保留;
     4) 备份目录内写一份「备份说明.txt」, 讲清楚怎么还原。
   ============================================================ }

function IsSkippedBackupDir(const Name: String): Boolean;
var
  N: String;
begin
  N := Lowercase(Name);
  Result := (N = 'logs') or (N = 'log') or (N = 'cache') or (N = 'tmp')
    or (N = 'temp') or (N = 'node_modules') or (N = '.git');
end;

function CopyTreeRec(const Src, Dst: String): Integer;
var
  FindRec: TFindRec;
  Sub, Target: String;
begin
  Result := 0;
  if not ForceDirectories(Dst) then Exit;
  if not FindFirst(AddBackslash(Src) + '*', FindRec) then Exit;
  try
    repeat
      if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
      begin
        Sub := AddBackslash(Src) + FindRec.Name;
        Target := AddBackslash(Dst) + FindRec.Name;
        if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
        begin
          if not IsSkippedBackupDir(FindRec.Name) then
            Result := Result + CopyTreeRec(Sub, Target);
        end
        else
        begin
          if CopyFile(Sub, Target, False) then
            Result := Result + 1;
        end;
      end;
    until not FindNext(FindRec);
  finally
    FindClose(FindRec);
  end;
end;

procedure WriteBackupReadme();
var
  S: String;
begin
  S := 'DSH 会话记录与配置备份说明' + #13#10 +
       '生成时间: ' + GetDateTimeString('yyyy-mm-dd hh:nn:ss', '-', ':') + #13#10 + #13#10 +
       '一、这份备份是从哪里拷出来的' + #13#10 +
       '  1) 安装目录 runtime\dsh-home  ->  本文件夹下 runtime-dsh-home' + #13#10 +
       '     （会话记录 *.sqlite、账号与密钥配置 .credentials.yaml、记忆 memory 等）' + #13#10 +
       '  2) 安装目录 config.json  ->  本文件夹下 config.json' + #13#10 +
       '  3) 用户目录 %USERPROFILE%\.dsh、%APPDATA%\DSH、%LOCALAPPDATA%\DSH' + #13#10 +
       '     ->  本文件夹下 userprofile-dotdsh / appdata-DSH / localappdata-DSH' + #13#10 + #13#10 +
       '二、为什么要备份' + #13#10 +
       '  卸载会删除整个安装目录, 里面的会话记录与配置会一起消失, 不备份无法找回。' + #13#10 + #13#10 +
       '三、怎么长期保留' + #13#10 +
       '  把整个备份文件夹复制到别的磁盘、U 盘或网盘即可, 与 DSH 是否安装无关。' + #13#10 + #13#10 +
       '四、以后想恢复' + #13#10 +
       '  1) 重新安装 DSH;' + #13#10 +
       '  2) 关闭 DSH（开始菜单 -> 停止 DSH 服务）;' + #13#10 +
       '  3) 把 runtime-dsh-home 里的内容拷回 安装目录\runtime\dsh-home;' + #13#10 +
       '     config.json 拷回安装目录;  userprofile-dotdsh 里的内容拷回 %USERPROFILE%\.dsh;' + #13#10 +
       '  4) 重新启动 DSH 即可看到原来的会话与配置。' + #13#10 + #13#10 +
       '五、卸载时会怎么处理' + #13#10 +
       '  · 安装目录: 整个删除（含 runtime\dsh-home, 所以才需要这份备份）' + #13#10 +
       '  · 用户目录: 默认保留; 只有您在卸载前主动勾选「同时删除用户目录数据」才会清理' + #13#10;
  SaveStringToFile(AddBackslash(BackupTarget) + '备份说明.txt', S, False);
end;

function BackupUserData(): Boolean;
var
  AppDir, HomeDir: String;
  Count: Integer;
begin
  Result := False;
  Count := 0;
  AppDir := ExpandConstant('{app}');
  ForceDirectories(BackupTarget);

  HomeDir := AppDir + '\runtime\dsh-home';
  if DirExists(HomeDir) then
    Count := Count + CopyTreeRec(HomeDir, BackupTarget + '\runtime-dsh-home');

  if FileExists(AppDir + '\config.json') then
    if CopyFile(AppDir + '\config.json', BackupTarget + '\config.json', False) then
      Count := Count + 1;

  if DirExists(ExpandConstant('{%USERPROFILE}\.dsh')) then
    Count := Count + CopyTreeRec(ExpandConstant('{%USERPROFILE}\.dsh'), BackupTarget + '\userprofile-dotdsh');
  if DirExists(ExpandConstant('{userappdata}\DSH')) then
    Count := Count + CopyTreeRec(ExpandConstant('{userappdata}\DSH'), BackupTarget + '\appdata-DSH');
  if DirExists(ExpandConstant('{localappdata}\DSH')) then
    Count := Count + CopyTreeRec(ExpandConstant('{localappdata}\DSH'), BackupTarget + '\localappdata-DSH');

  WriteBackupReadme();
  Trace('备份完成, 文件数=' + IntToStr(Count) + ' 目标=' + BackupTarget);
  Result := True;
end;

{ 返回 True=继续卸载, False=取消卸载; 三个选项直接写回全局变量 }
function AskUninstallBackup(): Boolean;
var
  R: Integer;
  Body: String;
begin
  Result := True;
  BackupRequested := True;
  RemoveUserData := False;

  { 卸载期没有向导窗体, 自建窗体在卸载器里没有窗体资源可用
    (TSetupForm.Create 会报 Resource TSetupForm not found, 卸载器自带资源只有消息框),
    因此改用系统消息框把"存哪、会怎么删、备份到哪、以后怎么恢复"讲清楚。 }
  Body :=
    '卸载会删除整个安装目录，里面的会话记录与账号配置会一起消失，不备份就找不回来了。' + #13#10 +
    '下面先说清楚它们放在哪、卸载会怎么处理，再让您决定。' + #13#10#13#10 +
    '【会话记录与配置放在哪】' + #13#10 +
    '  · 安装目录（会随程序一起删除）：' + #13#10 +
    '      ' + ExpandConstant('{app}') + '\runtime\dsh-home' + #13#10 +
    '      里面有会话记录 *.sqlite、账号与密钥配置 .credentials.yaml、记忆 memory' + #13#10 +
    '  · 安装目录：' + ExpandConstant('{app}') + '\config.json' + #13#10 +
    '  · 用户目录（卸载默认不动）：' + #13#10 +
    '      ' + GetEnv('USERPROFILE') + '\.dsh' + #13#10 +
    '      ' + GetEnv('APPDATA') + '\DSH      ' + GetEnv('LOCALAPPDATA') + '\DSH' + #13#10#13#10 +
    '【备份会放到哪里】' + #13#10 +
    '  ' + BackupTarget + #13#10 +
    '  备份文件夹里附「备份说明.txt」，写明每样东西原来在哪、想长期保留该怎么存、' + #13#10 +
    '  以后重装怎么拷回去。想长期保留，把整个文件夹复制到别的磁盘、U 盘或网盘即可。' + #13#10#13#10 +
    '【现在怎么选】' + #13#10 +
    '  · 是（推荐）：先把上面的数据备份到上面的位置，再卸载。通常只要几秒到一分钟。' + #13#10 +
    '  · 否：不备份直接卸载，安装目录里的会话记录与配置会被删除且无法找回。' + #13#10 +
    '  · 取消：现在不卸载，退出后仍可从开始菜单重新打开卸载程序。' + #13#10#13#10 +
    '要现在先备份、再卸载吗？';

  R := MsgBox(Body, mbConfirmation, MB_YESNOCANCEL);
  if R = IDCANCEL then
  begin
    Trace('用户在卸载前说明中选择：取消卸载');
    Result := False;
    Exit;
  end;
  BackupRequested := (R = IDYES);

  { 用户目录是否一并清理单独问一次, 避免误删还能复用的登录与记忆 }
  if MsgBox('用户目录里的 DSH 数据是否一起删除？' + #13#10#13#10 +
            '  ' + GetEnv('USERPROFILE') + '\.dsh' + #13#10 +
            '  ' + GetEnv('APPDATA') + '\DSH' + #13#10 +
            '  ' + GetEnv('LOCALAPPDATA') + '\DSH' + #13#10#13#10 +
            '选「否」= 保留（推荐）：这些目录不动，重装后原来的登录与记忆还在。' + #13#10 +
            '选「是」= 一起删除：卸载完成后这些目录会被清空，无法恢复。',
            mbConfirmation, MB_YESNO) = IDYES then
    RemoveUserData := True;

  Trace('卸载选项: 备份=' + IntToStr(Ord(BackupRequested)) +
        ' 删除用户目录=' + IntToStr(Ord(RemoveUserData)));
end;

{ v19: 用户数据询问仍在卸载初始化阶段(卸载器主窗口还活着),
  但已从"一句是否删除"改为"路径 + 备份 + 卸载口径"的完整说明。 }
// ---------------------------------------------------------------------------
// v22 新增: 修正安装目录分裂 (C:\DSH 与 D:\dsh 双份安装)
// 老版本卸载注册项可能缺失, UsePreviousAppDir 找不到上次目录会退回默认 C:\DSH,
// 于是老用户机器上同时存在 C:\DSH 与 D:\dsh, 端口/进程互相抢占, 表现为
// "等待已运行的启动进程超时"。这里在向导初始化时探测既有安装目录并沿用。
// ---------------------------------------------------------------------------
function LooksLikeDSHInstall(const Dir: String): Boolean;
begin
  Result := (Dir <> '') and FileExists(Dir + '\DSH_Launcher.exe') and
    DirExists(Dir + '\runtime');
end;

function DetectLegacyDir(): String;
var
  S: String;
begin
  Result := '';
  if RegQueryStringValue(HKCU,
    'Software\Microsoft\Windows\CurrentVersion\Uninstall\{8F3A2C71-5D64-4C2B-9E11-A1B2C3D4E5F6}_is1',
    'InstallLocation', S) then
  begin
    S := RemoveBackslashUnlessRoot(S);
    if LooksLikeDSHInstall(S) then
    begin
      Result := S;
      Exit;
    end;
  end;
  if LooksLikeDSHInstall('C:\DSH') then
  begin
    Result := 'C:\DSH';
    Exit;
  end;
  if LooksLikeDSHInstall('D:\dsh') then
  begin
    Result := 'D:\dsh';
    Exit;
  end;
  if LooksLikeDSHInstall('D:\DSH') then
  begin
    Result := 'D:\DSH';
    Exit;
  end;
  if LooksLikeDSHInstall('E:\DSH') then
  begin
    Result := 'E:\DSH';
    Exit;
  end;
end;

procedure InitializeWizard();
var
  Legacy: String;
begin
  Legacy := DetectLegacyDir();
  if (Legacy <> '') and (CompareText(WizardForm.DirEdit.Text, 'C:\DSH') = 0) then
  begin
    WizardForm.DirEdit.Text := Legacy;
    SaveStringToFile(GetEnv('TEMP') + '\dsh-install-trace.log',
      GetDateTimeString('hh:nn:ss', #0, #0) + ' v22: 检测到既有安装目录, 沿用 ' + Legacy + #13#10, True);
  end;
end;

function InitializeUninstall(): Boolean;
begin
  Result := True;
  RemoveUserData := False;
  BackupRequested := False;
  BackupDone := False;
  BackupTarget := ExpandConstant('{userdocs}\DSH备份\DSH备份_' +
    GetDateTimeString('yyyymmdd-hhnnss', #0, #0));

  { 静默卸载(/VERYSILENT)无法交互: 默认先备份、保留用户目录, 保证数据不丢 }
  if IsSilentMode() then
  begin
    BackupRequested := True;
    Trace('静默卸载: 自动备份到 ' + BackupTarget);
    Exit;
  end;

  if not AskUninstallBackup() then
  begin
    Trace('用户在卸载说明中选择取消卸载');
    Result := False;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  // v10: 卸载一开始(删文件之前)就结束占用进程, 否则 node/python 锁着 runtime 里的文件,
  // 卸载器会报「文件正在使用」并让重启。
  if CurUninstallStep = usUninstall then
  begin
    KillRunningDSH();
    { v19 需求④: 服务停掉后再备份, 避免 sqlite 被占用导致备份不完整 }
    if BackupRequested then
    begin
      BackupDone := BackupUserData();
      if not IsSilentMode() then
      begin
        if BackupDone then
          MsgBox('已备份到：' + #13#10 + BackupTarget + #13#10#13#10 +
                 '备份文件夹里附有「备份说明.txt」，讲清楚怎么长期保留、以后怎么恢复。' + #13#10 +
                 '接下来会继续卸载程序文件。', mbInformation, MB_OK)
        else
          MsgBox('没有找到需要备份的会话记录或配置（可能还没用过），接下来继续卸载程序文件。',
                 mbInformation, MB_OK);
      end;
    end;
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    if RemoveUserData then
    begin
      DelTree(ExpandConstant('{userappdata}\DSH'), True, True, True);
      DelTree(ExpandConstant('{localappdata}\DSH'), True, True, True);
      DelTree(ExpandConstant('{%USERPROFILE}\.dsh'), True, True, True);
      Trace('已按用户勾选删除用户目录内的会话记录与配置');
    end
    else
      Trace('按用户选择保留用户目录内的会话记录与配置');

    { v5: 完成提示统一交给 Inno 原生框 (已在 [Messages] 中文化),
      避免 v4 的中文框 + 原生英文框连续两次弹窗 }
  end;
end;


