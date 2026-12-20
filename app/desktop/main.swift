import AppKit
import WebKit

final class Desktop: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1440, height: 900),
                          styleMask: [.titled, .closable, .resizable, .miniaturizable],
                          backing: .buffered, defer: false)
    let files = FileManager.default
    let environment = ProcessInfo.processInfo.environment
    var backend: Process?
    var input: FileHandle?
    var web: WKWebView?
    var origin: URL?
    var token = ""
    var timeout: DispatchWorkItem?
    var stopping = false
    var chooseOnLaunch = false
    var modelMenu: NSMenuItem!
    var modelStatus: NSTextField?
    var modelProgress: NSProgressIndicator?
    var downloads: [WKDownload: (temporary: URL, destination: URL)] = [:]

    lazy var standardData = files.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/LegalAIDebate")
    lazy var data = environment["GEMMA4_DESKTOP_DATA_DIR"].map { URL(fileURLWithPath: $0, isDirectory: true) }
        ?? standardData

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        let appMenu = NSMenu()
        modelMenu = appMenu.addItem(withTitle: "选择本机模型…", action: #selector(changeModel), keyEquivalent: "")
        modelMenu.target = self
        appMenu.autoenablesItems = false
        appMenu.addItem(withTitle: "退出法学 AI 辩体", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menu.addItem(withTitle: "", action: nil, keyEquivalent: "").submenu = appMenu
        let edit = NSMenu(title: "编辑")
        for (title, action, key) in [("撤销","undo:","z"), ("重做","redo:","Z"), ("剪切","cut:","x"),
                                     ("复制","copy:","c"), ("粘贴","paste:","v"), ("全选","selectAll:","a")] {
            edit.addItem(withTitle: title, action: Selector(action), keyEquivalent: key)
        }
        menu.addItem(withTitle: "编辑", action: nil, keyEquivalent: "").submenu = edit
        NSApp.mainMenu = menu
        window.title = "法学 AI 辩体"
        window.minSize = NSSize(width: 390, height: 440)
        window.isReleasedWhenClosed = false
        if let available = (window.screen ?? NSScreen.main)?.visibleFrame {
            var frame = window.frame
            frame.size.width = min(frame.width, available.width)
            frame.size.height = min(frame.height, available.height)
            window.setFrame(frame, display: false)
        }
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        start()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        window.makeKeyAndOrderFront(nil)
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func status(_ text: String, retry: Bool = false) {
        modelStatus = nil
        modelProgress = nil
        web?.stopLoading()
        web = nil
        origin = nil
        let view = NSView()
        let label = NSTextField(wrappingLabelWithString: text)
        label.alignment = .center
        let stack = NSStackView(views: [label])
        stack.orientation = .vertical
        stack.spacing = 14
        if retry {
            stack.addArrangedSubview(NSButton(title: "重新启动", target: self, action: #selector(start)))
            stack.addArrangedSubview(NSButton(title: "查看日志", target: self, action: #selector(showLog)))
        }
        view.addSubview(stack)
        stack.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([stack.centerXAnchor.constraint(equalTo: view.centerXAnchor),
                                     stack.centerYAnchor.constraint(equalTo: view.centerYAnchor),
                                     stack.widthAnchor.constraint(lessThanOrEqualTo: view.widthAnchor, multiplier: 0.85)])
        window.contentView = view
    }

    @objc func showLog() {
        NSWorkspace.shared.activateFileViewerSelecting([data.appendingPathComponent("logs/window.log")])
    }

    @objc func changeModel() {
        let dialog = NSAlert()
        dialog.messageText = "重新打开应用并选择本机模型？"
        dialog.informativeText = "请先保存正在编辑的内容。模型设置完成后需重新登录。"
        dialog.addButton(withTitle: "选择模型")
        dialog.addButton(withTitle: "取消")
        guard dialog.runModal() == .alertFirstButtonReturn else { return }
        chooseOnLaunch = true
        // Wait until the previous server has released the data lock before starting its replacement.
        let previous = backend
        modelMenu.isEnabled = false
        status("正在关闭当前会话…")
        stopBackend()
        DispatchQueue.global().async {
            previous?.waitUntilExit()
            DispatchQueue.main.async { if !self.stopping { self.start() } }
        }
    }

    func showModelProgress(_ event: [String: Any]) {
        let label: NSTextField
        let bar: NSProgressIndicator
        if let existing = modelStatus, let indicator = modelProgress {
            label = existing
            bar = indicator
        } else {
            label = NSTextField(labelWithString: "")
            bar = NSProgressIndicator()
            bar.style = .bar
            let stack = NSStackView(views: [label, bar])
            stack.orientation = .vertical
            stack.spacing = 12
            let view = NSView()
            view.addSubview(stack)
            stack.translatesAutoresizingMaskIntoConstraints = false
            NSLayoutConstraint.activate([stack.centerXAnchor.constraint(equalTo: view.centerXAnchor),
                                         stack.centerYAnchor.constraint(equalTo: view.centerYAnchor),
                                         bar.widthAnchor.constraint(equalToConstant: 300)])
            window.contentView = view
            modelStatus = label
            modelProgress = bar
        }
        let total = event["total"] as? Double ?? 0
        let completed = event["completed"] as? Double ?? 0
        label.stringValue = event["message"] as? String ?? "正在准备模型"
        bar.isIndeterminate = total <= 0
        if total > 0 {
            bar.stopAnimation(nil)
            bar.doubleValue = min(100, 100 * completed / total)
            label.stringValue += String(format: "  %.0f%%", bar.doubleValue)
        } else { bar.startAnimation(nil) }
    }

    func chooseModel(_ event: [String: Any]) {
        guard let options = event["options"] as? [[String: Any]], !options.isEmpty else {
            fail("未收到可选模型。")
            return
        }
        let dialog = NSAlert()
        dialog.messageText = "选择本机模型"
        dialog.informativeText = event["install"] as? Bool == true
            ? "本机缺少 Ollama，将使用安装包内的官方版本。"
            : "已安装的模型可直接使用。"
        let popup = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 310, height: 28))
        for item in options {
            let size = item["gb"] as? Double ?? 0
            let suffix = item["installed"] as? Bool == true ? "已安装" : String(format: "约 %.1f GB", size)
            popup.addItem(withTitle: (item["label"] as? String ?? "") + " · " + suffix)
        }
        if let index = options.firstIndex(where: { $0["installed"] as? Bool == true }) {
            popup.selectItem(at: index)
        }
        dialog.accessoryView = popup
        dialog.addButton(withTitle: "继续")
        dialog.addButton(withTitle: "稍后设置 / 使用个人 API")
        let local = event["local"] as? Bool == true
        if local {
            dialog.informativeText += "\n模型目录：" + (event["directory"] as? String ?? "")
            dialog.addButton(withTitle: "选择文件夹…")
        }
        while true {
            let result = dialog.runModal()
            if result == .alertFirstButtonReturn, let tag = options[popup.indexOfSelectedItem]["tag"] as? String {
                send(["model": tag])
            } else if result == .alertThirdButtonReturn, local {
                guard let path = modelFolder(event) else { continue }
                send(["action": "folder", "directory": path])
            } else { send(["action": "skip"]) }
            return
        }
    }

    func modelFolder(_ event: [String: Any]) -> String? {
        let panel = NSOpenPanel()
        panel.title = "选择模型保存位置"
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        if let path = event["directory"] as? String, files.fileExists(atPath: path) {
            panel.directoryURL = URL(fileURLWithPath: path)
        }
        return panel.runModal() == .OK ? panel.url?.path : nil
    }

    func confirmDownload(_ event: [String: Any]) {
        let dialog = NSAlert()
        dialog.messageText = "下载" + (event["label"] as? String ?? "模型")
        let size = event["gb"] as? Double ?? 0
        let free = event["freeGB"] as? Double ?? 0
        dialog.informativeText = (event["directory"] as? String ?? "") + String(format: "\n预计下载 %.1f GB，磁盘可用 %.1f GB。", size, free)
        dialog.addButton(withTitle: "开始下载")
        dialog.addButton(withTitle: "选择文件夹…")
        dialog.addButton(withTitle: "稍后设置 / 使用个人 API")
        while true {
            switch dialog.runModal() {
            case .alertFirstButtonReturn: send(["action": "download"]); return
            case .alertSecondButtonReturn:
                if let path = modelFolder(event) { send(["action": "folder", "directory": path]); return }
            default: send(["action": "skip"]); return
            }
        }
    }

    @objc func start() {
        modelMenu.isEnabled = false
        stopBackend()
        if data.resolvingSymlinksInPath().standardizedFileURL.path == standardData.resolvingSymlinksInPath().standardizedFileURL.path {
            // The old background-only PyInstaller app is invisible to NSRunningApplication.
            let probe = Process()
            probe.executableURL = URL(fileURLWithPath: "/usr/bin/pgrep")
            probe.arguments = ["-U", String(getuid()), "-f", "/[^/]+[.]app/Contents/MacOS/LegalAIDebate([[:space:]]|$)"]
            probe.standardOutput = FileHandle.nullDevice
            do {
                try probe.run()
                probe.waitUntilExit()
                guard probe.terminationStatus == 1 else {
                    status(probe.terminationStatus == 0 ? "请先退出正在运行的旧版 LegalAIDebate，再启动新版。" : "无法检查旧版应用的运行状态。", retry: true)
                    return
                }
            } catch { status(error.localizedDescription, retry: true); return }
        }
        status("正在打开法学 AI 辩体…")
        let child = Process()
        let incoming = Pipe(), outgoing = Pipe()
        let resources = Bundle.main.resourceURL!
        child.executableURL = Bundle.main.executableURL!.deletingLastPathComponent().appendingPathComponent("DebateBackend")
        child.arguments = [data.path, resources.appendingPathComponent("frontend").path]
        child.standardInput = incoming
        child.standardOutput = outgoing
        do {
            let logs = data.appendingPathComponent("logs", isDirectory: true)
            try files.createDirectory(at: logs, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            let log = logs.appendingPathComponent("window.log")
            if !files.fileExists(atPath: log.path) {
                guard files.createFile(atPath: log.path, contents: nil, attributes: [.posixPermissions: 0o600]) else {
                    throw CocoaError(.fileWriteUnknown)
                }
            }
            let handle = try FileHandle(forWritingTo: log)
            let flags = fcntl(handle.fileDescriptor, F_GETFL)
            guard flags >= 0, fcntl(handle.fileDescriptor, F_SETFL, flags | O_APPEND) != -1 else {
                throw CocoaError(.fileWriteUnknown)
            }
            child.standardError = handle
            try child.run()
            try? handle.close()
        } catch {
            status("无法启动本地服务。\n\(error.localizedDescription)", retry: true)
            return
        }
        backend = child
        input = incoming.fileHandleForWriting
        token = UUID().uuidString + UUID().uuidString
        send(["token": token, "chooseModel": chooseOnLaunch])
        chooseOnLaunch = false
        armTimeout(child)
        DispatchQueue.global(qos: .userInitiated).async {
            let pipe = outgoing.fileHandleForReading
            var buffer = Data()
            while true {
                let chunk = pipe.availableData
                if chunk.isEmpty { break }
                buffer.append(chunk)
                while let end = buffer.firstIndex(of: 10) {
                    let line = Data(buffer[..<end])
                    buffer.removeSubrange(...end)
                    DispatchQueue.main.async {
                        guard self.backend === child,
                              let event = (try? JSONSerialization.jsonObject(with: line)) as? [String: Any],
                              event["token"] as? String == self.token, event["protocol"] as? Int == 1 else { return }
                        self.receive(event, child)
                    }
                }
            }
            DispatchQueue.main.async {
                if self.backend === child && !self.stopping { self.fail("本地服务已退出。") }
            }
        }
    }

    func armTimeout(_ child: Process) {
        timeout?.cancel()
        let job = DispatchWorkItem { [weak self] in
            guard let self, self.backend === child else { return }
            self.fail("本地服务启动超时。")
        }
        timeout = job
        DispatchQueue.main.asyncAfter(deadline: .now() + 90, execute: job)
    }

    func send(_ message: [String: Any]) {
        guard let input, var bytes = try? JSONSerialization.data(withJSONObject: message) else { return }
        bytes.append(10)
        do { try input.write(contentsOf: bytes) } catch { fail("无法连接本地服务。") }
    }

    func receive(_ event: [String: Any], _ child: Process) {
        timeout?.cancel()
        switch event["event"] as? String {
        case "setup":
            let username = event["username"] as? String ?? "admin"
            let dialog = NSAlert()
            dialog.messageText = "设置管理员密码"
            dialog.informativeText = "首次使用，请为账号 \(username) 设置 12 至 256 个字符的密码。"
            let password = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 300, height: 24))
            dialog.accessoryView = password
            dialog.addButton(withTitle: "继续")
            dialog.addButton(withTitle: "退出")
            dialog.window.initialFirstResponder = password
            while dialog.runModal() == .alertFirstButtonReturn {
                if (12...256).contains(password.stringValue.unicodeScalars.count) {
                    send(["password": password.stringValue])
                    armTimeout(child)
                    return
                }
                dialog.informativeText = "密码长度需要在 12 至 256 个字符之间。"
            }
            NSApp.terminate(nil)
        case "modelProgress":
            showModelProgress(event)
        case "modelChoose":
            chooseModel(event)
        case "modelDownload":
            confirmDownload(event)
        case "modelUpgrade":
            let dialog = NSAlert()
            dialog.messageText = "更新 Ollama"
            dialog.informativeText = event["message"] as? String ?? ""
            dialog.addButton(withTitle: "使用随包版本")
            dialog.addButton(withTitle: "取消")
            send(["action": dialog.runModal() == .alertFirstButtonReturn ? "upgrade" : "skip"])
        case "modelError":
            let dialog = NSAlert()
            dialog.messageText = "本机模型尚未就绪"
            dialog.informativeText = event["message"] as? String ?? "请检查网络及磁盘空间。"
            dialog.addButton(withTitle: "重试")
            dialog.addButton(withTitle: "稍后设置 / 使用个人 API")
            if event["local"] as? Bool == true { dialog.addButton(withTitle: "选择文件夹…") }
            let answer = dialog.runModal()
            if answer == .alertThirdButtonReturn, let path = modelFolder(event) { send(["action": "folder", "directory": path]) }
            else { send(["action": answer == .alertSecondButtonReturn ? "skip" : "retry"]) }
        case "busy":
            if let pid = event["pid"] as? Int32, let owner = NSRunningApplication(processIdentifier: pid),
               owner.bundleIdentifier == Bundle.main.bundleIdentifier {
                owner.activate(options: [.activateAllWindows])
                NSApp.terminate(nil)
            } else { fail("该数据目录正在使用。请先关闭另一个实例。") }
        case "error":
            fail(event["message"] as? String ?? "本地服务初始化失败。")
        case "ready":
            guard let port = event["port"] as? Int, (1...65535).contains(port),
                  let url = URL(string: "http://127.0.0.1:\(port)/") else { fail("本地服务地址无效。"); return }
            openPage(url, child)
        default:
            fail("本地服务版本不兼容。")
        }
    }

    func openPage(_ url: URL, _ child: Process) {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        let page = WKWebView(frame: .zero, configuration: config)
        modelMenu.isEnabled = true
        modelStatus = nil
        modelProgress = nil
        web = page
        origin = url
        page.navigationDelegate = self
        page.uiDelegate = self
        let cookie = HTTPCookie(properties: [.name: "desktop_session", .value: token,
                                              .domain: "127.0.0.1", .path: "/", .init("HttpOnly"): "TRUE"])!
        config.websiteDataStore.httpCookieStore.setCookie(cookie) {
            guard self.backend === child else { return }
            self.window.contentView = page
            page.load(URLRequest(url: url))
        }
    }

    func fail(_ message: String) {
        stopBackend()
        status(message, retry: true)
    }

    func stopBackend() {
        timeout?.cancel()
        let child = backend
        backend = nil
        try? input?.close()
        input = nil
        if let child, child.isRunning {
            // Python observes EOF, drains requests, and enforces its own deadline.
            DispatchQueue.global().asyncAfter(deadline: .now() + 8) {
                if child.isRunning { kill(child.processIdentifier, SIGKILL) }
            }
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopping = true
        stopBackend()
        for entry in downloads.values { try? files.removeItem(at: entry.temporary.deletingLastPathComponent()) }
    }

    func trusted(_ url: URL?) -> Bool {
        guard let url, let origin else { return false }
        return url.scheme == origin.scheme && url.host == origin.host && url.port == origin.port
    }

    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let target = action.targetFrame, let url = action.request.url else { decisionHandler(.cancel); return }
        if action.shouldPerformDownload && action.sourceFrame.isMainFrame && url.scheme == "blob"
            && url.absoluteString.hasPrefix("blob:" + (origin?.absoluteString ?? "#")) {
            decisionHandler(.download)
        } else if target.isMainFrame {
            decisionHandler(trusted(url) && action.sourceFrame.isMainFrame ? .allow : .cancel)
        } else {
            decisionHandler(["about:blank", "about:srcdoc"].contains(url.absoluteString) ? .allow : .cancel)
        }
    }

    func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if (error as NSError).code != NSURLErrorCancelled { fail("页面加载失败。\n\(error.localizedDescription)") }
    }

    func webViewWebContentProcessDidTerminate(_ view: WKWebView) { fail("窗口内容进程已退出。") }

    func webView(_ view: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = (suggestedFilename as NSString).lastPathComponent
        panel.beginSheetModal(for: window) { answer in
            guard answer == .OK, let destination = panel.url else { completionHandler(nil); return }
            let dir = self.files.temporaryDirectory.appendingPathComponent(UUID().uuidString)
            do {
                try self.files.createDirectory(at: dir, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
                let temp = dir.appendingPathComponent("export")
                self.downloads[download] = (temp, destination)
                completionHandler(temp)
            } catch { completionHandler(nil); self.alert(error.localizedDescription) }
        }
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let item = downloads.removeValue(forKey: download) else { return }
        defer { try? files.removeItem(at: item.temporary.deletingLastPathComponent()) }
        do {
            if files.fileExists(atPath: item.destination.path) {
                _ = try files.replaceItemAt(item.destination, withItemAt: item.temporary)
            } else { try files.moveItem(at: item.temporary, to: item.destination) }
        } catch { alert("导出失败。\n\(error.localizedDescription)") }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        if let item = downloads.removeValue(forKey: download) {
            try? files.removeItem(at: item.temporary.deletingLastPathComponent())
            alert("导出失败。\n\(error.localizedDescription)")
        }
    }

    func alert(_ message: String) {
        let dialog = NSAlert()
        dialog.messageText = message
        dialog.addButton(withTitle: "好")
        dialog.runModal()
    }

    func webView(_ view: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping ([URL]?) -> Void) {
        guard frame.isMainFrame && trusted(frame.request.url) else { completionHandler(nil); return }
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = false
        panel.beginSheetModal(for: window) { completionHandler($0 == .OK ? panel.urls : nil) }
    }

    func webView(_ view: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping () -> Void) {
        if frame.isMainFrame && trusted(frame.request.url) { alert(message) }
        completionHandler()
    }

    func webView(_ view: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (Bool) -> Void) {
        guard frame.isMainFrame && trusted(frame.request.url) else { completionHandler(false); return }
        let dialog = NSAlert()
        dialog.messageText = message
        dialog.addButton(withTitle: "确定")
        dialog.addButton(withTitle: "取消")
        completionHandler(dialog.runModal() == .alertFirstButtonReturn)
    }

    func webView(_ view: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        guard frame.isMainFrame && trusted(frame.request.url) else { completionHandler(nil); return }
        let dialog = NSAlert()
        dialog.messageText = prompt
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 300, height: 24))
        field.stringValue = defaultText ?? ""
        dialog.accessoryView = field
        dialog.addButton(withTitle: "确定")
        dialog.addButton(withTitle: "取消")
        dialog.window.initialFirstResponder = field
        completionHandler(dialog.runModal() == .alertFirstButtonReturn ? field.stringValue : nil)
    }
}

signal(SIGPIPE, SIG_IGN)
let app = NSApplication.shared
let desktop = Desktop()
app.setActivationPolicy(.regular)
app.delegate = desktop
app.run()
