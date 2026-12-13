import AppKit

final class AppDelegate: NSObject, NSApplicationDelegate {

    var window: NSWindow!
    var statusLabel: NSTextField!
    var subLabel: NSTextField!
    var progress: NSProgressIndicator!
    var logView: NSTextView!
    var installBtn: NSButton!
    var startBtn: NSButton!
    var stopBtn: NSButton!
    var openDirBtn: NSButton!
    var securityBtn: NSButton!
    var clientBtn: NSButton!
    var hintLabel: NSTextField!
    private var busy = false
    /// 客户端窗口（懒加载，全局复用）
    private var client: DSHClientWindowController?

    // MARK: - 生命周期

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildUI()
        Installer.shared.logHandler = { [weak self] s in
            DispatchQueue.main.async { self?.appendLog(s) }
        }
        Installer.shared.phaseHandler = { [weak self] s in
            DispatchQueue.main.async { self?.statusLabel.stringValue = s }
        }
        ServiceRunner.shared.logHandler = { [weak self] s in
            DispatchQueue.main.async { self?.appendLog(s) }
        }
        appendLog("DSH 网页版安装器 v\(Cfg.appVersion)")
        appendLog("安装目录: \(Installer.shared.installRoot.path)")
        appendLog("数据目录: \(Installer.shared.dshHome.path)")
        if AppDelegate.runningFromInstallerVolume() {
            appendLog("提示: 当前是从 DMG 挂载卷直接运行，正在引导安装到「应用程序」。")
            DispatchQueue.main.async { [weak self] in
                self?.runFirstRunInstallGuide()
            }
        }
        refreshState()
        runMultiVersionGuard()
        if Installer.shared.isReady {
            statusLabel.stringValue = "运行时已就绪，可直接启动"
        } else {
            statusLabel.stringValue = "尚未安装，点击「安装 / 修复环境」开始"
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ notification: Notification) {
        // 2.2.7 起服务由 launchd 托管：退出安装器只断开关联，绝不停服务，
        // 避免关窗口后网页版转入「重新连接中」。
        ServiceRunner.shared.detach()
        appendLog("安装器已退出，后台服务继续由 launchd 托管运行")
    }

    // MARK: - 首次安装引导（2.2.10）
    // 目的：第一次装的用户不该先遇到 Gatekeeper 拦截。
    // 从 DMG 挂载卷启动时，直接给出「复制到 /Applications + 清隔离 + 重新打开」的一键通道。

    // 是否在只读安装卷（DMG）里运行。
    // 不能只看 /Volumes 前缀：卷可能挂到任意挂载点，只读属性才是可靠信号。
    static func runningFromInstallerVolume() -> Bool {
        let path = Bundle.main.bundlePath
        if path.hasPrefix("/Volumes/") { return true }
        let dir = URL(fileURLWithPath: path).deletingLastPathComponent()
        if let v = try? dir.resourceValues(forKeys: [.volumeIsReadOnlyKey]), v.volumeIsReadOnly == true {
            return true
        }
        return false
    }

    private func runFirstRunInstallGuide() {
        let src = Bundle.main.bundlePath
        let target = "/Applications/DSH.app"
        let ver = Cfg.appVersion

        let a = NSAlert()
        a.alertStyle = .informational
        a.messageText = "先装进「应用程序」，再打开"
        a.informativeText = """
        你现在是在磁盘映像（DMG）里直接运行 DSH \(ver)。

        磁盘映像是只读的临时盘：直接在这里运行，macOS 会拦你（弹「Apple 无法验证“DSH”」），而且推出映像后软件就没了。

        点「安装到应用程序」，自动做完三步：
        1. 把 DSH.app 复制到 /Applications
        2. 清除隔离属性（这一步就是 Gatekeeper 放行，以后双击就能开）
        3. 从 /Applications 重新打开
        """
        a.addButton(withTitle: "安装到应用程序")
        a.addButton(withTitle: "稍后，先试用")
        guard a.runModal() == .alertFirstButtonReturn else {
            appendLog("已选择稍后安装。注意：在磁盘映像里直接运行可能被 Gatekeeper 拦截。")
            return
        }

        let fm = FileManager.default

        // 目标已存在：替换属于覆盖操作，必须用户明确同意
        if fm.fileExists(atPath: target) {
            let oldVer = AppDelegate.bundleVersion(at: target) ?? "未知版本"
            let b = NSAlert()
            b.alertStyle = .warning
            b.messageText = "「应用程序」里已有 DSH.app（\(oldVer)）"
            b.informativeText = """
            继续会用 \(ver) 替换它，旧的那份移到废纸篓（随时可以恢复）。

            你的安装数据不受影响，都在 ~/Library/Application Support/DSH-Web 下。
            """
            b.addButton(withTitle: "替换")
            b.addButton(withTitle: "取消")
            guard b.runModal() == .alertFirstButtonReturn else {
                appendLog("已取消替换，未做任何改动。")
                return
            }
            if !quitRunningInstances(at: target) {
                alertError("请先退出正在运行的 DSH.app 再继续。\n\n退出后可以再打开当前窗口重试，或双击磁盘映像里的「0-首次安装-双击我.command」。")
                return
            }
            var trashed: NSURL?
            do {
                try fm.trashItem(at: URL(fileURLWithPath: target), resultingItemURL: &trashed)
            } catch {
                alertError("无法把旧的 DSH.app 移到废纸篓：\(error.localizedDescription)\n\n可以手动把它拖进废纸篓后重试。")
                return
            }
            appendLog("旧的 DSH.app（\(oldVer)）已移到废纸篓。")
        }

        appendLog("正在复制到 /Applications …")
        guard runTool("/usr/bin/ditto", [src, target]) else {
            alertError("复制失败。请改用磁盘映像里的「0-首次安装-双击我.command」，或手动把 DSH.app 拖进「应用程序」。")
            return
        }
        // 清除隔离属性；失败不中断，后面照样尝试打开（用户仍可走系统设置放行）
        _ = runTool("/usr/bin/xattr", ["-dr", "com.apple.quarantine", target])
        let left = quarantineCount(at: target)
        appendLog("已安装到 \(target)，剩余隔离条目: \(left)")

        NSWorkspace.shared.open(URL(fileURLWithPath: target))
        appendLog("已从「应用程序」重新启动，可以关掉这个窗口了。")
        NSApp.terminate(nil)
    }

    /// 退出正在从指定路径运行的 DSH 实例；返回 true 表示已无实例占用该路径
    private func quitRunningInstances(at path: String) -> Bool {
        let me = ProcessInfo.processInfo.processIdentifier
        let running = NSRunningApplication.runningApplications(withBundleIdentifier: "app.dsh.web.online")
            .filter { $0.bundleURL?.path == path && $0.processIdentifier != me }
        if running.isEmpty { return true }
        for app in running { app.terminate() }
        for _ in 0..<20 {
            if running.allSatisfy({ $0.isTerminated }) { return true }
            Thread.sleep(forTimeInterval: 0.15)
        }
        for app in running where !app.isTerminated { app.forceTerminate() }
        Thread.sleep(forTimeInterval: 0.3)
        return running.allSatisfy({ $0.isTerminated })
    }

    private func runTool(_ path: String, _ args: [String]) -> Bool {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = args
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        do { try p.run() } catch { return false }
        p.waitUntilExit()
        return p.terminationStatus == 0
    }

    private func quarantineCount(at path: String) -> Int {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/xattr")
        p.arguments = ["-lr", path]
        let pipe = Pipe()
        p.standardOutput = pipe
        try? p.run()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        let s = String(data: data, encoding: .utf8) ?? ""
        return s.split(separator: "\n").filter { $0.contains("com.apple.quarantine") }.count
    }

    private static func bundleVersion(at path: String) -> String? {
        guard let d = NSDictionary(contentsOfFile: path + "/Contents/Info.plist") else { return nil }
        return d["CFBundleShortVersionString"] as? String
    }

    private func alertError(_ text: String) {
        appendLog(text.replacingOccurrences(of: "\n", with: " "))
        let e = NSAlert()
        e.alertStyle = .warning
        e.messageText = "这一步没成功"
        e.informativeText = text
        e.addButton(withTitle: "好")
        e.runModal()
    }

    // MARK: - UI

    private func buildUI() {
        let rect = NSRect(x: 0, y: 0, width: 700, height: 640)
        window = NSWindow(contentRect: rect,
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "DSH 网页版 · macOS 在线安装器"
        window.center()
        window.minSize = NSSize(width: 660, height: 540)
        guard let content = window.contentView else { return }

        let title = NSTextField(labelWithString: "DSH 网页版")
        title.font = NSFont.systemFont(ofSize: 22, weight: .semibold)
        title.frame = NSRect(x: 24, y: 584, width: 400, height: 30)
        title.autoresizingMask = [.minYMargin]
        content.addSubview(title)

        subLabel = NSTextField(labelWithString: "精简在线安装 · 首次运行自动下载 Node / Python / DSH 本体与插件")
        subLabel.font = NSFont.systemFont(ofSize: 12)
        subLabel.textColor = .secondaryLabelColor
        subLabel.frame = NSRect(x: 24, y: 562, width: 640, height: 18)
        subLabel.autoresizingMask = [.minYMargin, .width]
        content.addSubview(subLabel)

        // 未签名/未公证包的首次打开引导（固定文案，不随状态变化）
        hintLabel = NSTextField(wrappingLabelWithString:
            "第一次装：把这个窗口里的 App 拖进「应用程序」（或双击映像里的「0-首次安装-双击我.command」），再双击打开，就不会被拦。"
            + "若已经弹了「Apple 无法验证“DSH”」且只有「完成」：点下方「隐私与安全性设置」→ 展开「安全性」底部的拦截信息 → 点「仍要打开」。"
            + "本包为 ad-hoc 签名、未经 Apple 公证，系统没有一键放行入口，这一次确认只能由你手动点。")
        hintLabel.font = NSFont.systemFont(ofSize: 11.5)
        hintLabel.textColor = .secondaryLabelColor
        hintLabel.isSelectable = true
        hintLabel.frame = NSRect(x: 24, y: 508, width: 652, height: 48)
        hintLabel.autoresizingMask = [.minYMargin, .width]
        content.addSubview(hintLabel)

        statusLabel = NSTextField(labelWithString: "准备就绪")
        statusLabel.font = NSFont.systemFont(ofSize: 13, weight: .medium)
        statusLabel.frame = NSRect(x: 24, y: 486, width: 640, height: 20)
        statusLabel.autoresizingMask = [.minYMargin, .width]
        content.addSubview(statusLabel)

        progress = NSProgressIndicator()
        progress.style = .bar
        progress.isIndeterminate = true
        progress.frame = NSRect(x: 24, y: 464, width: 652, height: 12)
        progress.autoresizingMask = [.minYMargin, .width]
        progress.isHidden = true
        content.addSubview(progress)

        let scroll = NSScrollView(frame: NSRect(x: 24, y: 68, width: 652, height: 388))
        scroll.autoresizingMask = [.width, .height]
        scroll.hasVerticalScroller = true
        scroll.borderType = .bezelBorder
        scroll.autohidesScrollers = true

        logView = NSTextView(frame: scroll.bounds)
        logView.isEditable = false
        logView.isSelectable = true
        logView.font = NSFont.monospacedSystemFont(ofSize: 11.5, weight: .regular)
        logView.textContainerInset = NSSize(width: 6, height: 6)
        logView.autoresizingMask = [.width]
        logView.isVerticallyResizable = true
        logView.isHorizontallyResizable = false
        logView.textContainer?.widthTracksTextView = true
        scroll.documentView = logView
        content.addSubview(scroll)

        installBtn = makeButton("安装 / 修复环境", x: 24, w: 120, action: #selector(doInstall))
        clientBtn = makeButton("启动客户端", x: 152, w: 100, action: #selector(doStartClient))
        clientBtn.toolTip = "在 App 自己的窗口里打开 DSH（不再跳到外部浏览器）"
        startBtn = makeButton("在浏览器打开", x: 260, w: 104, action: #selector(doStart))
        startBtn.toolTip = "启动服务并用系统默认浏览器打开网页版"
        stopBtn = makeButton("停止服务", x: 372, w: 76, action: #selector(doStop))
        openDirBtn = makeButton("打开安装目录", x: 456, w: 100, action: #selector(doOpenDir))
        securityBtn = makeButton("隐私与安全性", x: 564, w: 108, action: #selector(doOpenSecurity))
        securityBtn.toolTip = "打开 系统设置 › 隐私与安全性，用于放行被 Gatekeeper 拦截的未公证应用"
        content.addSubview(installBtn)
        content.addSubview(clientBtn)
        content.addSubview(startBtn)
        content.addSubview(stopBtn)
        content.addSubview(openDirBtn)
        content.addSubview(securityBtn)

        window.makeKeyAndOrderFront(nil)
    }

    private func makeButton(_ title: String, x: CGFloat, w: CGFloat, action: Selector) -> NSButton {
        let b = NSButton(title: title, target: self, action: action)
        b.bezelStyle = .rounded
        b.font = NSFont.systemFont(ofSize: 13)
        b.frame = NSRect(x: x, y: 20, width: w, height: 32)
        b.autoresizingMask = [.maxYMargin]
        return b
    }

    private func appendLog(_ s: String) {
        logView.string += (logView.string.isEmpty ? "" : "\n") + s
        logView.scrollToEndOfDocument(nil)
    }

    private func setBusy(_ b: Bool) {
        busy = b
        installBtn.isEnabled = !b
        startBtn.isEnabled = !b && Installer.shared.isReady
        clientBtn.isEnabled = !b && Installer.shared.isReady
        progress.isHidden = !b
        if b { progress.startAnimation(nil) } else { progress.stopAnimation(nil) }
    }

    private func refreshState() {
        let inst = Installer.shared
        startBtn.isEnabled = inst.isReady && !busy
        let plugins = inst.installedPluginNames.count
        subLabel.stringValue = "Node: \(inst.hasNode ? "✓" : "✗")   Python: \(inst.hasPython ? "✓" : "✗")   DSH: \(inst.hasDsh ? "✓" : "✗")   插件: \(plugins)/\(Cfg.allPluginNames.count)"
    }

    // MARK: - 动作

    @objc private func doInstall() {
        if busy { return }
        if let reason = Installer.shared.downgradeBlockReason() {
            showBlockedAlert(reason)
            return
        }
        if !confirmMultiVersionCleanup() {
            appendLog("已取消安装：请先关掉旧版 DSH 再重试")
            return
        }
        setBusy(true)
        statusLabel.stringValue = "开始安装…"
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                try Installer.shared.installAll()
                DispatchQueue.main.async {
                    self.setBusy(false)
                    self.refreshState()
                    self.statusLabel.stringValue = "安装完成，可以启动"
                    self.appendLog("")
                    self.appendLog("=== 安装完成，总占用 \(Installer.shared.totalSizeDescription) ===")
                }
            } catch {
                DispatchQueue.main.async {
                    self.setBusy(false)
                    self.refreshState()
                    self.statusLabel.stringValue = "安装失败"
                    self.appendLog("")
                    self.appendLog("!!! 安装失败: \(error.localizedDescription)")
                    let alert = NSAlert()
                    alert.messageText = "安装失败"
                    alert.informativeText = error.localizedDescription
                    alert.alertStyle = .warning
                    alert.runModal()
                }
            }
        }
    }

    /// 2.3.0：启动服务后在 App 内客户端窗口打开（网页端仍保留「在浏览器打开」按钮）
    @objc private func doStartClient() {
        if busy { return }
        if let reason = Installer.shared.downgradeBlockReason() {
            showBlockedAlert(reason)
            return
        }
        if !confirmMultiVersionCleanup() {
            appendLog("已取消启动：请先关掉旧版 DSH 再重试")
            return
        }
        setBusy(true)
        statusLabel.stringValue = "正在启动服务…"
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                if Installer.shared.isReady { Installer.shared.applyFrontendSelfHeal() }
                let url = try ServiceRunner.shared.start(timeout: 240)
                DispatchQueue.main.async {
                    self.setBusy(false)
                    self.statusLabel.stringValue = "服务运行中 · \(Cfg.host):\(Cfg.port)"
                    self.appendLog("已在客户端窗口打开: \(url.absoluteString)")
                    self.showClient(url: url)
                }
            } catch {
                DispatchQueue.main.async {
                    self.setBusy(false)
                    self.statusLabel.stringValue = "启动失败"
                    self.appendLog("!!! 启动失败: \(error.localizedDescription)")
                }
            }
        }
    }

    private func showClient(url: URL) {
        if client == nil {
            let c = DSHClientWindowController()
            c.onRequestShowInstaller = { [weak self] in
                self?.window.makeKeyAndOrderFront(nil)
                NSApp.activate(ignoringOtherApps: true)
            }
            client = c
        }
        client?.show(url: url)
    }

    @objc private func doStart() {
        if busy { return }
        if let reason = Installer.shared.downgradeBlockReason() {
            showBlockedAlert(reason)
            return
        }
        if !confirmMultiVersionCleanup() {
            appendLog("已取消启动：请先关掉旧版 DSH 再重试")
            return
        }
        setBusy(true)
        statusLabel.stringValue = "正在启动服务…"
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                // 老环境覆盖安装后可能没点「安装/修复」，启动前补打一次（幂等）
                if Installer.shared.isReady { Installer.shared.applyFrontendSelfHeal() }
                let url = try ServiceRunner.shared.start(timeout: 240)
                DispatchQueue.main.async {
                    self.setBusy(false)
                    self.statusLabel.stringValue = "服务运行中 · \(Cfg.host):\(Cfg.port)"
                    self.appendLog("已在浏览器打开: \(url.absoluteString)")
                    NSWorkspace.shared.open(url)
                }
            } catch {
                DispatchQueue.main.async {
                    self.setBusy(false)
                    self.statusLabel.stringValue = "启动失败"
                    self.appendLog("!!! 启动失败: \(error.localizedDescription)")
                }
            }
        }
    }

    @objc private func doStop() {
        ServiceRunner.shared.stop()
        statusLabel.stringValue = "服务已停止"
        appendLog("服务已停止（launchd 任务已卸载，再点「启动并打开网页」即可恢复）")
    }

    // MARK: - 多版本守卫

    /// 启动自检：旧版 App 撞上新环境直接锁死；有多份 App 就在日志里点名
    private func runMultiVersionGuard() {
        let inst = Installer.shared
        if let reason = inst.downgradeBlockReason() {
            appendLog("")
            appendLog("!!! " + reason)
            statusLabel.stringValue = "环境由更高版本安装，已锁定安装与启动"
            installBtn.isEnabled = false
            startBtn.isEnabled = false
            showBlockedAlert(reason)
            return
        }
        let dups = inst.duplicateApps()
        if !dups.isEmpty {
            appendLog("")
            appendLog("多版本检查：发现另外 \(dups.count) 份 DSH.app，两份并存很容易出现「一直显示未连接」：")
            for d in dups { appendLog("  - \(d.path)（v\(d.version)）") }
            appendLog("  建议只留「应用程序」里最新的一份，其余移到废纸篓。")
        }
        if inst.versionRelation == .upgrade, let old = inst.installedLauncherVersion() {
            appendLog("检测到旧版本环境（v\(old)），当前 App 为 v\(Cfg.appVersion)：点「安装 / 修复环境」会先收掉旧进程再原地升级。")
        }
    }

    private func showBlockedAlert(_ reason: String) {
        let alert = NSAlert()
        alert.messageText = "不要用旧版 App 操作新环境"
        alert.informativeText = reason
        alert.alertStyle = .critical
        alert.addButton(withTitle: "知道了")
        alert.runModal()
    }

    /// 安装 / 启动前体检：发现旧版本残留先问一句，用户同意才动进程
    private func confirmMultiVersionCleanup() -> Bool {
        let findings = Installer.shared.multiVersionFindings()
        guard !findings.isEmpty else { return true }
        let alert = NSAlert()
        alert.messageText = "发现旧版本残留，清理后继续？"
        alert.informativeText = findings.joined(separator: "\n")
            + "\n\n点「清理并继续」只会结束上面这些旧进程（不删除任何文件），然后继续当前操作。"
        alert.alertStyle = .warning
        alert.addButton(withTitle: "清理并继续")
        alert.addButton(withTitle: "取消")
        return alert.runModal() == .alertFirstButtonReturn
    }

    @objc private func doOpenDir() {
        let dir = Installer.shared.installRoot
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        NSWorkspace.shared.open(dir)
    }

    @objc private func doOpenSecurity() {
        let ok = SecurityGuide.openSecurityPane()
        if ok {
            statusLabel.stringValue = "已打开 系统设置 › 隐私与安全性"
            appendLog("已打开「系统设置 › 隐私与安全性」。若列表里有被拦截的 DSH 条目，点「仍要打开」；"
                      + "没有条目说明此包尚未触发登记，请回到 Finder 双击 DSH.app 触发一次后再回来看。")
        } else {
            statusLabel.stringValue = "无法自动打开系统设置"
            appendLog("!!! 无法自动跳转到隐私与安全性面板，请手动打开：系统设置 → 隐私与安全性 → 安全性。")
        }
    }
}

/// 未签名 / 未公证应用的 Gatekeeper 放行引导：把用户带到「隐私与安全性 › 安全性」。
/// macOS 13 起系统设置换成了新的 pane 标识，13 之前是 PreferencePane 旧标识，这里按新→旧顺序逐个尝试。
enum SecurityGuide {
    static let paneCandidates: [String] = [
        "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Security",
        "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension",
        "x-apple.systempreferences:com.apple.preference.security?Security",
        "x-apple.systempreferences:com.apple.preference.security"
    ]

    @discardableResult
    static func openSecurityPane() -> Bool {
        for s in paneCandidates {
            guard let url = URL(string: s) else { continue }
            if NSWorkspace.shared.open(url) { return true }
        }
        // 兜底：直接启动「系统设置」应用本体（Ventura 前后名字不同）
        let apps = ["/System/Applications/System Settings.app",
                    "/System/Applications/System Preferences.app",
                    "/Applications/System Preferences.app"]
        for p in apps where FileManager.default.fileExists(atPath: p) {
            if NSWorkspace.shared.open(URL(fileURLWithPath: p)) { return true }
        }
        return false
    }
}
