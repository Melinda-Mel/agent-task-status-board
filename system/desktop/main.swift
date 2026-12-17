import AppKit
import ServiceManagement

// MARK: - 配色（UI 专用，不涉及任何数据逻辑）
func uiRGB(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat, _ a: CGFloat = 1) -> NSColor {
    return NSColor(srgbRed: r / 255, green: g / 255, blue: b / 255, alpha: a)
}

func uiTint(_ key: String) -> (CGFloat, CGFloat, CGFloat) {
    switch key {
    case "waiting": return (217, 119, 6)
    case "running": return (59, 130, 246)
    case "done":    return (15, 118, 110)
    case "action":  return (139, 92, 246)
    default:        return (0, 0, 0)
    }
}

func uiText(_ key: String, zero: Bool = false) -> NSColor {
    if zero { return uiRGB(156, 163, 175) }
    switch key {
    case "waiting": return uiRGB(180, 83, 9)
    case "running": return uiRGB(37, 99, 235)
    case "done":    return uiRGB(15, 118, 110)
    case "action":  return uiRGB(124, 58, 237)
    default:        return uiRGB(156, 163, 175)
    }
}

func uiBG(_ key: String, alpha: CGFloat, zero: Bool = false) -> NSColor {
    if zero { return uiRGB(0, 0, 0, 0.05) }
    let t = uiTint(key)
    return uiRGB(t.0, t.1, t.2, alpha)
}

func uiCentered(_ text: String, font: NSFont, color: NSColor, centerX: CGFloat, y: CGFloat) {
    let a = NSAttributedString(string: text, attributes: [.font: font, .foregroundColor: color])
    a.draw(at: NSPoint(x: centerX - a.size().width / 2, y: y))
}

// MARK: - 顶部统计：三组等宽居中，圆形数字 + 下方标签
final class SummaryView: NSView {
    private let waiting: Int
    private let running: Int
    private let done: Int
    private let updateText: String?

    init(waiting: Int, running: Int, done: Int, updateText: String?) {
        self.waiting = waiting
        self.running = running
        self.done = done
        self.updateText = updateText
        super.init(frame: NSRect(x: 0, y: 0, width: 360, height: 112))
        autoresizingMask = [.width]
    }
    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override var isFlipped: Bool { true }
    override var intrinsicContentSize: NSSize { NSSize(width: 360, height: 112) }

    override func draw(_ dirtyRect: NSRect) {
        // 统计三圆正上方居中的更新时间（12px 正文色，比灰色明显）
        if let u = updateText {
            uiCentered(u, font: NSFont.systemFont(ofSize: 12),
                       color: NSColor.labelColor, centerX: bounds.width / 2, y: 6)
        }
        let groups: [(String, Int, String)] = [
            ("等你确认", waiting, "waiting"),
            ("正在跑", running, "running"),
            ("刚完成·还没看", done, "done")
        ]
        let colW: CGFloat = 84
        let gap: CGFloat = 8
        let left = (bounds.width - (3 * colW + 2 * gap)) / 2
        let circleY: CGFloat = 28
        let diameter: CGFloat = 52

        for (i, group) in groups.enumerated() {
            let cx = left + CGFloat(i) * (colW + gap) + colW / 2
            let count = group.1
            let zero = count == 0
            let circleRect = NSRect(x: cx - diameter / 2, y: circleY, width: diameter, height: diameter)
            uiBG(group.2, alpha: 0.14, zero: zero).setFill()
            NSBezierPath(ovalIn: circleRect).fill()

            let numFont = NSFont.systemFont(ofSize: 22, weight: .heavy)
            let num = NSAttributedString(string: "\(count)", attributes: [
                .font: numFont, .foregroundColor: uiText(group.2, zero: zero)
            ])
            let ns = num.size()
            num.draw(at: NSPoint(x: cx - ns.width / 2,
                                 y: circleRect.minY + (diameter - ns.height) / 2))

            uiCentered(group.0, font: NSFont.systemFont(ofSize: 11, weight: .bold),
                       color: uiText(group.2, zero: zero),
                       centerX: cx, y: circleRect.maxY + 4)
        }
    }
}

// MARK: - 分区标题：整行浅色条（数量 + 名称，基线对齐）
final class SectionHeaderView: NSView {
    private let count: Int
    private let name: String
    private let key: String

    init(count: Int, name: String, key: String) {
        self.count = count
        self.name = name
        self.key = key
        super.init(frame: NSRect(x: 0, y: 0, width: 360, height: 46))
        autoresizingMask = [.width]
    }
    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override var isFlipped: Bool { true }
    override var intrinsicContentSize: NSSize { NSSize(width: 360, height: 46) }

    override func draw(_ dirtyRect: NSRect) {
        let bar = NSRect(x: 12, y: 14, width: bounds.width - 24, height: 32)
        uiBG(key, alpha: 0.10).setFill()
        NSBezierPath(roundedRect: bar, xRadius: 8, yRadius: 8).fill()

        let fg = uiText(key)
        let para = NSMutableParagraphStyle()
        para.minimumLineHeight = 18
        para.maximumLineHeight = 18
        let num = NSAttributedString(string: "\(count)", attributes: [
            .font: NSFont.systemFont(ofSize: 18, weight: .heavy),
            .foregroundColor: fg, .paragraphStyle: para
        ])
        let numX = bar.minX + 12
        let numY = bar.minY + 7
        num.draw(at: NSPoint(x: numX, y: numY))

        let title = NSAttributedString(string: name, attributes: [
            .font: NSFont.systemFont(ofSize: 13, weight: .bold),
            .foregroundColor: fg, .paragraphStyle: para
        ])
        title.draw(at: NSPoint(x: numX + num.size().width + 8, y: numY + 3))
    }
}

// MARK: - 底部「还有N条·打开看板查看全部」居中灰色提示
final class MoreHintView: NSView {
    private let text: String
    init(text: String) {
        self.text = text
        super.init(frame: NSRect(x: 0, y: 0, width: 360, height: 24))
        autoresizingMask = [.width]
    }
    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override var isFlipped: Bool { true }
    override var intrinsicContentSize: NSSize { NSSize(width: 360, height: 24) }

    override func draw(_ dirtyRect: NSRect) {
        let a = NSAttributedString(string: text, attributes: [
            .font: NSFont.systemFont(ofSize: 12),
            .foregroundColor: NSColor.tertiaryLabelColor
        ])
        let w = a.size().width
        a.draw(at: NSPoint(x: (bounds.width - w) / 2, y: 5))
    }
}

// MARK: - 底部「今日已清 N 件」右对齐
final class ClearedView: NSView {
    private let leftText: String?
    private let rightText: String
    init(left: String?, right: String) {
        self.leftText = left
        self.rightText = right
        super.init(frame: NSRect(x: 0, y: 0, width: 360, height: 24))
        autoresizingMask = [.width]
    }
    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override var isFlipped: Bool { true }
    override var intrinsicContentSize: NSSize { NSSize(width: 360, height: 24) }

    override func draw(_ dirtyRect: NSRect) {
        let attrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 11),
            .foregroundColor: NSColor.tertiaryLabelColor
        ]
        if let left = leftText {
            let l = NSAttributedString(string: left, attributes: attrs)
            l.draw(at: NSPoint(x: 20, y: 6))
        }
        let r = NSAttributedString(string: rightText, attributes: attrs)
        r.draw(at: NSPoint(x: bounds.width - 20 - r.size().width, y: 6))
    }
}

struct TaskItem: Decodable {
    let id: String
    let source: String?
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
    let updated: Double?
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

    func addSummary(_ menu: NSMenu, _ s: BoardSummary) {
        let it = NSMenuItem(title: "", action: nil, keyEquivalent: "")
        it.view = SummaryView(waiting: s.waiting, running: s.running, done: s.done,
                              updateText: updateText(s.updated))
        menu.addItem(it)
    }

    func addSectionHeader(_ menu: NSMenu, count: Int, name: String, key: String) {
        let it = NSMenuItem(title: "", action: nil, keyEquivalent: "")
        it.view = SectionHeaderView(count: count, name: name, key: key)
        menu.addItem(it)
    }

    // 无数据时的纯文字提示（沿用原逻辑）
    func addPlainHeader(_ menu: NSMenu, _ text: String) {
        let it = NSMenuItem(title: text, action: nil, keyEquivalent: "")
        it.isEnabled = false
        it.attributedTitle = NSAttributedString(string: text, attributes: [
            .font: NSFont.systemFont(ofSize: 12),
            .foregroundColor: NSColor.secondaryLabelColor
        ])
        menu.addItem(it)
    }

    // 来源对应的本机官方 App（取不到则只显示文字，不硬塞图标）
    func sourceAppPath(_ source: String?) -> String? {
        guard let s = source else { return nil }
        let home = NSHomeDirectory()
        let candidates: [String: [String]] = [
            "workbuddy":    ["/Applications/WorkBuddy.app"],
            "claude":       ["/Applications/Claude.app", home + "/Applications/Claude.app"],
            "antigravity":  ["/Applications/Antigravity.app", home + "/Applications/Antigravity (i18n).app"],
            "muse":         ["/Applications/Muse.app"],
            "doubao":       ["/Applications/豆包.app"],
            "grok":         ["/Applications/Grok Build.app"],
            "grokweb":      [home + "/Applications/Edge Apps.localized/Grok.app", "/Applications/Grok Build.app"],
            "grokbot":      ["/Applications/Grok Bot.app"],
            "dsh":          ["/Applications/DeepSeek Harness.app"]
        ]
        guard let paths = candidates[s] else { return nil }
        return paths.first { FileManager.default.fileExists(atPath: $0) }
    }

    // 没有本机官方 App 的来源（如 Codex / Dot）：首字母方块兜底，保证每行都有图标
    func fallbackIcon(_ label: String) -> NSImage {
        let size = NSSize(width: 17, height: 17)
        let img = NSImage(size: size)
        img.lockFocus()
        NSColor.controlAccentColor.withAlphaComponent(0.18).setFill()
        NSBezierPath(roundedRect: NSRect(origin: .zero, size: size), xRadius: 3.5, yRadius: 3.5).fill()
        let ch = String(label.prefix(1).uppercased())
        let a = NSAttributedString(string: ch, attributes: [
            .font: NSFont.boldSystemFont(ofSize: 11),
            .foregroundColor: NSColor.controlAccentColor
        ])
        let ts = a.size()
        a.draw(at: NSPoint(x: (size.width - ts.width) / 2, y: (size.height - ts.height) / 2))
        img.unlockFocus()
        return img
    }

    // 指定来源直接用图标文件（如 Dot 用 Codex 官方图标）
    func sourceIconFile(_ source: String?) -> String? {
        guard let s = source else { return nil }
        let files: [String: [String]] = [
            "dot": ["/Applications/ChatGPT.app/Contents/Resources/icon-codex-dark-color.png",
                    "/Applications/ChatGPT.app/Contents/Resources/icon-codex-light.png"]
        ]
        guard let ps = files[s] else { return nil }
        return ps.first { FileManager.default.fileExists(atPath: $0) }
    }

    func sourceIcon(_ source: String?, label: String) -> NSImage {
        if let file = sourceIconFile(source), let icon = NSImage(contentsOfFile: file) {
            icon.size = NSSize(width: 17, height: 17)
            return icon
        }
        if let path = sourceAppPath(source) {
            let icon = NSWorkspace.shared.icon(forFile: path)
            icon.size = NSSize(width: 17, height: 17)
            return icon
        }
        return fallbackIcon(label)
    }

    func addTask(_ menu: NSMenu, _ x: TaskItem) {
        let title = x.title.count > 14 ? String(x.title.prefix(14)) + "…" : x.title
        let it = NSMenuItem(title: "", action: #selector(openBoard), keyEquivalent: "")
        it.target = self

        // 右对齐定位到 360 宽度菜单的右边界，行高压紧；禁用换行
        let para = NSMutableParagraphStyle()
        para.minimumLineHeight = 22
        para.maximumLineHeight = 22
        para.lineBreakMode = .byTruncatingTail
        para.tabStops = [NSTextTab(textAlignment: .right, location: 340, options: [:])]

        let s = NSMutableAttributedString()
        s.append(NSAttributedString(string: title, attributes: [
            .font: NSFont.systemFont(ofSize: 14, weight: .medium),
            .foregroundColor: NSColor.labelColor, .paragraphStyle: para
        ]))
        let src = x.source_name ?? "WorkBuddy"
        let metaAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 14),
            .foregroundColor: NSColor.tertiaryLabelColor, .paragraphStyle: para
        ]
        // 制表符把「图标+来源+时间」整体推到右侧右对齐；用不换行空格连接避免折行
        let nbsp = "\u{00A0}"
        s.append(NSAttributedString(string: "\t", attributes: metaAttrs))
        let attachment = NSTextAttachment()
        attachment.image = sourceIcon(x.source, label: src)
        attachment.bounds = NSRect(x: 0, y: -4, width: 17, height: 17)
        s.append(NSAttributedString(attachment: attachment))
        // Agent 名称 14px，时间 14px
        let nameAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 14),
            .foregroundColor: NSColor.tertiaryLabelColor, .paragraphStyle: para
        ]
        s.append(NSAttributedString(string: nbsp + src + nbsp, attributes: nameAttrs))
        s.append(NSAttributedString(string: "·" + nbsp + relTime(x.last_event_ts), attributes: metaAttrs))
        it.attributedTitle = s
        it.toolTip = "[" + src + "] " + x.snippet
        menu.addItem(it)
    }

    func updateText(_ ms: Double?) -> String? {
        guard let ms = ms, ms > 0 else { return nil }
        let date = Date(timeIntervalSince1970: ms / 1000)
        let fmt = DateFormatter()
        fmt.locale = Locale(identifier: "zh_CN")
        if Calendar.current.isDateInToday(date) {
            fmt.dateFormat = "HH:mm"
            return "更新于 " + fmt.string(from: date)
        }
        fmt.dateFormat = "M月d日 HH:mm"
        return "更新于 " + fmt.string(from: date)
    }

    func addClearedLine(_ menu: NSMenu, _ n: Int) {
        let it = NSMenuItem(title: "", action: nil, keyEquivalent: "")
        it.view = ClearedView(left: nil, right: "今日已清 \(n) 件")
        menu.addItem(it)
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        guard let b = board else {
            addPlainHeader(menu, "看板服务没连上")
            menu.addItem(withTitle: "重新连接", action: #selector(refreshNow), keyEquivalent: "").target = self
            menu.addItem(.separator())
            addFooter(menu)
            return
        }
        let s = b.summary
        addSummary(menu, s)
        menu.addItem(.separator())

        // 与网页看板一致：等你确认 → 去跟进 → 正在跑 → 刚完成 · 还没看
        let waiting = b.items.filter { isWaiting($0) }
        let action = b.items.filter { $0.kind == "action" }
        let running = b.items.filter { isRunning($0) }
        let done = b.items.filter { $0.kind == "done" }

        let maxPerSection = 6
        if !waiting.isEmpty {
            addSectionHeader(menu, count: waiting.count, name: "等你确认", key: "waiting")
            waiting.prefix(maxPerSection).forEach { addTask(menu, $0) }
            menu.addItem(.separator())
        }
        if !action.isEmpty {
            addSectionHeader(menu, count: action.count, name: "去跟进", key: "action")
            action.prefix(maxPerSection).forEach { addTask(menu, $0) }
            menu.addItem(.separator())
        }
        if !running.isEmpty {
            addSectionHeader(menu, count: running.count, name: "正在跑", key: "running")
            running.prefix(maxPerSection).forEach { addTask(menu, $0) }
            menu.addItem(.separator())
        }
        if !done.isEmpty {
            addSectionHeader(menu, count: done.count, name: "刚完成 · 还没看", key: "done")
            done.prefix(maxPerSection).forEach { addTask(menu, $0) }
            menu.addItem(.separator())
        }
        if running.isEmpty && waiting.isEmpty && done.isEmpty && action.isEmpty {
            addPlainHeader(menu, "都清完了，没有要你处理的")
            menu.addItem(.separator())
        }

        // 各分区超出 6 条的部分汇总，在任务列表底部居中提示（上方分区已带分隔线）
        let hidden = [waiting, action, running, done]
            .reduce(0) { $0 + max(0, $1.count - maxPerSection) }
        if hidden > 0 {
            let hint = NSMenuItem(title: "", action: nil, keyEquivalent: "")
            hint.isEnabled = false
            hint.view = MoreHintView(text: "还有\(hidden)条·打开看板查看全部")
            menu.addItem(hint)
        }
        addClearedLine(menu, s.cleared_today)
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
