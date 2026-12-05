import Foundation

// MARK: - 常量配置

enum Cfg {
    static let nodeVersion = "24.22.3"
    static let pyVersion   = "3.10.20"
    static let pyRelease   = "20260807"
    static let dshPkg      = "@deepseek-ai/dsh"
    static let port        = 3080
    static let host        = "127.0.0.1"
    static let appVersion  = "2.2.10"

    /// 本体内部包（@deepseek-ai/*）健康下限：官方 rc.5 实测约 340 个，
    /// 低于此值说明依赖被 npm 依赖收敛清掉过，必须重装本体。
    static let minInternalPackages = 40

    /// 市场插件安装源，按顺序尝试（官方源 → 国内镜像）
    static let registries = ["https://registry.npmjs.org", "https://registry.npmmirror.com"]
    static func registryLabel(_ registry: String) -> String {
        registry.contains("npmmirror") ? "国内镜像" : "官方源"
    }

    /// Green-D（D 版兄弟）仓库自带的 13 个插件，源码离线随包分发，不走 npm
    /// （其中 dsh-d-brand / dsh-sidebar-lite / dsh-sidebar-extend / dsh-lan-visibility
    ///   在 npm 上不存在，只能离线复制）
    static let repoPlugins: [String] = [
        "dsh-archive-purge",
        "dsh-d-brand",
        "dsh-file-browser",
        "dsh-lan-visibility",
        "dsh-memory",
        "dsh-ollama",
        "dsh-rules",
        "dsh-session-import",
        "dsh-session-rewind",
        "dsh-sidebar-extend",
        "dsh-sidebar-lite",
        "dsh-skill-center",
        "dsh-usage-stats"
    ]

    /// 需要联网安装的市场插件（包名, 版本）
    static let npmPlugins: [(name: String, version: String)] = [
        ("@nanmicoder/dsh-agent-teams", "latest"),
        ("dsh-pocket",                  "latest"),
        ("dshmarket",                   "latest"),
        ("dsh-our-free-model",          "2.1.0"),
        // Green-D presets.json 中 enabled=true 的预置插件
        ("dsh-vision-router",           "3.5.0"),
        ("dsh-context",                 "0.90.1"),
        ("dsh-whale-widget",            "0.4.2"),
        ("dsh-free-search",             "0.9.96"),
        ("dsh-rewind",                  "0.11.12"),
        ("@xmanrui/dsh-im",             "5.11.0"),
        ("dsh-answer-me-with-html",     "0.5.0"),
        // presets.json 中 enabled=false，随包装上但默认停用
        ("dsh-better-sidebar",          "0.33.0"),
        ("dsh-plugin-hub",              "0.2.6")
    ]

    /// 与 Green-D presets.json 的 enabled=false 对齐：装好但不激活
    static let optionalPlugins: [String] = [
        "dsh-better-sidebar",
        "dsh-plugin-hub"
    ]

    /// Green-D 仓库自带的 2 个技能，离线随包分发到 ~/.dsh/skills
    static let repoSkills: [String] = [
        "dsh-deploy-maintain",
        "website-skill"
    ]

    static var allPluginNames: [String] {
        repoPlugins + npmPlugins.map { $0.name }
    }
}

enum InstallError: LocalizedError {
    case msg(String)
    var errorDescription: String? {
        switch self { case .msg(let m): return m }
    }
}

func elog(_ s: String) {
    Installer.shared.logHandler?(s)
}

// MARK: - 安装器

final class Installer {
    static let shared = Installer()

    private let fm = FileManager.default
    var logHandler: ((String) -> Void)?
    var phaseHandler: ((String) -> Void)?
    private init() {}

    // ---------- 架构 ----------
    var isAppleSilicon: Bool {
        var uts = utsname()
        uname(&uts)
        let machine = withUnsafePointer(to: &uts.machine) { ptr in
            ptr.withMemoryRebound(to: CChar.self, capacity: 256) { String(cString: $0) }
        }
        return machine == "arm64"
    }

    var nodeArchiveTarget: String { isAppleSilicon ? "darwin-arm64" : "darwin-x64" }
    var pyArchiveTarget: String { isAppleSilicon ? "aarch64-apple-darwin" : "x86_64-apple-darwin" }

    // ---------- 路径 ----------
    var installRoot: URL {
        if let custom = ProcessInfo.processInfo.environment["DSH_INSTALL_ROOT"], !custom.isEmpty {
            return URL(fileURLWithPath: (custom as NSString).expandingTildeInPath)
        }
        let base = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
        return base.appendingPathComponent("DSH")
    }
    var runtimeDir: URL { installRoot.appendingPathComponent("runtime") }
    var nodeDir: URL    { runtimeDir.appendingPathComponent("node") }
    var pyDir: URL      { runtimeDir.appendingPathComponent("python") }
    var dshDir: URL     { runtimeDir.appendingPathComponent("dsh") }
    var logsDir: URL    { installRoot.appendingPathComponent("logs") }
    var tempDir: URL    { installRoot.appendingPathComponent("tmp") }
    var configFile: URL { installRoot.appendingPathComponent("config.json") }

    var nodeBin: URL { nodeDir.appendingPathComponent("bin/node") }
    var npmBin: URL  { nodeDir.appendingPathComponent("bin/npm") }
    var dshEntry: URL { dshDir.appendingPathComponent("node_modules/@deepseek-ai/dsh/lib/bin.js") }

    var dshHome: URL {
        let home = ProcessInfo.processInfo.environment["HOME"] ?? NSHomeDirectory()
        return URL(fileURLWithPath: home).appendingPathComponent(".dsh")
    }
    var profileDir: URL { dshHome.appendingPathComponent("profiles/web") }

    // ---------- 状态判断 ----------
    /// 本体内部包目录
    var dshScopedDir: URL { dshDir.appendingPathComponent("node_modules/@deepseek-ai") }
    /// 本体内部包数量：低于 Cfg.minInternalPackages 视为依赖残缺
    var internalPackageCount: Int {
        guard let items = try? fm.contentsOfDirectory(atPath: dshScopedDir.path) else { return 0 }
        return items.filter { !$0.hasPrefix(".") }.count
    }
    /// 是否是符号链接。注意不能用 fileExists(atPath:isDirectory:)：它会跟随链接，
    /// 把「指向目录的软链」判成真目录，正是 2.2.3 摘链失效、本体被 npm 清空的根因。
    func isSymbolicLink(_ url: URL) -> Bool {
        (try? fm.destinationOfSymbolicLink(atPath: url.path)) != nil
    }
    var hasNode: Bool { fm.isExecutableFile(atPath: nodeBin.path) }
    var hasPython: Bool { fm.isExecutableFile(atPath: pyDir.appendingPathComponent("bin/python3").path) }
    var hasDsh: Bool { fm.fileExists(atPath: dshEntry.path) }
    var isReady: Bool { hasNode && hasDsh }

    var installedPluginNames: [String] {
        Cfg.allPluginNames.filter {
            fm.fileExists(atPath: profileDir.appendingPathComponent("node_modules/\($0)").path)
        }
    }

    /// 随 .app 分发的离线资源（13 个仓库插件 + 2 个技能）
    private var bundledPluginsDir: URL? {
        guard let r = Bundle.main.resourceURL else { return nil }
        let d = r.appendingPathComponent("plugins")
        return fm.fileExists(atPath: d.path) ? d : nil
    }
    private var bundledSkillsDir: URL? {
        guard let r = Bundle.main.resourceURL else { return nil }
        let d = r.appendingPathComponent("skills")
        return fm.fileExists(atPath: d.path) ? d : nil
    }
    var skillsDir: URL { dshHome.appendingPathComponent("skills") }

    // ---------- 日志 ----------
    private func log(_ s: String) {
        logHandler?(s)
    }
    private func phase(_ s: String) {
        phaseHandler?(s)
        logHandler?("▸ " + s)
    }

    // ---------- 进程执行 ----------
    @discardableResult
    private func run(_ exe: String, _ args: [String], cwd: URL? = nil, extraEnv: [String: String]? = nil) throws -> (Int32, String) {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: exe)
        p.arguments = args
        if let cwd = cwd { p.currentDirectoryURL = cwd }
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = nodeDir.appendingPathComponent("bin").path + ":" + (env["PATH"] ?? "/usr/bin:/bin")
        if let extraEnv = extraEnv { for (k, v) in extraEnv { env[k] = v } }
        p.environment = env
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        try p.run()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        let out = String(data: data, encoding: .utf8) ?? ""
        return (p.terminationStatus, out)
    }

    // ---------- 下载 ----------
    private func download(_ urlString: String, to dest: URL) throws {
        guard let url = URL(string: urlString) else { throw InstallError.msg("URL 非法: \(urlString)") }
        log("    下载 \(url.host ?? "") …")
        var req = URLRequest(url: url)
        req.timeoutInterval = 120
        req.setValue("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", forHTTPHeaderField: "User-Agent")

        let sem = DispatchSemaphore(value: 0)
        var failure: Error?
        let task = URLSession.shared.downloadTask(with: req) { tmp, resp, err in
            defer { sem.signal() }
            if let err = err { failure = err; return }
            if let http = resp as? HTTPURLResponse, http.statusCode >= 400 {
                failure = InstallError.msg("HTTP \(http.statusCode)")
                return
            }
            guard let tmp = tmp else { failure = InstallError.msg("下载结果为空"); return }
            do {
                try? FileManager.default.removeItem(at: dest)
                try FileManager.default.moveItem(at: tmp, to: dest)
            } catch { failure = error }
        }
        task.resume()
        sem.wait()
        if let failure = failure { throw failure }
        let attrs = try? fm.attributesOfItem(atPath: dest.path)
        let size = (attrs?[.size] as? Int64) ?? 0
        log("    完成 \(String(format: "%.1f", Double(size) / 1048576)) MB")
    }

    /// 官方源失败自动回落国内镜像
    private func downloadWithFallback(_ candidates: [String], to dest: URL) throws {
        var lastError: Error?
        for (idx, url) in candidates.enumerated() {
            do {
                try download(url, to: dest)
                return
            } catch {
                lastError = error
                let label = idx == 0 ? "官方源" : "备用源"
                log("    \(label)失败: \(error.localizedDescription)")
            }
        }
        throw lastError ?? InstallError.msg("下载失败")
    }

    // ---------- 解压 ----------
    private func untar(_ archive: URL, into dir: URL) throws {
        let (code, out) = try run("/usr/bin/tar", ["-xzf", archive.path, "-C", dir.path])
        if code != 0 { throw InstallError.msg("解压失败: \(out.suffix(300))") }
    }

    private func extract(_ archive: URL, innerDirName: String, target: URL) throws {
        let work = tempDir.appendingPathComponent("x-\(UUID().uuidString)")
        try fm.createDirectory(at: work, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: work) }
        try untar(archive, into: work)
        let src = work.appendingPathComponent(innerDirName)
        guard fm.fileExists(atPath: src.path) else {
            throw InstallError.msg("压缩包结构异常，未找到 \(innerDirName)")
        }
        try? fm.removeItem(at: target)
        try fm.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
        try fm.moveItem(at: src, to: target)
    }

    // ---------- 安装步骤 ----------
    func installNode() throws {
        if hasNode {
            log("Node 已存在，跳过")
            return
        }
        phase("安装 Node.js \(Cfg.nodeVersion)")
        let fn = "node-v\(Cfg.nodeVersion)-\(nodeArchiveTarget).tar.gz"
        let archive = tempDir.appendingPathComponent(fn)
        try downloadWithFallback([
            "https://nodejs.org/dist/v\(Cfg.nodeVersion)/\(fn)",
            "https://registry.npmmirror.com/-/binary/node/v\(Cfg.nodeVersion)/\(fn)"
        ], to: archive)
        phase("解压 Node.js")
        try extract(archive, innerDirName: "node-v\(Cfg.nodeVersion)-\(nodeArchiveTarget)", target: nodeDir)
        try? fm.removeItem(at: archive)
        guard hasNode else { throw InstallError.msg("Node 可执行文件缺失") }
        let (code, out) = try run(nodeBin.path, ["--version"])
        guard code == 0 else { throw InstallError.msg("Node 无法运行: \(out)") }
        log("Node 就绪: \(out.trimmingCharacters(in: .whitespacesAndNewlines))")
    }

    func installPython() throws {
        if hasPython {
            log("Python 已存在，跳过")
            return
        }
        phase("安装 Python \(Cfg.pyVersion)")
        let fn = "cpython-\(Cfg.pyVersion)+\(Cfg.pyRelease)-\(pyArchiveTarget)-install_only.tar.gz"
        let archive = tempDir.appendingPathComponent(fn)
        try downloadWithFallback([
            "https://github.com/astral-sh/python-build-standalone/releases/download/\(Cfg.pyRelease)/\(fn)",
            "https://registry.npmmirror.com/-/binary/python-build-standalone/\(Cfg.pyRelease)/\(fn)"
        ], to: archive)
        phase("解压 Python")
        try extract(archive, innerDirName: "python", target: pyDir)
        try? fm.removeItem(at: archive)
        let bin = pyDir.appendingPathComponent("bin/python3")
        guard fm.isExecutableFile(atPath: bin.path) else { throw InstallError.msg("Python 可执行文件缺失") }
        let (code, out) = try run(bin.path, ["--version"])
        if code != 0 { log("Python 自检异常: \(out)") } else { log("Python 就绪: \(out.trimmingCharacters(in: .whitespacesAndNewlines))") }
    }

    func installDsh(force: Bool = false) throws {
        if !force && hasDsh {
            log("dsh 本体已存在，跳过")
            return
        }
        phase("安装 DSH 本体（npm）")
        try fm.createDirectory(at: dshDir, withIntermediateDirectories: true)
        let pkg = dshDir.appendingPathComponent("package.json")
        if !fm.fileExists(atPath: pkg.path) {
            let content = "{\n  \"name\": \"dsh-runtime\",\n  \"private\": true\n}\n"
            try content.write(to: pkg, atomically: true, encoding: .utf8)
        }
        var lastOut = ""
        for registry in ["https://registry.npmjs.org", "https://registry.npmmirror.com"] {
            let (code, out) = try run(npmBin.path, [
                "install", Cfg.dshPkg, "--prefix", dshDir.path,
                "--registry", registry, "--no-audit", "--no-fund", "--loglevel=error"
            ])
            lastOut = out
            if code == 0 && hasDsh {
                log("DSH 本体就绪（\(registry.contains("npmmirror") ? "国内镜像" : "官方源")）")
                return
            }
            log("    源 \(registry) 安装失败，尝试下一个")
        }
        throw InstallError.msg("DSH 本体安装失败: \(lastOut.suffix(400))")
    }

    /// 联网安装市场插件：agent-teams / pocket / dshmarket / our-free-model
    private func installNpmPlugins() throws {
        try fm.createDirectory(at: profileDir, withIntermediateDirectories: true)
        let pkg = profileDir.appendingPathComponent("package.json")
        var json: [String: Any] = [
            "name": "dsh-profile-web",
            "private": true,
            "dependencies": [String: Any](),
            "dsh": ["profile": ["bundles": ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-web-app"]]]
        ]
        if let data = try? Data(contentsOf: pkg),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            json = obj
        }
        // 安装阶段先剔除本地/远端源依赖（file:/link:/git/http 等）：这类条目只要有一条解析
        // 失败，整批 npm install 就会崩掉，实测报错正是
        // ENOENT: .../~/.npm/_cacache/tmp/git-cloneXXXX/package.json。
        var installDeps: [String: Any] = [:]
        var deferredDeps: [String: Any] = [:]
        for (k, v) in ((json["dependencies"] as? [String: Any]) ?? [:]) {
            let spec = ((v as? String) ?? "").lowercased()
            if spec.hasPrefix("file:") || spec.hasPrefix("link:") || spec.hasPrefix("workspace:")
                || spec.hasPrefix("git") || spec.hasPrefix("http:") || spec.hasPrefix("https:")
                || spec.contains("github.com") {
                deferredDeps[k] = v
            } else {
                installDeps[k] = v
            }
        }
        for p in Cfg.npmPlugins { installDeps[p.name] = p.version }
        try writeProfilePackageJSON(withDeps(installDeps, in: json), to: pkg)

        let missing = Cfg.npmPlugins.filter { !isPluginInstalled($0.name) }
        if missing.isEmpty {
            try commitProfileDependencies(json: json, installDeps: installDeps, deferredDeps: deferredDeps)
            log("市场插件均已就绪，跳过")
            return
        }
        phase("安装市场插件（\(missing.count) 个）")
        detachInternalLink()
        sanitizeNpmState()
        let nodeVer = ((try? run(nodeBin.path, ["-v"]))?.1 ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let gitVer = ((try? run("/usr/bin/git", ["--version"]))?.1 ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        log("npm 环境: node \(nodeVer.isEmpty ? "?" : nodeVer) · \(gitVer.isEmpty ? "git 缺失" : gitVer)")

        var lastOut = ""
        // 第一轮：整批安装，网络正常时最快
        for registry in Cfg.registries {
            let (code, out) = try run(npmBin.path, [
                "install", "--no-audit", "--no-fund", "--loglevel=error",
                "--legacy-peer-deps", "--registry", registry
            ], cwd: profileDir)
            lastOut = out
            if code == 0 { log("整批安装完成（\(Cfg.registryLabel(registry))）"); break }
            log("    \(Cfg.registryLabel(registry))整批安装失败，换源重试")
        }

        // 第二轮：逐包补装，单包失败不再拖垮其它包
        let remain = Cfg.npmPlugins.filter { !isPluginInstalled($0.name) }
        if !remain.isEmpty {
            log("逐包补装 \(remain.count) 个（单包隔离，互不影响）…")
            for p in remain {
                var installed = false
                for registry in Cfg.registries {
                    // 只声明「已装好的插件 + 当前这一个」，避免没装成的条目再次拖垮整批
                    var one: [String: Any] = [:]
                    for (k, v) in installDeps {
                        let isMarket = Cfg.npmPlugins.contains { $0.name == k }
                        if !isMarket || isPluginInstalled(k) { one[k] = v }
                    }
                    one[p.name] = p.version
                    try? writeProfilePackageJSON(withDeps(one, in: json), to: pkg)
                    let (_, out) = try run(npmBin.path, [
                        "install", "\(p.name)@\(p.version)",
                        "--no-audit", "--no-fund", "--loglevel=error",
                        "--legacy-peer-deps", "--registry", registry
                    ], cwd: profileDir)
                    lastOut = out
                    if isPluginInstalled(p.name) {
                        log("    \(p.name) 已装上（\(Cfg.registryLabel(registry))）")
                        installed = true
                        break
                    }
                    log("    \(p.name) 在\(Cfg.registryLabel(registry))失败，清理缓存换源")
                    sanitizeNpmState()
                }
                if !installed { log("    \(p.name) 仍然失败") }
            }
        }

        // 收尾：只把真正装上的市场插件写进 dependencies，装不上的不再挂着拖启动
        try commitProfileDependencies(json: json, installDeps: installDeps, deferredDeps: deferredDeps)
        let wanted = Set(Cfg.npmPlugins.map { $0.name })
        let ok = installedPluginNames.filter { wanted.contains($0) }
        log("市场插件已就绪 \(ok.count)/\(wanted.count): \(ok.joined(separator: ", "))")
        let stillMissing = wanted.subtracting(ok)
        if !stillMissing.isEmpty {
            log("!!! 市场插件安装失败: \(stillMissing.sorted().joined(separator: ", "))")
            log("!!! npm 输出: \(String(lastOut.suffix(300)))")
        }
    }

    private func isPluginInstalled(_ name: String) -> Bool {
        fm.fileExists(atPath: profileDir.appendingPathComponent("node_modules/\(name)").path)
    }

    private func withDeps(_ deps: [String: Any], in json: [String: Any]) -> [String: Any] {
        var out = json
        out["dependencies"] = deps
        return out
    }

    private func writeProfilePackageJSON(_ json: [String: Any], to url: URL) throws {
        let data = try JSONSerialization.data(withJSONObject: json, options: [.prettyPrinted, .sortedKeys])
        try data.write(to: url, options: .atomic)
    }

    /// 写回「第三方 registry 依赖 + 真正装上的市场插件 + 之前推迟的本地源依赖」
    private func commitProfileDependencies(json: [String: Any], installDeps: [String: Any], deferredDeps: [String: Any]) throws {
        let pkg = profileDir.appendingPathComponent("package.json")
        var final: [String: Any] = [:]
        for (k, v) in installDeps where !Cfg.npmPlugins.contains(where: { $0.name == k }) { final[k] = v }
        for (k, v) in deferredDeps { final[k] = v }
        for p in Cfg.npmPlugins where isPluginInstalled(p.name) { final[p.name] = p.version }
        try writeProfilePackageJSON(withDeps(final, in: json), to: pkg)
    }

    /// 目标机 npm 缓存里残留的半截 git 克隆目录，会让每次 install 都报
    /// ENOENT: .../_cacache/tmp/git-cloneXXXX/package.json，必须清掉才能重装成功；
    /// 顺手把可能记录了坏来源的 lockfile 备份后重建，让 npm 重新解析依赖树。
    private func sanitizeNpmState() {
        let home = ProcessInfo.processInfo.environment["HOME"] ?? NSHomeDirectory()
        let cacheTmp = URL(fileURLWithPath: home).appendingPathComponent(".npm/_cacache/tmp")
        if let items = try? fm.contentsOfDirectory(at: cacheTmp, includingPropertiesForKeys: nil) {
            var removed = 0
            for item in items where item.lastPathComponent.hasPrefix("git-clone") {
                if (try? fm.removeItem(at: item)) != nil { removed += 1 }
            }
            if removed > 0 { log("已清理 npm 缓存残留 \(removed) 个") }
        }
        let lock = profileDir.appendingPathComponent("package-lock.json")
        if fm.fileExists(atPath: lock.path) {
            let bak = profileDir.appendingPathComponent("package-lock.json.bak")
            try? fm.removeItem(at: bak)
            if (try? fm.moveItem(at: lock, to: bak)) != nil {
                log("已备份并重建 package-lock.json")
            }
        }
    }

    /// 离线复制 Green-D 仓库插件源码。必须放在 npm install 之后，
    /// 否则 npm 的依赖收敛会把未在 package.json 声明的目录清掉。
    private func copyRepoPlugins() throws {
        guard let src = bundledPluginsDir else {
            throw InstallError.msg("安装包内缺少插件资源（Resources/plugins）")
        }
        let nm = profileDir.appendingPathComponent("node_modules")
        let vendor = profileDir.appendingPathComponent("plugins")
        try fm.createDirectory(at: nm, withIntermediateDirectories: true)
        try fm.createDirectory(at: vendor, withIntermediateDirectories: true)
        phase("部署 Green-D 插件（\(Cfg.repoPlugins.count) 个，离线）")
        var done: [String] = []
        var failed: [String] = []
        for name in Cfg.repoPlugins {
            let from = src.appendingPathComponent(name)
            guard fm.fileExists(atPath: from.path) else { failed.append(name); continue }
            let keep = vendor.appendingPathComponent(name)      // 源码留档，供 file: 依赖引用
            let to = nm.appendingPathComponent(name)            // DSH 实际加载位置
            do {
                if fm.fileExists(atPath: keep.path) { try? fm.removeItem(at: keep) }
                try fm.copyItem(at: from, to: keep)
                if fm.fileExists(atPath: to.path) { try? fm.removeItem(at: to) }
                try fm.copyItem(at: keep, to: to)
                done.append(name)
            } catch {
                log("    \(name) 复制失败: \(error.localizedDescription)")
                failed.append(name)
            }
        }
        log("Green-D 插件已就绪 \(done.count)/\(Cfg.repoPlugins.count): \(done.joined(separator: ", "))")
        if !failed.isEmpty {
            log("!!! 插件复制失败: \(failed.joined(separator: ", "))")
        }
    }

    /// 把已就位的插件写进 profile 清单：dependencies + dsh.profile.bundles。
    /// DSH 只会加载「在 dependencies 中声明、且包自带 dsh.bundle 声明」的插件，
    /// 只把源码丢进 node_modules 是不会生效的。
    private func activatePlugins() throws {
        phase("注册插件到 profile")
        let pkg = profileDir.appendingPathComponent("package.json")
        var json: [String: Any] = [:]
        if let data = try? Data(contentsOf: pkg),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            json = obj
        }
        var deps = (json["dependencies"] as? [String: Any]) ?? [:]
        for name in Cfg.repoPlugins { deps[name] = "file:./plugins/\(name)" }
        json["dependencies"] = deps

        var dsh = (json["dsh"] as? [String: Any]) ?? [:]
        var prof = (dsh["profile"] as? [String: Any]) ?? [:]
        var bundles = (prof["bundles"] as? [String]) ?? ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-web-app"]
        var disabled = (prof["disabled"] as? [String]) ?? []
        var added: [String] = []
        for name in Cfg.allPluginNames {
            let manifest = profileDir.appendingPathComponent("node_modules/\(name)/package.json")
            guard let d = try? Data(contentsOf: manifest),
                  let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
                  (o["dsh"] as? [String: Any])?["bundle"] != nil else { continue }
            if Cfg.optionalPlugins.contains(name) {
                // presets.json enabled=false：保留在 dependencies，但不进 bundle
                bundles.removeAll { $0 == name }
                if !disabled.contains(name) { disabled.append(name) }
                continue
            }
            if !bundles.contains(name) { bundles.append(name); added.append(name) }
            disabled.removeAll { $0 == name }
        }
        prof["bundles"] = bundles
        prof["disabled"] = disabled
        if prof["patchReload"] == nil { prof["patchReload"] = "live" }
        dsh["profile"] = prof
        json["dsh"] = dsh
        let out = try JSONSerialization.data(withJSONObject: json, options: [.prettyPrinted, .sortedKeys])
        try out.write(to: pkg, options: .atomic)
        log("插件已注册进 bundle 列表: 共 \(bundles.count) 项，本次新增 \(added.count) 个")
    }

    /// 技能复制到 ~/.dsh/skills/<name>（dsh-skill-filesystem 从这里发现技能）
    func installSkills() throws {
        guard let src = bundledSkillsDir else {
            log("安装包内无技能资源，跳过")
            return
        }
        phase("部署技能（\(Cfg.repoSkills.count) 个）")
        try fm.createDirectory(at: skillsDir, withIntermediateDirectories: true)
        var done: [String] = []
        for name in Cfg.repoSkills {
            let from = src.appendingPathComponent(name)
            let to = skillsDir.appendingPathComponent(name)
            guard fm.fileExists(atPath: from.path) else { continue }
            do {
                if fm.fileExists(atPath: to.path) { try? fm.removeItem(at: to) }
                try fm.copyItem(at: from, to: to)
                done.append(name)
            } catch {
                log("    技能 \(name) 复制失败: \(error.localizedDescription)")
            }
        }
        log("技能已就绪 \(done.count)/\(Cfg.repoSkills.count): \(done.joined(separator: ", "))")
    }

    func installPlugins() throws {
        try installNpmPlugins()
        try copyRepoPlugins()
        try activatePlugins()
        try installSkills()
        fixInternalPackages()
        ensurePnpm()
        let ok = installedPluginNames
        log("插件总计 \(ok.count)/\(Cfg.allPluginNames.count)")
        if ok.isEmpty { throw InstallError.msg("插件全部安装失败") }
    }

    /// npm 会把 profile/node_modules/@deepseek-ai 软链指向的本体目录当成多余依赖清掉，
    /// 导致运行时 @deepseek-ai/* 被删空、DSH 起不来。npm 执行前必须先摘掉软链，
    /// 装完再由 fixInternalPackages 接回去。
    private func detachInternalLink() {
        let scoped = profileDir.appendingPathComponent("node_modules/@deepseek-ai")
        // 只看「是不是软链」，绝不看 isDirectory：指向目录的软链会被 fileExists 判成真目录，
        // 2.2.3 就是在这里漏摘，随后 npm install 顺着软链把本体内部包当多余依赖清空。
        guard isSymbolicLink(scoped) else {
            if fm.fileExists(atPath: scoped.path) {
                log("内部包目录是实体副本（非软链），保留待收尾重建")
            }
            return
        }
        guard (try? fm.removeItem(at: scoped)) != nil else {
            log("!!! 内部包软链摘除失败，跳过本轮 npm 安装以免清空本体")
            return
        }
        log("已临时摘除内部包软链，避免 npm 清空运行时依赖")
    }

    /// 插件页的版本检查走 pnpm，缺 pnpm 会一直显示「默认安装源 失败」。
    private func ensurePnpm() {
        let bin = nodeDir.appendingPathComponent("bin")
        let pnpm = bin.appendingPathComponent("pnpm")
        if fm.fileExists(atPath: pnpm.path) {
            log("pnpm 已就绪")
            return
        }
        let corepack = bin.appendingPathComponent("corepack")
        guard fm.fileExists(atPath: corepack.path) else {
            log("!!! 缺少 corepack，插件更新检查可能不可用")
            return
        }
        _ = try? run(corepack.path, ["enable", "--install-directory", bin.path], cwd: dshHome.deletingLastPathComponent())
        let (code, out) = (try? run(corepack.path, ["prepare", "pnpm@latest", "--activate"], cwd: dshHome.deletingLastPathComponent())) ?? (1, "")
        log(code == 0 ? "pnpm 已安装（插件版本检查可用）" : "!!! pnpm 安装失败: \(out.suffix(200))")
    }

    /// npm 会把插件声明的旧版 @deepseek-ai/* 内部包（0.1.0-rc.x）装进 profile，
    /// 覆盖本体的 0.2.2-rc.5，导致 dsh 启动时核心服务无法激活。
    /// 处理方式：删除重复副本，改为软链指向本体内部包目录。
    func fixInternalPackages() {
        let nm = profileDir.appendingPathComponent("node_modules")
        let scoped = nm.appendingPathComponent("@deepseek-ai")
        let target = dshScopedDir
        guard fm.fileExists(atPath: target.path) else {
            log("!!! 本体内部包目录缺失，跳过内部解析修复（需重装本体）")
            return
        }
        if isSymbolicLink(scoped) {
            if (try? fm.destinationOfSymbolicLink(atPath: scoped.path)) == target.path {
                return
            }
            try? fm.removeItem(at: scoped)
        } else if fm.fileExists(atPath: scoped.path) {
            // npm 装进来的旧版 @deepseek-ai/* 实体副本，会盖住本体 rc.5，整目录删掉
            try? fm.removeItem(at: scoped)
        }
        try? fm.createSymbolicLink(atPath: scoped.path, withDestinationPath: target.path)
        if isSymbolicLink(scoped), (try? fm.destinationOfSymbolicLink(atPath: scoped.path)) == target.path {
            log("已修复内部包解析：@deepseek-ai ↗ DSH 本体")
        } else {
            log("!!! 内部包软链建立失败，插件可能无法加载")
        }
    }

    /// 本体体检：插件阶段的 npm install 有概率损伤本体（旧版摘链漏判会清空内部包），
    /// 必须在安装收尾时确认「入口存在 + 内部包数量正常」，否则装箱完成却启动不了。
    func healDshIfNeeded() throws {
        let count = internalPackageCount
        if hasDsh && count >= Cfg.minInternalPackages {
            log("DSH 本体自检通过（内部包 \(count) 个）")
            return
        }
        log("!!! DSH 本体不完整：入口\(hasDsh ? "存在" : "缺失")，内部包 \(count) 个（下限 \(Cfg.minInternalPackages)），开始修复…")
        // 软链先摘掉，避免 npm 再次顺着链清理
        let profileScoped = profileDir.appendingPathComponent("node_modules/@deepseek-ai")
        if isSymbolicLink(profileScoped) { try? fm.removeItem(at: profileScoped) }

        // 残缺的内部包目录先备份（不直接删），重装成功后再清理，失败可回滚
        var backup: URL?
        if fm.fileExists(atPath: dshScopedDir.path) {
            let bak = dshDir.appendingPathComponent("node_modules/.dsh-scoped-bak-\(Int(Date().timeIntervalSince1970))")
            if (try? fm.moveItem(at: dshScopedDir, to: bak)) != nil { backup = bak }
        }

        do {
            try installDsh(force: true)
        } catch {
            if let bak = backup {
                try? fm.removeItem(at: dshScopedDir)
                try? fm.moveItem(at: bak, to: dshScopedDir)
                log("本体重装失败，已回滚到修复前状态")
            }
            throw error
        }
        guard hasDsh else {
            if let bak = backup {
                try? fm.removeItem(at: dshScopedDir)
                try? fm.moveItem(at: bak, to: dshScopedDir)
            }
            throw InstallError.msg("DSH 本体修复失败：入口文件仍缺失，请检查网络后重试")
        }
        if let bak = backup { try? fm.removeItem(at: bak) }
        fixInternalPackages()
        log("DSH 本体已修复（内部包 \(internalPackageCount) 个）")
    }

    // MARK: - 前端断线自愈补丁（2.2.8）

    /// 补丁标记：判断是否已注入；版本号变化时安装器会先移除旧段再插入新版。
    static let selfHealMarker = "dsh-selfheal-v2"

    /// 注入到网页入口的守护脚本，解决两件事：
    /// 1. DSH 前端在 WebSocket 断开后只会停在「重新连接中」，自己不会恢复 —— 断线持续 6 秒自动刷新；
    /// 2. 服务重启后启动 token 会换新，地址栏里带着旧 token 刷新会 401 —— 页面正常时把 token 参数清洗掉，
    ///    之后靠服务端持久签发的 cookie 认证，重启后再刷新也能直接进入。
    static let selfHealScript: String = """
<script id="dsh-selfheal-v2">
(function () {
  if (window.__dshSelfHeal) return;
  window.__dshSelfHeal = 1;
  var RE = /重新连接中|连接异常|Reconnecting|Connection lost/i;
  var badSince = 0, tries = 0, lastReload = 0;
  function broken() {
    try {
      var t = (document.body && document.body.innerText) || '';
      return RE.test(t);
    } catch (e) { return false; }
  }
  // 页面已经正常渲染过，说明 cookie 认证已建立：把地址里的 token 参数洗掉，
  // 避免服务重启后启动 token 换新、带着旧 token 刷新被 401 拦住。
  function cleanUrl() {
    try {
      if (!/[?&]token=/.test(location.search)) return;
      var root = document.getElementById('root');
      if (!root || root.childElementCount === 0) return;
      history.replaceState(null, '', location.pathname + location.hash);
    } catch (e) {}
  }
  function tick() {
    var now = Date.now();
    if (broken()) {
      if (!badSince) badSince = now;
      if (now - badSince > 6000 && now - lastReload > 20000 && tries < 4) {
        tries += 1; lastReload = now; badSince = 0;
        try { console.warn('[dsh-selfheal] 连接中断，自动刷新恢复'); } catch (e) {}
        location.reload();
      }
    } else {
      badSince = 0;
      if (now - lastReload > 120000) tries = 0;
      cleanUrl();
    }
  }
  setInterval(tick, 2000);
  window.addEventListener('focus', tick);
  window.addEventListener('online', function () { if (broken()) location.reload(); });
  document.addEventListener('visibilitychange', function () {
    if (!document.hidden && broken() && !badSince) badSince = Date.now() - 7000;
  });
})();
</script>
"""

    /// 给网页前端打「断线自动刷新 + 旧 token 清洗」补丁。
    /// - 幂等且可升级：先移除历史版本注入段，再插入当前版本；已是最新则跳过。
    /// - 首次注入前把原文件备份为 index.html.dsh-orig；失败不影响主流程。
    @discardableResult
    func applyFrontendSelfHeal() -> Bool {
        let direct = dshScopedDir.appendingPathComponent("dsh-web-frontend/dist/index.html")
        var target: URL? = fm.fileExists(atPath: direct.path) ? direct : nil

        if target == nil,
           let subs = try? fm.contentsOfDirectory(at: dshScopedDir, includingPropertiesForKeys: nil) {
            for d in subs {
                let p = d.appendingPathComponent("dist/index.html")
                guard fm.fileExists(atPath: p.path),
                      let s = try? String(contentsOf: p, encoding: .utf8),
                      s.contains("id=\"root\"") else { continue }
                target = p
                break
            }
        }

        guard let file = target, var html = try? String(contentsOf: file, encoding: .utf8) else {
            log("!! 未找到网页前端入口 index.html，跳过断线自愈补丁")
            return false
        }

        let bak = file.deletingLastPathComponent().appendingPathComponent("index.html.dsh-orig")
        if !fm.fileExists(atPath: bak.path) {
            try? fm.copyItem(at: file, to: bak)
        }

        // 移除任意历史版本的注入段（v1 等），保证升级时不会叠加两份脚本
        var removed = false
        if let re = try? NSRegularExpression(pattern: "<script id=\"dsh-selfheal-v[0-9]+\">[\\s\\S]*?</script>") {
            let full = NSRange(html.startIndex..<html.endIndex, in: html)
            if re.firstMatch(in: html, range: full) != nil {
                html = re.stringByReplacingMatches(in: html, range: full, withTemplate: "")
                removed = true
            }
        }

        if html.contains(Installer.selfHealMarker) && !removed {
            log("断线自愈补丁已是最新版本，无需重复注入")
            return true
        }

        if let r = html.range(of: "</body>") {
            html.insert(contentsOf: "\n" + Installer.selfHealScript + "\n", at: r.lowerBound)
        } else {
            html += "\n" + Installer.selfHealScript + "\n"
        }

        do {
            try html.write(to: file, atomically: true, encoding: .utf8)
            log(removed ? "已升级断线自愈补丁: \(file.path)" : "已注入断线自愈补丁: \(file.path)")
            return true
        } catch {
            log("!! 断线自愈补丁写入失败: \(error.localizedDescription)")
            return false
        }
    }

    func writeConfig() throws {
        let cfg: [String: Any] = [
            "port": Cfg.port,
            "host": Cfg.host,
            "autoOpenBrowser": true,
            "mirror": "auto",
            "installedAt": ISO8601DateFormatter().string(from: Date()),
            "launcherVersion": Cfg.appVersion
        ]
        let data = try JSONSerialization.data(withJSONObject: cfg, options: [.prettyPrinted, .sortedKeys])
        try fm.createDirectory(at: installRoot, withIntermediateDirectories: true)
        try data.write(to: configFile, options: .atomic)
    }

    /// 完整安装流程（供后台线程调用）
    func installAll() throws {
        logHandler?("")
        // 2.2.9：先收口上一版本留下的进程，再动文件。
        // 否则旧版 App 的 dsh 进程继续握着 3080，新版装完也起不来，页面永远「重新连接中」
        preflightUpgradeCleanup()
        log("安装目录: \(installRoot.path)")
        log("数据目录: \(dshHome.path)")
        try fm.createDirectory(at: installRoot, withIntermediateDirectories: true)
        try fm.createDirectory(at: tempDir, withIntermediateDirectories: true)
        try fm.createDirectory(at: logsDir, withIntermediateDirectories: true)

        try installNode()
        try installPython()
        try installDsh()
        try installPlugins()
        // 插件阶段跑过 npm，收尾必须体检本体，避免「插件全齐但 DSH ✗、启动按钮点不动」
        try healDshIfNeeded()
        try writeConfig()
        // 前端兜底：断线后页面自己刷新恢复，避免长期停在「重新连接中」
        applyFrontendSelfHeal()
        phase("安装完成")
    }

    func uninstallRuntime() throws {
        try? fm.removeItem(at: runtimeDir)
        log("已删除运行时: \(runtimeDir.path)")
    }

    var totalSizeDescription: String {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/du")
        p.arguments = ["-sh", installRoot.path]
        let pipe = Pipe(); p.standardOutput = pipe
        try? p.run(); p.waitUntilExit()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        return (String(data: data, encoding: .utf8) ?? "").replacingOccurrences(of: installRoot.path, with: "").trimmingCharacters(in: .whitespacesAndNewlines)
    }
}

// MARK: - 服务托管与 token 抓取（2.2.7：launchd 常驻，App 退出不再带走服务）

/// LaunchAgent 描述：dsh web 由 launchd 托管，
/// App 关窗口 / 退出 / 崩溃都不影响服务，服务本身挂了还会被自动拉起。
struct ServiceAgent {
    static let label = "app.dsh.web.online.agent"

    static var home: URL { FileManager.default.homeDirectoryForCurrentUser }
    static var plistURL: URL { home.appendingPathComponent("Library/LaunchAgents/\(label).plist") }
    static var logURL: URL { home.appendingPathComponent("Library/Logs/dsh-web.log") }
    static var errURL: URL { home.appendingPathComponent("Library/Logs/dsh-web.err.log") }
    static var urlFileURL: URL { home.appendingPathComponent(".dsh/web-url.txt") }

    static var domain: String { "gui/\(getuid())" }
    static var serviceTarget: String { "\(domain)/\(label)" }

    static func xmlEscape(_ s: String) -> String {
        s.replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
    }
}

final class ServiceRunner {
    static let shared = ServiceRunner()
    private(set) var accessURL: URL?
    var logHandler: ((String) -> Void)?

    private init() {}

    var isRunning: Bool { listeningPID() != nil }

    // MARK: - 日志与访问地址

    private func logSize() -> UInt64 {
        let attrs = try? FileManager.default.attributesOfItem(atPath: ServiceAgent.logURL.path)
        return (attrs?[.size] as? NSNumber)?.uint64Value ?? 0
    }

    /// 读取日志（从 offset 开始），日志不存在时返回空串
    private func logText(from offset: UInt64) -> String {
        guard let h = try? FileHandle(forReadingFrom: ServiceAgent.logURL) else { return "" }
        defer { try? h.close() }
        try? h.seek(toOffset: offset)
        let d = h.readDataToEndOfFile()
        return String(data: d, encoding: .utf8) ?? ""
    }

    private static let tokenPattern = try! NSRegularExpression(
        pattern: "https?://[0-9a-zA-Z\\.:\\-]+/\\?token=[A-Za-z0-9_\\-]+")

    /// 取文本里最后一个（最新）带 token 的访问地址
    private func lastTokenURL(in text: String) -> URL? {
        guard !text.isEmpty else { return nil }
        let ns = text as NSString
        let ms = Self.tokenPattern.matches(in: text, range: NSRange(location: 0, length: ns.length))
        guard let last = ms.last else { return nil }
        return URL(string: ns.substring(with: last.range))
    }

    /// 记住最新地址，并覆盖 web-url.txt（避免留着旧 token 打不开）
    private func rememberURL(_ url: URL) {
        accessURL = url
        let dir = ServiceAgent.urlFileURL.deletingLastPathComponent()
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try? (url.absoluteString + "\n").write(to: ServiceAgent.urlFileURL, atomically: true, encoding: .utf8)
    }

    // MARK: - launchctl

    private func launchctl(_ args: [String]) -> (code: Int32, output: String) {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        p.arguments = args
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        do {
            try p.run()
        } catch {
            return (-1, "launchctl 无法执行：\(error.localizedDescription)")
        }
        p.waitUntilExit()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        return (p.terminationStatus, String(data: data, encoding: .utf8) ?? "")
    }

    func agentLoaded() -> Bool {
        launchctl(["print", ServiceAgent.serviceTarget]).code == 0
    }

    func agentInstalled() -> Bool {
        FileManager.default.fileExists(atPath: ServiceAgent.plistURL.path)
    }

    /// 写入（或更新）LaunchAgent 配置
    func writeAgentPlist() throws {
        let inst = Installer.shared
        guard inst.hasNode, inst.hasDsh else {
            throw InstallError.msg("运行时尚未安装完成，请先点「安装 / 修复环境」")
        }
        try FileManager.default.createDirectory(
            at: ServiceAgent.plistURL.deletingLastPathComponent(),
            withIntermediateDirectories: true)

        let pathEnv = inst.nodeDir.appendingPathComponent("bin").path
            + ":/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        let e = ServiceAgent.xmlEscape
        let xml = """
        <?xml version="1.0" encoding="UTF-8"?>
        <!DOCTYPE plist PUBLIC "-//Apple Computer//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
        <plist version="1.0">
        <dict>
            <key>Label</key>
            <string>\(ServiceAgent.label)</string>
            <key>ProgramArguments</key>
            <array>
                <string>\(e(inst.nodeBin.path))</string>
                <string>\(e(inst.dshEntry.path))</string>
                <string>--profile</string>
                <string>web</string>
                <string>--host</string>
                <string>\(Cfg.host)</string>
                <string>--port</string>
                <string>\(Cfg.port)</string>
                <string>--no-open</string>
            </array>
            <key>EnvironmentVariables</key>
            <dict>
                <key>PATH</key>
                <string>\(e(pathEnv))</string>
            </dict>
            <key>RunAtLoad</key>
            <true/>
            <key>KeepAlive</key>
            <true/>
            <key>ThrottleInterval</key>
            <integer>10</integer>
            <key>ProcessType</key>
            <string>Interactive</string>
            <key>StandardOutPath</key>
            <string>\(e(ServiceAgent.logURL.path))</string>
            <key>StandardErrorPath</key>
            <string>\(e(ServiceAgent.errURL.path))</string>
        </dict>
        </plist>
        """
        try xml.write(to: ServiceAgent.plistURL, atomically: true, encoding: .utf8)

        // 预建日志文件，避免 launchd 写日志失败
        for url in [ServiceAgent.logURL, ServiceAgent.errURL] {
            if !FileManager.default.fileExists(atPath: url.path) {
                FileManager.default.createFile(atPath: url.path, contents: nil)
            }
        }
    }

    /// 安装阶段注册开机自启（不主动 kickstart，等服务真要用时再起）
    func installAgent() throws {
        // 2.2.9：先比对旧 plist。换版本后 node 路径 / 启动参数可能变了，
        // 若 launchd 已加载旧配置就悄悄 return，服务会一直用旧参数被拉起（表现为连着连着就断）
        let previousPlist = (try? String(contentsOf: ServiceAgent.plistURL, encoding: .utf8)) ?? ""
        try writeAgentPlist()
        let currentPlist = (try? String(contentsOf: ServiceAgent.plistURL, encoding: .utf8)) ?? ""
        if agentLoaded() {
            if !previousPlist.isEmpty, previousPlist != currentPlist {
                logHandler?("开机自启配置有变化（旧版本残留参数），重载服务以应用新配置")
                try reloadAgent()
            }
            return
        }
        let r = launchctl(["bootstrap", ServiceAgent.domain, ServiceAgent.plistURL.path])
        if r.code != 0 {
            let msg = r.output.trimmingCharacters(in: .whitespacesAndNewlines)
            if !msg.isEmpty { logHandler?("launchd 注册提示：\(msg)") }
        }
        _ = launchctl(["enable", ServiceAgent.serviceTarget])
        logHandler?("已注册开机自启：\(ServiceAgent.plistURL.path)")
    }

    /// 卸载 launchd 任务（不影响 node 安装文件）
    func uninstallAgent() {
        if agentLoaded() {
            _ = launchctl(["bootout", ServiceAgent.serviceTarget])
        }
        try? FileManager.default.removeItem(at: ServiceAgent.plistURL)
    }

    /// 重新加载 LaunchAgent 并重启服务
    private func reloadAgent() throws {
        try writeAgentPlist()
        if agentLoaded() {
            _ = launchctl(["bootout", ServiceAgent.serviceTarget])
            for _ in 0..<25 {
                if !agentLoaded() { break }
                Thread.sleep(forTimeInterval: 0.2)
            }
        }
        let r = launchctl(["bootstrap", ServiceAgent.domain, ServiceAgent.plistURL.path])
        if r.code != 0 {
            let msg = r.output.trimmingCharacters(in: .whitespacesAndNewlines)
            if !msg.isEmpty { logHandler?("launchd 加载提示：\(msg)") }
        }
        _ = launchctl(["enable", ServiceAgent.serviceTarget])
        _ = launchctl(["kickstart", "-k", ServiceAgent.serviceTarget])
    }

    // MARK: - 对外接口

    /// 启动或复用常驻服务，返回带 token 的访问地址
    @discardableResult
    func start(timeout: TimeInterval = 120) throws -> URL {
        let inst = Installer.shared
        guard inst.isReady else {
            if inst.hasNode && !inst.hasDsh {
                throw InstallError.msg("DSH 本体缺失（内部包 \(inst.internalPackageCount) 个），请点「安装 / 修复环境」重装本体后再启动")
            }
            throw InstallError.msg("运行时尚未安装完成，请先点「安装 / 修复环境」")
        }

        // 服务已在跑：直接复用，不重启、不打断已有会话
        if let pid = listeningPID(), commandLine(of: pid).contains("@deepseek-ai/dsh") {
            if let url = lastTokenURL(in: logText(from: 0)) {
                logHandler?("服务已在运行 (PID \(pid))，复用现有地址，不重启")
                rememberURL(url)
                return url
            }
            logHandler?("服务已在运行 (PID \(pid))，但日志里找不到 token，重启服务签发新地址")
        }

        try clearStaleListener()
        try reloadAgent()
        logHandler?("服务已交给 launchd 托管（\(ServiceAgent.label)），此窗口随时可关，服务不会停")

        let base = logSize()
        let deadline = Date().addingTimeInterval(timeout)
        var announced = false
        while Date() < deadline {
            if !announced, listeningPID() != nil {
                announced = true
                logHandler?("端口 \(Cfg.port) 已监听，等待 token…")
            }
            if let url = lastTokenURL(in: logText(from: base)) {
                rememberURL(url)
                logHandler?("访问地址已就绪：\(url.absoluteString)")
                return url
            }
            Thread.sleep(forTimeInterval: 0.4)
        }
        let tail = logText(from: 0).suffix(600)
        throw InstallError.msg("等待服务就绪超时。\n日志：\(ServiceAgent.logURL.path)\n\(tail)")
    }

    /// 重启服务（签发新 token）
    @discardableResult
    func restart() throws -> URL {
        if agentLoaded() {
            _ = launchctl(["bootout", ServiceAgent.serviceTarget])
        }
        for _ in 0..<30 {
            if listeningPID() == nil { break }
            Thread.sleep(forTimeInterval: 0.2)
        }
        accessURL = nil
        return try start()
    }

    /// 停止服务：卸载 launchd 任务（下次「启动」会重新加载）
    func stop() {
        if agentLoaded() {
            _ = launchctl(["bootout", ServiceAgent.serviceTarget])
        }
        accessURL = nil
        logHandler?("服务已停止（launchd 任务已卸载，再点「启动并打开网页」会重新加载）")
    }

    /// 仅断开 App 与服务的关联，不停服务（App 退出时调用）
    func detach() {
        accessURL = nil
    }

    // MARK: - 端口探测

    /// 检查 3080 是否已被别的进程占用
    func portInUse() -> Bool {
        listeningPID() != nil
    }

    /// 占用目标端口的 PID
    func listeningPID() -> Int32? {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/sbin/lsof")
        p.arguments = ["-nP", "-iTCP:\(Cfg.port)", "-sTCP:LISTEN", "-t"]
        let pipe = Pipe(); p.standardOutput = pipe
        try? p.run(); p.waitUntilExit()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        let text = String(data: data, encoding: .utf8) ?? ""
        let first = text.split(separator: "\n").first.map(String.init) ?? ""
        return Int32(first.trimmingCharacters(in: .whitespaces))
    }

    /// 指定进程的命令行
    private func commandLine(of pid: Int32) -> String {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/ps")
        p.arguments = ["-p", String(pid), "-o", "command="]
        let pipe = Pipe(); p.standardOutput = pipe
        try? p.run(); p.waitUntilExit()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        return (String(data: data, encoding: .utf8) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// 若端口被残留的 dsh 服务占用则清掉，被其它程序占用则报错
    func clearStaleListener() throws {
        guard let pid = listeningPID() else { return }
        let cmd = commandLine(of: pid)
        guard cmd.contains("@deepseek-ai/dsh") else {
            throw InstallError.msg("端口 \(Cfg.port) 已被其它程序占用（PID \(pid)）\n\(cmd.prefix(120))\n请先关闭该程序，或修改 config.json 中的端口。")
        }
        logHandler?("检测到残留 DSH 服务（PID \(pid)），正在停止")
        kill(pid, SIGTERM)
        for _ in 0..<15 {
            if listeningPID() == nil { return }
            Thread.sleep(forTimeInterval: 0.3)
        }
        kill(pid, SIGKILL)
        Thread.sleep(forTimeInterval: 0.5)
    }
}


// MARK: - 多版本共存守卫（2.2.9）

/// 版本关系。
/// 真实故障链（2.2.6 时代）：同一台机器装过两个版本之后，
/// ① 旧版 App 会自己 fork 一份 dsh web 去抢 3080，抢不到就一直「重新连接中」；
/// ② 旧版没有 launchd 托管，窗口一关服务就死，网页版永远「未连接」；
/// ③ 两份 App 共用同一个 runtime 目录，旧版 App 点「修复」会把新版运行时按旧逻辑改回去。
/// 所以原则只有两条：老环境装新版 → 先收口旧进程再原地升级；新环境被旧版 App 打开 → 直接拦住，禁止反向降级。
enum VersionRelation {
    case fresh
    case same
    case upgrade
    case downgrade
}

enum VersionUtil {
    /// 逐段比较版本号：a > b → 1，a < b → -1，相等 → 0（缺段按 0 算）
    static func compare(_ a: String, _ b: String) -> Int {
        func parts(_ s: String) -> [Int] {
            s.split(separator: ".").map { seg in
                Int(seg.prefix(while: { $0.isNumber })) ?? 0
            }
        }
        let pa = parts(a), pb = parts(b)
        let n = max(pa.count, pb.count)
        var i = 0
        while i < n {
            let x = i < pa.count ? pa[i] : 0
            let y = i < pb.count ? pb[i] : 0
            if x != y { return x > y ? 1 : -1 }
            i += 1
        }
        return 0
    }
}

/// 旧版本残留进程
struct StrayProcess {
    let pid: Int32
    let kind: String
    let command: String
    var summary: String { "PID \(pid) · \(kind)：\(command)" }
}

extension Installer {
    /// 上次安装写进 config.json 的版本号
    func installedLauncherVersion() -> String? {
        guard let data = FileManager.default.contents(atPath: configFile.path),
              let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        else { return nil }
        return obj["launcherVersion"] as? String
    }

    var versionRelation: VersionRelation {
        guard let v = installedLauncherVersion() else { return .fresh }
        switch VersionUtil.compare(v, Cfg.appVersion) {
        case 0:  return .same
        case 1:  return .downgrade
        default: return .upgrade
        }
    }

    /// 旧版 App 打开新环境时的拦截文案；nil 表示可以正常使用
    func downgradeBlockReason() -> String? {
        guard versionRelation == .downgrade,
              let newer = installedLauncherVersion() else { return nil }
        return "这台机器的 DSH 运行环境由 v\(newer) 安装，比当前 App（v\(Cfg.appVersion)）更新。"
            + "旧版 App 去「安装 / 修复」会按旧逻辑覆盖新环境，这正是「一直显示未连接」的典型成因。"
            + "请直接打开应用程序里那份 v\(newer) 的 DSH.app，并把这个旧版本移到废纸篓。"
    }

    /// 同一 bundle id 的其它副本：应用程序、个人应用程序、DMG 挂载卷
    func duplicateApps() -> [(path: String, version: String)] {
        let fm = FileManager.default
        let selfPath = Bundle.main.bundlePath
        // Bundle.main 在个别场景（无 bundle 的调试运行）取不到标识，退回本产品固定标识，
        // 否则会把「应用程序」里所有 App 都当成重复副本
        let selfID = Bundle.main.bundleIdentifier ?? "app.dsh.web.online"
        var roots = ["/Applications", NSHomeDirectory() + "/Applications"]
        if let vols = try? fm.contentsOfDirectory(atPath: "/Volumes") {
            for v in vols where !v.hasPrefix(".") { roots.append("/Volumes/" + v) }
        }
        var found: [(path: String, version: String)] = []
        for root in roots {
            guard let entries = try? fm.contentsOfDirectory(atPath: root) else { continue }
            for entry in entries where entry.hasSuffix(".app") {
                let appPath = root + "/" + entry
                if appPath == selfPath { continue }
                guard let bundle = Bundle(path: appPath) else { continue }
                if bundle.bundleIdentifier != selfID { continue }
                let ver = (bundle.infoDictionary?["CFBundleShortVersionString"] as? String) ?? "未知版本"
                found.append((appPath, ver))
            }
        }
        return found
    }

    /// 只读体检：安装 / 启动前给用户看的清单（空 = 没发现多版本问题）
    func multiVersionFindings() -> [String] {
        var lines: [String] = []
        if let reason = downgradeBlockReason() {
            lines.append("· " + reason)
        }
        for app in duplicateApps() {
            lines.append("· 另一份 DSH：\(app.path)（v\(app.version)）")
        }
        for proc in ServiceRunner.shared.strayProcesses() {
            lines.append("· 旧版本进程残留：\(proc.summary)")
        }
        return lines
    }

    /// 收口旧进程（用户确认后调用），返回已结束进程的摘要
    @discardableResult
    func cleanStrayProcesses() -> [String] {
        ServiceRunner.shared.terminateStrays()
    }

    /// 安装流程最前面的收口
    func preflightUpgradeCleanup() {
        if let old = installedLauncherVersion() {
            switch versionRelation {
            case .upgrade:
                logHandler?("检测到旧版本安装记录（v\(old) → v\(Cfg.appVersion)），按升级处理：先收掉旧实例再原地覆盖")
            case .downgrade:
                logHandler?("!!! 运行环境由 v\(old) 安装，比当前 App 新；继续修复有把新环境改坏的风险")
            case .same:
                logHandler?("同版本复装（v\(Cfg.appVersion)），执行原地修复")
            case .fresh:
                break
            }
        }
        let killed = cleanStrayProcesses()
        if killed.isEmpty {
            logHandler?("多版本检查：没有发现旧版本残留进程")
        } else {
            logHandler?("多版本检查：已结束 \(killed.count) 个旧版本残留进程")
        }
    }
}

extension ServiceRunner {
    private func runCommand(_ path: String, _ args: [String]) -> String {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = args
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = FileHandle.nullDevice
        try? p.run()
        // 先读再 wait，输出超过管道缓冲区时不会互等死锁
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        return String(data: data, encoding: .utf8) ?? ""
    }

    /// 自身 + 整条祖先进程链：命令行里恰好出现 dsh 字样也绝不误判（例如用户在终端 grep / tail 日志）
    func ancestorPIDs() -> Set<Int32> {
        var set = Set<Int32>()
        var pid = getpid()
        var hops = 0
        while pid > 1 && hops < 32 {
            set.insert(pid)
            let out = runCommand("/bin/ps", ["-p", String(pid), "-o", "ppid="])
                .trimmingCharacters(in: .whitespacesAndNewlines)
            guard let next = Int32(out) else { break }
            pid = next
            hops += 1
        }
        return set
    }

    /// launchd 当前托管实例的 PID：用来把「本次安装的服务」和「旧版本残留」区分开
    func managedPID() -> Int32? {
        let text = runCommand("/bin/launchctl", ["print", ServiceAgent.serviceTarget])
        for raw in text.split(separator: "\n") {
            let line = raw.trimmingCharacters(in: .whitespaces)
            guard line.hasPrefix("pid = ") else { continue }
            let num = line.replacingOccurrences(of: "pid = ", with: "")
                .trimmingCharacters(in: .whitespaces)
            return Int32(num)
        }
        return nil
    }

    /// 旧版本残留进程。判据从严，宁漏不误杀：
    /// ① 可执行文件是 node 且参数是 dsh 入口 —— 旧版 App fork 出来的服务实例；
    /// ② 正在监听本产品端口、却不是 launchd 托管的那个 PID —— 抢端口的旧服务；
    /// ③ 其它正在跑的安装器窗口（ucomm 必须是 DSHInstaller，不看整条命令行）。
    /// 同时排除自身与祖先进程链，排除 launchd 托管实例。
    func strayProcesses() -> [StrayProcess] {
        let text = runCommand("/bin/ps", ["-axo", "pid=,ucomm=,args="])
        let blocked = ancestorPIDs()
        let managed = managedPID()
        let listener = listeningPID()
        var result: [StrayProcess] = []
        for raw in text.split(separator: "\n") {
            let line = raw.trimmingCharacters(in: .whitespaces)
            let cols = line.split(separator: " ", maxSplits: 2, omittingEmptySubsequences: true)
                .map(String.init)
            guard cols.count >= 2, let pid = Int32(cols[0]) else { continue }
            if blocked.contains(pid) { continue }
            if let m = managed, pid == m { continue }
            let ucomm = cols[1]
            let args = cols.count > 2 ? cols[2] : ""
            if args.contains("<defunct>") { continue }   // 已退出的僵尸进程，无需处理
            let isNodeService = (ucomm == "node")
                && (args.contains("dsh/lib/bin.js") || args.contains("@deepseek-ai/dsh"))
            let isPortThief = (listener != nil && pid == listener)
            if isNodeService || isPortThief {
                result.append(StrayProcess(pid: pid, kind: "旧版本服务", command: String(args.prefix(160))))
                continue
            }
            if ucomm == "DSHInstaller" {
                result.append(StrayProcess(pid: pid, kind: "另一个安装器窗口", command: String(args.prefix(160))))
            }
        }
        return result
    }

    /// 结束旧版本残留（SIGTERM 优先，不响应再 SIGKILL）。
    /// 动手前再挡一次自身/祖先/托管实例，任何情况下都不碰当前正在服务的进程。
    @discardableResult
    func terminateStrays() -> [String] {
        let blocked = ancestorPIDs()
        let managed = managedPID()
        let targets = strayProcesses().filter { proc in
            if blocked.contains(proc.pid) { return false }
            if let m = managed, proc.pid == m { return false }
            return true
        }
        guard !targets.isEmpty else { return [] }
        for t in targets {
            logHandler?("结束旧版本进程 \(t.summary)")
            kill(t.pid, SIGTERM)
        }
        var round = 0
        while round < 10 {
            if targets.allSatisfy({ kill($0.pid, 0) != 0 }) { break }
            Thread.sleep(forTimeInterval: 0.2)
            round += 1
        }
        for t in targets where kill(t.pid, 0) == 0 {
            kill(t.pid, SIGKILL)
            Thread.sleep(forTimeInterval: 0.1)
        }
        var done: [String] = []
        for t in targets where kill(t.pid, 0) != 0 {
            done.append(t.summary)
        }
        return done
    }
}
