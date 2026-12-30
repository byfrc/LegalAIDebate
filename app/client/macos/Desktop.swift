import Cocoa
import FlutterMacOS
import WebKit
import UniformTypeIdentifiers

@main
final class Desktop: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate {
    static func main() {
        let app = NSApplication.shared
        let delegate = Desktop()
        app.delegate = delegate
        app.setActivationPolicy(.regular)
        withExtendedLifetime(delegate) { app.run() }
    }
    let flutter = FlutterViewController()
    let window = NSWindow(contentRect:NSMakeRect(0,0,1190,790),styleMask:[.titled,.resizable,.closable,.miniaturizable], backing:.buffered, defer:false)
    var channel: FlutterMethodChannel!
    var web: WKWebView!
    var split: NSLayoutConstraint!
    var webTop: NSLayoutConstraint!
    var leftEdge: NSLayoutConstraint!
    var port: Int?
    var previewWindow: NSWindow?
    var previewPort: Int?
    var preview: WKWebView?
    func discardPreview() {
        previewPort = nil
        preview?.stopLoading()
        preview?.navigationDelegate = nil
        previewWindow?.contentView = nil
        previewWindow?.close()
        previewWindow = nil
        preview = nil
    }
    func applicationDidFinishLaunching(_ notification: Notification) {
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .nonPersistent()
        cfg.preferences.javaScriptCanOpenWindowsAutomatically = false
        web = WKWebView(frame:.zero, configuration:cfg)
        web.navigationDelegate = self
        let parent = NSViewController()
        parent.view = NSView(frame:window.contentView!.bounds)
        parent.addChild(flutter)
        window.contentViewController = parent
        let left = flutter.view
        for view in [left,web!] {
            view.translatesAutoresizingMaskIntoConstraints = false
            parent.view.addSubview(view)
            view.bottomAnchor.constraint(equalTo:parent.view.bottomAnchor).isActive=true
        }
        split = web.widthAnchor.constraint(equalToConstant:0)
        webTop=web.topAnchor.constraint(equalTo:parent.view.topAnchor)
        leftEdge=left.trailingAnchor.constraint(equalTo:web.leadingAnchor)
        NSLayoutConstraint.activate([left.leadingAnchor.constraint(equalTo:parent.view.leadingAnchor),
            left.topAnchor.constraint(equalTo:parent.view.topAnchor),webTop,leftEdge,
            web.trailingAnchor.constraint(equalTo:parent.view.trailingAnchor),split])
        channel = FlutterMethodChannel(name:"legalai/desktop",binaryMessenger:flutter.engine.binaryMessenger)
        channel.setMethodCallHandler { [weak self] call,reply in
            guard let self else {return}
            switch call.method {
            case "language":
                let en=call.arguments as? Bool == true
                let names = ["new": en ? "New Chat":"新对话", "models": en ? "Select local model…":"选择本机模型…", "data": en ? "Open data folder":"打开数据目录"]
                for item in NSApp.mainMenu?.items.first?.submenu?.items ?? [] {
                    if let key=item.representedObject as? String, let name=names[key] {item.title=name}
                    if item.action == #selector(NSApplication.terminate(_:)) {
                        item.title = en ? "Quit LegalAIDebate":"退出 LegalAIDebate"
                    }
                }
                if let edit=NSApp.mainMenu?.items.first(where:{$0.title=="编辑" || $0.title=="Edit"}) {
                    edit.title=en ? "Edit":"编辑"
                    edit.submenu?.title=edit.title
                    let labels=en ? ["Undo","Redo","Cut","Copy","Paste","Select All"]:["撤销","重做","剪切","复制","粘贴","全选"]
                    for (item,label) in zip(edit.submenu?.items ?? [],labels) { item.title=label }
                }
                self.window.title = Bundle.main.bundleIdentifier == "cn.legalaidebate.desktop" ? "LegalAIDebate" : (en ? "LegalAIDebate · Preview":"LegalAIDebate · 开发预览")
                reply(nil)
            case "split":
                let bounds=call.arguments as? [String:Double] ?? [:]
                let size=bounds["fraction"] ?? 0
                let full=size==1
                let fraction=full ? 1 : min(0.63,max(0,size))
                self.split.isActive = false
                self.leftEdge.isActive=false
                self.leftEdge=left.trailingAnchor.constraint(equalTo:full ? parent.view.trailingAnchor : self.web.leadingAnchor)
                self.webTop.constant=full ? (bounds["top"] ?? 0) : 0
                let leading=full ? (bounds["leading"] ?? 0) : 0
                self.leftEdge.isActive=true
                self.split = self.web.widthAnchor.constraint(equalTo:parent.view.widthAnchor,multiplier:fraction, constant:-leading)
                self.split.isActive = true
                self.web.isHidden = fraction == 0
                reply(nil)
            case "clear":
                self.port = nil
                self.web.stopLoading()
                self.web.loadHTMLString("",baseURL:nil)
                reply(nil)
            case "open":
                guard let s = call.arguments as? String, let url = URL(string:s),url.scheme=="http",url.host=="127.0.0.1",let p=url.port else {reply(FlutterError(code:"url",message:nil,details:nil));return}
                self.port = p
                self.web.load(URLRequest(url:url))
                reply(nil)
            case "preview":
                guard let address=call.arguments as? String, let url=URL(string:address),
                      url.scheme=="http", url.host=="127.0.0.1", let p=url.port, url.path.hasPrefix("/view/") else {
                    reply(FlutterError(code:"url",message:nil,details:nil));return
                }
                self.discardPreview()
                let cfg = WKWebViewConfiguration()
                cfg.websiteDataStore = .nonPersistent()
                cfg.preferences.javaScriptCanOpenWindowsAutomatically = false
                let view = WKWebView(frame:.zero,configuration:cfg)
                let pane = NSWindow(contentRect:NSMakeRect(0,0,580,680),
                    styleMask:[.titled,.closable,.resizable],backing:.buffered,defer:false)
                pane.title="工作台预览 · 模拟操作"
                pane.minSize=NSSize(width:320,height:300)
                pane.isReleasedWhenClosed=false
                pane.contentView=view
                pane.center()
                if let screen=self.window.screen {
                    pane.setFrameTopLeftPoint(NSPoint(x:screen.visibleFrame.maxX-pane.frame.width,
                                                       y:screen.visibleFrame.maxY))
                }
                view.navigationDelegate=self
                self.previewWindow=pane
                self.preview=view
                self.previewPort=p
                pane.orderFront(nil)
                view.load(URLRequest(url:url))
                reply(nil)
            #if STUDIO_FIXTURES
            case "fixtureLayout":
                parent.view.layoutSubtreeIfNeeded()
                reply(["width":self.web.frame.width / parent.view.frame.width,
                       "leading":self.web.frame.minX, "total":parent.view.frame.width,
                       "top":parent.view.frame.height - self.web.frame.height,
                       "hidden":self.web.isHidden,"page":self.web.url?.absoluteString ?? ""])
            case "fixtureSnapshot", "fixtureLiveSnapshot":
                let live=call.method=="fixtureLiveSnapshot"
                guard let view=live ? self.web : self.preview,
                      live ? !self.web.isHidden : self.previewWindow?.isVisible == true else {
                    reply(FlutterError(code:"missing-preview",message:nil,details:nil));return
                }
                view.takeSnapshot(with:nil) { image, error in
                    guard let data=image?.tiffRepresentation,
                          let png=NSBitmapImageRep(data:data)?.representation(using:.png, properties:[:]) else {
                        reply(FlutterError(code:"snapshot",message:error?.localizedDescription,details:nil));return
                    }
                    reply(FlutterStandardTypedData(bytes:png))
                }
            #endif
            case "previewStyle":
                guard let view=self.preview, self.previewWindow?.isVisible == true,
                      let args=call.arguments as? [String:Any] else {reply(false);return}
                view.callAsyncJavaScript("window.refreshPreviewStyle(page, checks); return true;",
                    arguments:args,in:nil,in:.page) { result in
                    switch result {case .success: reply(true);case .failure: reply(false)}
                }
            case "discardPreview":
                self.discardPreview()
                reply(nil)
            case "save":
                let panel = NSSavePanel()
                panel.nameFieldStringValue = call.arguments as? String ?? "导出.txt"
                panel.beginSheetModal(for:self.window){status in reply(status == .OK ? panel.url?.path : nil)}
            case "images", "attachments":
                let panel=NSOpenPanel()
                panel.allowsMultipleSelection=true
                var types: [UTType] = [.jpeg,.png,.webP]
                if call.method == "attachments" {
                    types += ["pdf","docx","xlsx","pptx","txt","md","csv"].compactMap { UTType(filenameExtension: $0) }
                }
                panel.allowedContentTypes=types
                panel.beginSheetModal(for:self.window){status in
                    reply(status == .OK ? panel.urls.map{$0.path} : [])
                }
            case "file","folder":
                let panel = NSOpenPanel()
                panel.canChooseDirectories = call.method=="folder"
                panel.canChooseFiles = !panel.canChooseDirectories
                panel.beginSheetModal(for:self.window){status in reply(status == .OK ? panel.url?.path : nil)}
            default:reply(FlutterMethodNotImplemented)
            }
        }
        DesktopDropPlugin.register(with:flutter.registrar(forPlugin:"DesktopDropPlugin"))
        PasteboardPlugin.register(with:flutter.registrar(forPlugin:"PasteboardPlugin"))
        let menu = NSMenu()
        let app = NSMenu(title:"LegalAIDebate")
        for (text,key,action) in [("新对话","k","new"),("选择本机模型…",",","models"),("打开数据目录","","data")] {
            let item = app.addItem(withTitle:text,action:#selector(command(_:)),keyEquivalent:key)
            item.target=self
            item.representedObject=action
        }
        app.addItem(.separator())
        app.addItem(withTitle:"退出 LegalAIDebate",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q")
        menu.addItem(withTitle:app.title,action:nil,keyEquivalent:"").submenu=app
        let edit = NSMenu(title:"编辑")
        for (text,key,selector) in [("撤销","z","undo:"),("重做","Z","redo:"),("剪切","x","cut:"),("复制","c","copy:"),("粘贴","v","paste:"),("全选","a","selectAll:")] {
            if key == "v" {
                let paste = edit.addItem(withTitle:text, action:#selector(pasteSelection(_:)), keyEquivalent:key)
                paste.target = self
            } else {
                edit.addItem(withTitle:text, action:Selector(selector),keyEquivalent:key)
            }
        }
        menu.addItem(withTitle:edit.title,action:nil,keyEquivalent:"").submenu=edit
        NSApp.mainMenu=menu
        window.title="LegalAIDebate · 开发预览"
        window.minSize=NSSize(width:900,height:600)
        window.delegate=self
        window.isReleasedWhenClosed=false
        if let area = (NSScreen.main ?? window.screen)?.visibleFrame {
            // Size the entire frame, including the title bar, within the usable desktop.
            let width = min(area.width, max(900, min(1600, (area.width * 0.94).rounded())))
            let height = min(area.height, max(600, min(1040, (area.height * 0.96).rounded())))
            window.minSize = NSSize(width: min(900, width), height: min(600, height))
            window.setFrame(NSRect(x: (area.midX - width / 2).rounded(),
                                   y: (area.midY - height / 2).rounded(),
                                   width: width, height: height), display: false)
        } else {
            window.center()
        }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps:true)
    }
    @objc func pasteSelection(_ sender:NSMenuItem) {
        func standardPaste(){ NSApp.sendAction(#selector(NSText.paste(_:)), to:nil, from:sender) }
        guard let view = window.firstResponder as? NSView, !view.isDescendant(of:web)
        else { standardPaste(); return }
        let pasteboard = NSPasteboard.general
        let files = pasteboard.readObjects(forClasses: [NSURL.self],
            options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
        if !files.isEmpty {
            channel.invokeMethod("pasteFiles", arguments:files.map { $0.path }) { result in
                if (result as? Bool) != true { standardPaste() }
            }
            return
        }
        guard pasteboard.availableType(from:[.png,.tiff]) != nil else { standardPaste(); return }
        channel.invokeMethod("pasteImage", arguments:nil) { result in
            if (result as? Bool) != true { standardPaste() }
        }
    }
    @objc func command(_ sender:NSMenuItem){channel.invokeMethod(sender.representedObject as! String,arguments:nil)}
    func webView(_ view:WKWebView,decidePolicyFor action:WKNavigationAction,decisionHandler:@escaping(WKNavigationActionPolicy)->Void){
        guard let url=action.request.url,let frame=action.targetFrame else{decisionHandler(.cancel);return}
        let port = view === preview ? previewPort : self.port
        let ok = frame.isMainFrame ? (port == nil ? url.absoluteString=="about:blank" :
            url.scheme=="http" && url.host=="127.0.0.1" && url.port==port && url.path.hasPrefix("/view/"))
            : ["about:srcdoc","about:blank"].contains(url.absoluteString)
        decisionHandler(ok ? .allow : .cancel)
    }
    func windowWillClose(_ notification:Notification) {
        if notification.object as? NSWindow === window { discardPreview() }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool{true}
}
