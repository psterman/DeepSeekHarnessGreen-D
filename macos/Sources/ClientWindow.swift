import AppKit
import WebKit

/// DSH 本地客户端窗口：用 WKWebView 承载 DSH 网页版，双击 App 即可进入，不依赖外部浏览器。
///
/// 关键设计：
/// 1. 只允许本机回环地址在 App 内导航，任何外部链接交给系统默认浏览器，避免客户端被外站顶掉；
/// 2. 实现 WKUIDelegate 的文件选择回调，否则插件里 `<input type="file">` 点了没反应；
/// 3. 非网页内容（zip/html 导出等）走下载，存到「下载」目录并自动去重；
/// 4. `WKWebsiteDataStore.default()` 是磁盘持久化的，登录态与本地存储在重启后保留。
final class DSHClientWindowController: NSObject, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate {

    private var window: NSWindow!
    private var webView: WKWebView!
    private var urlLabel: NSTextField!
    private var spinner: NSProgressIndicator!
    private var backBtn: NSButton!
    private var forwardBtn: NSButton!
    private var reloadBtn: NSButton!
    private var currentURL: URL?

    /// 点「安装器」按钮时回到主窗口
    var onRequestShowInstaller: (() -> Void)?

    private let allowedHosts: Set<String> = ["127.0.0.1", "localhost", "::1"]

    // MARK: - 对外

    func show(url: URL) {
        if window == nil { buildWindow() }
        if currentURL?.absoluteString != url.absoluteString {
            load(url)
        }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func reloadCurrent() {
        if let u = webView.url { webView.load(URLRequest(url: u)) } else { webView.reload() }
    }

    // MARK: - 构建窗口

    private func buildWindow() {
        let rect = NSRect(x: 0, y: 0, width: 1180, height: 820)
        window = NSWindow(contentRect: rect,
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "DSH"
        window.minSize = NSSize(width: 760, height: 480)
        window.delegate = self
        window.setFrameAutosaveName("DSHClientWindow")
        window.center()

        guard let content = window.contentView else { return }

        let barH: CGFloat = 40
        let w = content.frame.width

        // 工具栏
        backBtn = toolButton("‹", x: 12, w: 30, action: #selector(goBack))
        backBtn.toolTip = "后退"
        forwardBtn = toolButton("›", x: 46, w: 30, action: #selector(goForward))
        forwardBtn.toolTip = "前进"
        reloadBtn = toolButton("刷新", x: 80, w: 52, action: #selector(doReload))
        reloadBtn.toolTip = "重新加载当前页面"

        urlLabel = NSTextField(labelWithString: "")
        urlLabel.font = NSFont.systemFont(ofSize: 11)
        urlLabel.textColor = .secondaryLabelColor
        urlLabel.lineBreakMode = .byTruncatingMiddle
        urlLabel.frame = NSRect(x: 140, y: 11, width: w - 140 - 330, height: 18)
        urlLabel.autoresizingMask = [.width]

        spinner = NSProgressIndicator()
        spinner.style = .spinning
        spinner.controlSize = .small
        spinner.frame = NSRect(x: 118, y: 12, width: 16, height: 16)
        spinner.isDisplayedWhenStopped = false

        let browserBtn = toolButton("用浏览器打开", x: w - 314, w: 124, action: #selector(openInBrowser))
        browserBtn.autoresizingMask = [.minXMargin]
        browserBtn.toolTip = "改用系统默认浏览器打开当前地址"
        let copyBtn = toolButton("复制地址", x: w - 186, w: 84, action: #selector(copyURL))
        copyBtn.autoresizingMask = [.minXMargin]
        let installerBtn = toolButton("安装器", x: w - 98, w: 86, action: #selector(showInstaller))
        installerBtn.autoresizingMask = [.minXMargin]
        installerBtn.toolTip = "显示安装/修复窗口"

        for v in [backBtn!, forwardBtn!, reloadBtn!, urlLabel!, spinner!, browserBtn, copyBtn, installerBtn] {
            v.frame.origin.y = (barH - v.frame.height) / 2
        }
        for v in [backBtn!, forwardBtn!, reloadBtn!, urlLabel!, spinner!, browserBtn, copyBtn, installerBtn] as [NSView] {
            content.addSubview(v)
        }

        // 分隔线
        let sep = NSBox(frame: NSRect(x: 0, y: barH - 1, width: w, height: 1))
        sep.boxType = .separator
        sep.autoresizingMask = [.width, .minYMargin]
        content.addSubview(sep)

        // WebView
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        config.preferences.javaScriptCanOpenWindowsAutomatically = true
        let wv = WKWebView(frame: NSRect(x: 0, y: 0, width: w, height: content.frame.height - barH),
                           configuration: config)
        wv.autoresizingMask = [.width, .height]
        wv.navigationDelegate = self
        wv.uiDelegate = self
        wv.allowsBackForwardNavigationGestures = true
        wv.allowsMagnification = true
        webView = wv
        content.addSubview(wv)

        window.makeKeyAndOrderFront(nil)
    }

    private func toolButton(_ title: String, x: CGFloat, w: CGFloat, action: Selector) -> NSButton {
        let b = NSButton(title: title, target: self, action: action)
        b.bezelStyle = .rounded
        b.font = NSFont.systemFont(ofSize: 12)
        b.frame = NSRect(x: x, y: 8, width: w, height: 24)
        return b
    }

    // MARK: - 导航

    private func load(_ url: URL) {
        currentURL = url
        webView.load(URLRequest(url: url))
        updateChrome()
    }

    private func isInternal(_ url: URL) -> Bool {
        guard let host = url.host else { return false }
        return allowedHosts.contains(host)
    }

    private func updateChrome() {
        backBtn.isEnabled = webView.canGoBack
        forwardBtn.isEnabled = webView.canGoForward
        urlLabel.stringValue = webView.url?.absoluteString ?? currentURL?.absoluteString ?? ""
        window.title = "DSH"
    }

    @objc private func goBack() { if webView.canGoBack { webView.goBack() } }
    @objc private func goForward() { if webView.canGoForward { webView.goForward() } }
    @objc private func doReload() { reloadCurrent() }

    @objc private func openInBrowser() {
        guard let u = webView.url ?? currentURL else { return }
        NSWorkspace.shared.open(u)
    }

    @objc private func copyURL() {
        guard let u = webView.url ?? currentURL else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(u.absoluteString, forType: .string)
    }

    @objc private func showInstaller() { onRequestShowInstaller?() }

    // MARK: - WKNavigationDelegate

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        spinner.startAnimation(nil)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        spinner.stopAnimation(nil)
        updateChrome()
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        spinner.stopAnimation(nil)
        updateChrome()
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        spinner.stopAnimation(nil)
        updateChrome()
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else { decisionHandler(.allow); return }
        let scheme = url.scheme?.lowercased() ?? ""
        if scheme == "http" || scheme == "https" {
            if isInternal(url) {
                decisionHandler(.allow)
            } else {
                NSWorkspace.shared.open(url)
                decisionHandler(.cancel)
            }
            return
        }
        if scheme == "about" || scheme == "blob" || scheme == "data" || scheme == "file" {
            decisionHandler(.allow)
            return
        }
        // mailto:、tel: 等交给系统
        NSWorkspace.shared.open(url)
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if navigationResponse.canShowMIMEType {
            decisionHandler(.allow)
        } else {
            if #available(macOS 11.3, *) {
                decisionHandler(.download)
            } else {
                if let u = navigationResponse.response.url { NSWorkspace.shared.open(u) }
                decisionHandler(.cancel)
            }
        }
    }

    @available(macOS 11.3, *)
    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    @available(macOS 11.3, *)
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    // MARK: - WKUIDelegate

    /// 文件选择：插件上传、导入等场景必须实现，否则点按钮无反应
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { resp in
            if resp == .OK { completionHandler(panel.urls) } else { completionHandler(nil) }
        }
    }

    /// target=_blank / window.open：外链直接丢给浏览器
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url {
            if isInternal(url) {
                webView.load(URLRequest(url: url))
            } else {
                NSWorkspace.shared.open(url)
            }
        }
        return nil
    }

    /// JS confirm / alert 也能正常显示
    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "好")
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "好")
        alert.addButton(withTitle: "取消")
        alert.beginSheetModal(for: window) { resp in completionHandler(resp == .alertFirstButtonReturn) }
    }

    // MARK: - 窗口

    func windowWillClose(_ notification: Notification) {
        // 只关窗口，不退出 App：安装器窗口仍可用，服务继续运行
    }
}

// MARK: - 下载

@available(macOS 11.3, *)
extension DSHClientWindowController: WKDownloadDelegate {
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let fm = FileManager.default
        guard let dir = fm.urls(for: .downloadsDirectory, in: .userDomainMask).first else {
            completionHandler(nil); return
        }
        var name = suggestedFilename.isEmpty ? "DSH-下载" : suggestedFilename
        var dest = dir.appendingPathComponent(name)
        var i = 2
        while fm.fileExists(atPath: dest.path) {
            let base = (name as NSString).deletingPathExtension
            let ext = (name as NSString).pathExtension
            let oname = ext.isEmpty ? "\(base) \(i)" : "\(base) \(i).\(ext)"
            dest = dir.appendingPathComponent(oname)
            i += 1
        }
        name = dest.lastPathComponent
        completionHandler(dest)
    }

    func downloadDidFinish(_ download: WKDownload) {
        NSSound(named: "Glass")?.play()
    }
}
