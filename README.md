<h1 align="center">Agent 任务看板 · Agent Task Board</h1>

<p align="center"><b>你派给各个 AI Agent 的任务，现在都在哪一步？一页看清。</b></p>
<p align="center"><b>Every task you've handed to your AI agents — where does each one stand? One page tells you.</b></p>

<p align="center">
  <a href="https://melinda-mel.github.io/agent-task-status-board/">在线看板 · Live board</a> ·
  中文 / English ·
  无需登录即可预览 · Preview without login
</p>

同时开多个 AI 干活，最累的不是派活，而是不知道哪个在等你确认、哪个已经做完了——逐个点开窗口看，又慢又容易漏。Agent 任务看板把它们汇到一处：网页一页看清，Mac 菜单栏一眼看清。**不用 API Key**，直接读本机已有的会话记录。

When several AIs work for you at once, the tiring part isn't assigning work — it's not knowing which one is waiting on you and which already finished. Checking window by window is slow, and things slip. This board gathers them in one place: one web page, and one glance at your Mac menu bar. **No API keys** — it reads the session records already on your machine.


## 界面预览 | Screenshot

![Agent 任务看板界面预览（虚构示例数据）](docs/screenshot-board.svg)

*图中为虚构示例数据。| Fictional demo data shown.*

## macOS 菜单栏下拉 | Menu bar at a glance

不用打开浏览器——点一下 Mac 顶部的状态栏图标，就能看到和网页看板一样的任务概览：顶部三个彩色圆形分别数着「等你确认 / 正在跑 / 刚完成」，下面按状态分区列出任务，每条带上 Agent 图标和最近活动时间。数字会随任务进度自动更新，每区超过 6 条会折叠并提示去网页看全部。

Skip the browser — click the menu bar icon and the same board follows you to the top of your Mac screen. Three colored circles count what's waiting, running and just finished; tasks are grouped by status with each agent's icon and last activity. The badge updates live, and sections over six items collapse with a link to the full board.

![macOS 菜单栏下拉：任务状态一眼看清](docs/screenshot-menubar.png)

*图为真实菜单栏下拉截图。| Actual macOS menu bar dropdown.*

---

## 它解决什么问题 | Why

同时用好几个 AI Agent 干活时，最累的不是派活，而是追踪：哪个还在跑？哪个在等我确认？哪个已经做完、结论是什么？

Agent 任务看板把 WorkBuddy、Antigravity、Codex、Claude Code、DeepSeek Harness、Muse 等客户端的任务状态汇到一页，按状态分区呈现，每张卡片带上最新回复，你扫一眼就知道该管什么、不用管什么。

When several AI agents work for you at once, the tiring part isn't assigning work — it's tracking it. Which tasks are still running? Which are waiting on you? Which finished, and what did they conclude? This board gathers task states from WorkBuddy, Antigravity, Codex, Claude Code, DeepSeek Harness and Muse onto one page, grouped by status, each card showing the latest reply.

0 token、0 积分、不花钱：看板只读取并展示各 AI 工具已经生成好的结果，从不调用大模型 | 0 token, 0 credit, costs nothing: the board only reads and displays results your AI tools have already produced — it never calls an LLM.

## 状态分区 | Status sections

- **正在跑** — 还在处理，不用管。| **Running** — in progress, no action needed.
- **等你确认** — 需要你回一句或点一下同意。| **Waiting on you** — needs your reply or approval.
- **刚完成 · 还没看** — 看一眼结论，点「看过了」收掉。| **Just finished** — read the conclusion, then dismiss with "Seen".
- **去跟进** — 待办分区，点「已搞定」才消失，有新回复会标出来。| **Follow up** — a to-do section; removed when done, highlighted on new replies.

顶部可按 Agent 筛选，也可按状态筛选；页面每 8 秒自动刷新，自动化任务默认不列出。

Filter by agent or by status; the page refreshes every 8 seconds, and automation tasks are hidden by default.

## 两种打开方式 | Two ways in

- **不登录** — 直接看到示例看板（全部虚构数据），按钮可点、交互可体验，改动只在本页生效、刷新即还原。不用注册，没有访问口令。| **Not signed in** — a sample board with fictional data; buttons work, nothing is saved.
- **登录**（手机号或邮箱验证码）— 只看你自己账号名下同步上来的真实看板，标记存进你的账号；别人登录看到的是他自己的，互不相通。| **Signed in** — only your own synced board; your marks are saved to your account.

## 仓库结构 | Repository layout

- `index.html` — 0 秒跳转页，把访客送到云端看板。| A 0-second redirect to the cloud-hosted board.
- `demo-data.js` — 未登录预览用的虚构示例数据。| Fictional sample data for the preview.
- `icons/` — 各 Agent 的官方图标。| Official icons for each agent.
- `manifest.webmanifest` / `sw.js` — PWA 支持，可装到桌面。| PWA support for installing to your desktop.
- [`system/`](system/README.md) — 完整系统源码：线上版网页、同步器、本机采集服务、菜单栏 App，以及功能说明、数据流、状态判定逻辑和设计取舍。| Full system source: web app, sync worker, local collector, menu-bar app, plus docs on features, data flow, status classification and design decisions.
- `system/desktop/main.swift` — macOS 菜单栏下拉 App 源码。| Source of the macOS menu bar app.
- `docs/screenshot-menubar.png` — 菜单栏下拉实际效果截图。| Screenshot of the menu bar dropdown.

## License

MIT
