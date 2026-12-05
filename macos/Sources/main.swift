import AppKit

// 无界面模式：便于自动化验证安装链路（DSH_INSTALL_ROOT / HOME 可覆盖测试目录）
let args = CommandLine.arguments
if args.contains("--cli-install") {
    Installer.shared.logHandler = { print($0); fflush(stdout) }
    Installer.shared.phaseHandler = { print("▸ " + $0); fflush(stdout) }
    do {
        try Installer.shared.installAll()
        print("INSTALL_OK")
        exit(0)
    } catch {
        print("INSTALL_FAIL: \(error.localizedDescription)")
        exit(1)
    }
}

if args.contains("--cli-start") {
    Installer.shared.logHandler = { print($0); fflush(stdout) }
    ServiceRunner.shared.logHandler = { print($0); fflush(stdout) }
    do {
        let url = try ServiceRunner.shared.start(timeout: 240)
        print("URL: \(url.absoluteString)")
        fflush(stdout)
        RunLoop.current.run(until: Date().addingTimeInterval(600))
        ServiceRunner.shared.stop()
        exit(0)
    } catch {
        print("START_FAIL: \(error.localizedDescription)")
        ServiceRunner.shared.stop()
        exit(1)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.activate(ignoringOtherApps: true)
app.run()
