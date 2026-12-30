import Cocoa
import FlutterMacOS
import WebKit

final class Lab: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    let flutter = FlutterViewController()
    let window = NSWindow(contentRect: NSMakeRect(0, 0, 1120, 760),
                          styleMask: [.titled, .resizable, .closable, .miniaturizable],
                          backing: .buffered, defer: false)
    var channel: FlutterMethodChannel?
    var web: WKWebView!
    var port: Int?
    let retired = NSHashTable<WKWebView>.weakObjects()
    let stress = ProcessInfo.processInfo.environment["LAD_STRESS"] == "1"
    func replaceWebView() {
        let previous = web!
        let parent = previous.superview!
        previous.stopLoading()
        previous.navigationDelegate = nil
        previous.removeFromSuperview()
        retired.add(previous)
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .nonPersistent()
        cfg.preferences.javaScriptCanOpenWindowsAutomatically = false
        web = WKWebView(frame: .zero, configuration: cfg)
        web.navigationDelegate = self
        web.translatesAutoresizingMaskIntoConstraints = false
        parent.addSubview(web)
        NSLayoutConstraint.activate([
            web.leadingAnchor.constraint(equalTo: flutter.view.trailingAnchor),
            web.trailingAnchor.constraint(equalTo: parent.trailingAnchor),
            web.topAnchor.constraint(equalTo: parent.topAnchor),
            web.bottomAnchor.constraint(equalTo: parent.bottomAnchor)
        ])
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        let parent = NSViewController()
        parent.view = NSView(frame: window.contentView!.bounds)
        parent.addChild(flutter)
        window.contentViewController = parent
        let left = flutter.view
        for panel in [left, web!] {
            panel.translatesAutoresizingMaskIntoConstraints = false
            parent.view.addSubview(panel)
            NSLayoutConstraint.activate([
                panel.topAnchor.constraint(equalTo: parent.view.topAnchor),
                panel.bottomAnchor.constraint(equalTo: parent.view.bottomAnchor)
            ])
        }
        NSLayoutConstraint.activate([
            left.widthAnchor.constraint(equalToConstant: 322),
            left.leadingAnchor.constraint(equalTo: parent.view.leadingAnchor),
            web.leadingAnchor.constraint(equalTo: left.trailingAnchor),
            web.trailingAnchor.constraint(equalTo: parent.view.trailingAnchor)
        ])
        channel = FlutterMethodChannel(name: "legalai/lab", binaryMessenger: flutter.engine.binaryMessenger)
        channel?.setMethodCallHandler { [weak self] call, reply in
            guard let self else { return }
            if self.stress && call.method == "cycle", let i = call.arguments as? Int {
                if i < 100 {
                    if i % 10 == 0 {
                        // Interrupt a real navigation before replacing its view.
                        self.web.reload()
                        self.web.stopLoading()
                    }
                    self.replaceWebView()
                    if i % 2 == 0 {
                        self.window.setContentSize(NSSize(width: i % 4 == 0 ? 712 : 1060, height: 640))
                    }
                }
                reply(self.retired.allObjects.count)
            } else if call.method == "open", let str = call.arguments as? String, let url = URL(string: str),
               url.scheme == "http", url.host == "127.0.0.1", let p = url.port,
               self.port == nil || self.port == p {
                self.port = p
                self.web.load(URLRequest(url: url))
                reply(nil)
            } else if call.method == "capture", let i = call.arguments as? Int, (0..<6).contains(i) {
                self.web.takeSnapshot(with: nil) { image, _ in
                    guard let data = image?.tiffRepresentation,
                          let png = NSBitmapImageRep(data: data)?.representation(using: .png, properties: [:]),
                          (try? png.write(to: URL(fileURLWithPath: "dist/m1/workspace-\(i).png"))) != nil else {
                        reply(FlutterError(code:"snapshot", message:nil, details:nil))
                        return
                    }
                    reply(nil)
                }
            } else { reply(FlutterMethodNotImplemented) }
        }
        window.title = "LegalAIDebate · M1"
        window.minSize = NSSize(width: 712, height: 520)
        window.isReleasedWhenClosed = false
        window.center()
        if stress || ProcessInfo.processInfo.environment["LAD_RECOVER"] == "1" {
            window.orderBack(nil)
        } else {
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        }
        // Capture just this lab's WKWebView. No desktop/screen recording access.
        if let folder = ProcessInfo.processInfo.environment["LAD_FRAMES"] {
            var index = 0
            var pending = false
            Timer.scheduledTimer(withTimeInterval: 0.125, repeats: true) { [weak self] _ in
                guard let self, self.port != nil, !pending, index < 240 else { return }
                pending = true
                let options = WKSnapshotConfiguration()
                options.snapshotWidth = 399
                self.web.takeSnapshot(with: options) { image, _ in
                    defer { pending = false }
                    guard let data = image?.tiffRepresentation,
                          let jpg = NSBitmapImageRep(data: data)?.representation(using: .jpeg, properties: [.compressionFactor: 0.9]) else { return }
                    let path = URL(fileURLWithPath: folder).appendingPathComponent(String(format:"%04d.jpg", index))
                    try? jpg.write(to: path)
                    index += 1
                }
            }
        }
    }

    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, let target = action.targetFrame else {
            decisionHandler(.cancel)
            return
        }
        let valid = target.isMainFrame ?
            (url.scheme == "http" && url.host == "127.0.0.1" && url.port == port && url.path.hasPrefix("/view/")) :
            ["about:srcdoc", "about:blank"].contains(url.absoluteString)
        decisionHandler(valid ? .allow : .cancel)
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
// The standalone runner has no MainMenu.xib. Route editing to the focused view.
let menu = NSMenu()
let applicationMenu = NSMenu(title: "LegalAI Lab")
applicationMenu.addItem(withTitle: "退出 LegalAI Lab", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
menu.addItem(withTitle: applicationMenu.title, action: nil, keyEquivalent: "").submenu = applicationMenu
let edit = NSMenu(title: "编辑")
edit.addItem(withTitle: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
edit.addItem(withTitle: "重做", action: Selector(("redo:")), keyEquivalent: "Z")
edit.addItem(.separator())
edit.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
edit.addItem(withTitle: "复制", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
edit.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
edit.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
menu.addItem(withTitle: edit.title, action: nil, keyEquivalent: "").submenu = edit
app.mainMenu = menu
let delegate = Lab()
app.delegate = delegate
app.run()
