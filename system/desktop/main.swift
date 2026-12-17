import AppKit
import ServiceManagement

struct TaskItem: Decodable {
    let id: String
    let title: String
    let kind: String
    let unseen: Bool
    let question: Bool
    let last_event_ts: Double
    let snippet: String
    let source_name: String?
}

struct BoardSummary: Decodable {
    let pending: Int
    let waiting: Int
    let done: Int
    let running: Int
    let action: Int
    let cleared_today: Int
    let progress: Double
}

struct Board: Decodable {
    let items: [TaskItem]
    let summary: BoardSummary
}

func logLine(_ s: String) {
    let p = NSHomeDirectory() + "/Library/Logs/wbtaskboard-menubar.log"
    let line = ISO8601DateFormatter().string(from: Date()) + " " + s + "\n"
    if let fh = FileHandle(forWritingAtPath: p) {
        fh.seekToEndOfFile()
        fh.write(line.data(using: .utf8)!)
        fh.closeFile()
    } else {
        try? line.write(toFile: p, atomically: true, encoding: .utf8)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    var statusItem: NSStatusItem!
    var timer: Timer?
    var board: Board?
    var lastSpawn = Date(timeIntervalSince1970: 0)
    let apiURL = URL(string: "http://127.0.0.1:8790/api/board")!
    let boardURL = URL(string: "http://127.0.0.1:8790/")!
    let serverPath = NSHomeDirectory() + "/Documents/wb-taskboard/server.py"

    func applicationDidFinishLaunching(_ notification: Notification) {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem.button?.image = makeIcon(progress: 0, number: 0, dim: true)
        statusItem.button?.toolTip = "WorkBuddy 任务看板"
        let m = NSMenu()
        m.delegate = self
        m.autoenablesItems = false
        statusItem.menu = m
        statusItem.autosaveName = "com.ilenia.taskboard.item"
        logLine("launched: status item created visible=\(statusItem.isVisible)")
        fetch()
        timer = Timer.scheduledTimer(withTimeInterval: 8, repeats: true) { [weak self] _ in
            self?.fetch()
        }
        if #available(macOS 14.0, *) {
            timer?.tolerance = 2
        }
    }

    func makeIcon(progress: Double, number: Int, dim: Bool) -> NSImage {
        let size = NSSize(width: 21, height: 21)
        let img = NSImage(size: size)
        img.lockFocus()
        let c = NSPoint(x: 10.5, y: 10.5)
        let r: CGFloat = 7.4
        let trackAlpha: CGFloat = dim ? 0.35 : 0.3

        let track = NSBezierPath()
        track.appendArc(withCenter: c, radius: r, startAngle: 0, endAngle: 360)
        track.lineWidth = 2.3
        NSColor.black.withAlphaComponent(trackAlpha).setStroke()
        track.stroke()

        let p = max(0, min(1, progress))
        if p > 0.001 && !dim {
            let arc = NSBezierPath()
            arc.appendArc(withCenter: c, radius: r, startAngle: 90, endAngle: 90 - 360 * CGFloat(p), clockwise: true)
            arc.lineWidth = 2.3
            arc.lineCapStyle = .round
            NSColor.black.setStroke()
            arc.stroke()
        }

        let label: String
        if dim {
            label = "–"
        } else if number > 99 {
            label = "99+"
        } else {
            label = "\(number)"
        }
        let fs: CGFloat = label.count > 2 ? 6.5 : (label.count == 2 ? 8 : 9.5)
        let str = NSAttributedString(string: label, attributes: [
            .font: NSFont.monospacedDigitSystemFont(ofSize: fs, weight: .bold),
            .foregroundColor: NSColor.black
        ])
        let sz = str.size()
        str.draw(at: NSPoint(x: c.x - sz.width / 2, y: c.y - sz.height / 2 + 0.3))
        img.unlockFocus()
        img.isTemplate = true
        return img
    }

    func ensureServer() {
        if Date().timeIntervalSince(lastSpawn) < 30 { return }
        lastSpawn = Date()
        guard FileManager.default.fileExists(atPath: serverPath) else { return }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        p.arguments = [serverPath, "8790"]
        p.currentDirectoryURL = URL(fileURLWithPath: NSHomeDirectory() + "/Documents/wb-taskboard")
        var env: [String: String] = [
            "HOME": NSHomeDirectory(),
            "PATH": "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "LANG": "zh_CN.UTF-8",
            "TMPDIR": NSTemporaryDirectory()
        ]
        if let l = ProcessInfo.processInfo.environment["LC_ALL"] { env["LC_ALL"] = l }
        p.environment = env
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        p.standardInput = FileHandle.nullDevice
        do {
            try p.run()
            logLine("spawned server pid=\(p.processIdentifier)")
        } catch {
            logLine("spawn failed: \(error)")
        }
    }

    func fetch() {
        var req = URLRequest(url: apiURL)
        req.timeoutInterval = 2.5
        req.cachePolicy = .reloadIgnoringLocalCacheData
        URLSession.shared.dataTask(with: req) { [weak self] data, _, _ in
            DispatchQueue.main.async {
                guard let self = self else { return }
                if let d = data, let b = try? JSONDecoder().decode(Board.self, from: d) {
                    self.board = b
                    self.apply(b)
                    logLine("fetched pending=\(b.summary.pending) progress=\(b.summary.progress)")
                } else {
                    self.board = nil
                    self.apply(nil)
                    self.ensureServer()
                }
            }
        }.resume()
    }

    func apply(_ b: Board?) {
        if let b = b {
            let s = b.summary
            statusItem.button?.image = makeIcon(progress: s.progress, number: s.pending, dim: false)
            statusItem.button?.toolTip = "\(s.pending) 件等你处理 · \(s.running) 个在跑 · 今日已清 \(s.cleared_today) 件"
        } else {
            statusItem.button?.image = makeIcon(progress: 0, number: 0, dim: true)
            statusItem.button?.toolTip = "看板服务没连上，正在重试…"
        }
    }

    func relTime(_ ms: Double) -> String {
        let d = max(0, Date().timeIntervalSince1970 - ms / 1000)
        if d < 60 { return "刚刚" }
        if d < 3600 { return "\(Int(d / 60)) 分钟前" }
        if d < 86400 { return "\(Int(d / 3600)) 小时前" }
        return "\(Int(d / 86400)) 天前"
    }

    func isRunning(_ x: TaskItem) -> Bool {
        return x.kind == "running" || x.kind == "stalled"
    }

    func isWaiting(_ x: TaskItem) -> Bool {
        if x.kind == "waiting_choice" { return true }
        if x.kind == "question" {
            let fresh = Date().timeIntervalSince1970 * 1000 - x.last_event_ts < 36 * 3600 * 1000
            return x.unseen || fresh
        }
        return false
    }

    func addHeader(_ menu: NSMenu, _ text: String) {
        let it = NSMenuItem(title: text, action: nil, keyEquivalent: "")
        it.isEnabled = false
        it.attributedTitle = NSAttributedString(string: text, attributes: [
            .font: NSFont.systemFont(ofSize: 11.5, weight: .semibold),
            .foregroundColor: NSColor.secondaryLabelColor
        ])
        menu.addItem(it)
    }

    func addTask(_ menu: NSMenu, _ x: TaskItem) {
        let title = x.title.count > 26 ? String(x.title.prefix(26)) + "…" : x.title
        let it = NSMenuItem(title: title, action: #selector(openBoard), keyEquivalent: "")
        it.target = self
        let s = NSMutableAttributedString(string: title, attributes: [
            .font: NSFont.systemFont(ofSize: 13),
            .foregroundColor: NSColor.labelColor
        ])
        let src = x.source_name ?? "WorkBuddy"
        s.append(NSAttributedString(string: "  " + src + " · " + relTime(x.last_event_ts), attributes: [
            .font: NSFont.systemFont(ofSize: 11),
            .foregroundColor: NSColor.tertiaryLabelColor
        ]))
        it.attributedTitle = s
        it.toolTip = "[" + src + "] " + x.snippet
        menu.addItem(it)
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        guard let b = board else {
            addHeader(menu, "看板服务没连上")
            menu.addItem(withTitle: "重新连接", action: #selector(refreshNow), keyEquivalent: "").target = self
            menu.addItem(.separator())
            addFooter(menu)
            return
        }
        let s = b.summary
        addHeader(menu, "\(s.pending) 件等你处理 · \(s.running) 个在跑 · 今日已清 \(s.cleared_today) 件")
        menu.addItem(.separator())

        // 与网页看板一致：等你确认 → 去跟进 → 正在跑 → 刚完成 · 还没看
        let waiting = b.items.filter { isWaiting($0) }
        let action = b.items.filter { $0.kind == "action" }
        let running = b.items.filter { isRunning($0) }
        let done = b.items.filter { $0.kind == "done" }

        if !waiting.isEmpty {
            addHeader(menu, "等你确认 · \(waiting.count)")
            waiting.prefix(6).forEach { addTask(menu, $0) }
            menu.addItem(.separator())
        }
        if !action.isEmpty {
            addHeader(menu, "去跟进 · \(action.count)")
            action.prefix(6).forEach { addTask(menu, $0) }
            menu.addItem(.separator())
        }
        if !running.isEmpty {
            addHeader(menu, "正在跑 · \(running.count)")
            running.prefix(4).forEach { addTask(menu, $0) }
            menu.addItem(.separator())
        }
        if !done.isEmpty {
            addHeader(menu, "刚完成 · 还没看 · \(done.count)")
            done.prefix(6).forEach { addTask(menu, $0) }
            menu.addItem(.separator())
        }
        if running.isEmpty && waiting.isEmpty && done.isEmpty && action.isEmpty {
            addHeader(menu, "都清完了，没有要你处理的")
            menu.addItem(.separator())
        }
        addFooter(menu)
    }

    func addFooter(_ menu: NSMenu) {
        let open = NSMenuItem(title: "打开完整看板", action: #selector(openBoard), keyEquivalent: "o")
        open.target = self
        menu.addItem(open)
        let rf = NSMenuItem(title: "立即刷新", action: #selector(refreshNow), keyEquivalent: "r")
        rf.target = self
        menu.addItem(rf)
        let login = NSMenuItem(title: "登录时自动启动", action: #selector(toggleLogin), keyEquivalent: "")
        login.target = self
        login.state = (SMAppService.mainApp.status == .enabled) ? .on : .off
        menu.addItem(login)
        menu.addItem(.separator())
        let q = NSMenuItem(title: "退出菜单栏图标", action: #selector(quitApp), keyEquivalent: "q")
        q.target = self
        menu.addItem(q)
    }

    @objc func openBoard() {
        NSWorkspace.shared.open(boardURL)
    }

    @objc func refreshNow() {
        fetch()
    }

    @objc func toggleLogin() {
        let svc = SMAppService.mainApp
        do {
            if svc.status == .enabled {
                try svc.unregister()
            } else {
                try svc.register()
            }
        } catch {
            logLine("login item error: \(error)")
            let alert = NSAlert()
            alert.messageText = "设置开机自启失败"
            alert.informativeText = "把「任务看板」拖进 /Applications 文件夹后再试一次。\n\(error.localizedDescription)"
            alert.runModal()
        }
    }

    @objc func quitApp() {
        NSApp.terminate(nil)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
