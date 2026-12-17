# Agent 任务看板 · 在线看板与预览 | Agent Task Board — Live board & preview

一个链接搞定预览和自用 / One link for both preview and your own board:

**https://melinda-mel.github.io/agent-task-status-board/**

- **不登录**：直接看到示例看板（全部是虚构示例数据），可以点「看过了」「去跟进」体验交互，改动只在本页生效、刷新即还原。打开就能看，不用注册、没有访问口令。
  Not signed in: you get a sample board with fictional data. Buttons work, but changes are not saved anywhere.
- **登录**（手机号或邮箱验证码）：只看你自己账号名下同步上来的真实看板，标记也存进你的账号；别人登录看到的是他自己的，互不相通。
  Signed in: you only see the real board synced to your own account, and your marks are saved to it. Other people signing in see only their own data.

界面只有两个状态：「看过了」（收掉）和「去跟进」（待办分区，点「已搞定」才消失，有新回复会标出来）。
Only two actions: "Seen" (dismiss) and "Follow up" (a to-do section; removed when you mark it done, highlighted on new replies).

本页（`index.html`）只是 0 秒跳转页，把访客送到真正跑在云端的看板。
This page (`index.html`) is a 0-second redirect that sends visitors to the real cloud-hosted board.

## 完整系统源码 | Full system source

→ **[`system/`](system/README.md)** — 线上版网页、同步器、本机采集服务、菜单栏 App 源码，以及完整的功能说明、数据流、状态判定逻辑和设计取舍。
Full source (web app, sync worker, local collector, menu-bar app) plus docs on features, data flow, status classification and design decisions.

MIT License
