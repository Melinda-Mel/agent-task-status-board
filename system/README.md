# Agent 任务看板 · 完整系统 | Agent Task Board — Full System

把多个 AI 对话窗口（WorkBuddy / Codex / Claude / Antigravity / DSH / Muse / 豆包 / Dot / Grok 等）的任务状态，汇总成一个一眼能看的看板：哪些等你确认、哪些在跑、哪些刚完成、哪些要去跟进。

A single board that aggregates task status across multiple AI coding windows (WorkBuddy / Codex / Claude / Antigravity / DSH / Muse / Doubao / Dot / Grok), so you can see at a glance: what needs your confirmation, what's running, what just finished, and what needs follow-up.

`desktop/` 菜单栏 App 和网页看板是**同一个产品的两个入口**，视觉语言统一：分区顺序、状态配色、Agent 图标、字号体系都对齐。菜单栏下拉把看板浓缩进状态栏——顶部三个彩色圆形统计待确认/在跑/刚完成，下面按状态分区列任务（每区最多 6 条，超出折叠提示），每条带官方 App 图标和活动时间，底部有「更新于 HH:mm」和「今日已清 N 件」。点任务或按 ⌘O 打开完整网页看板。

The `desktop/` menu bar app and the web board are **two entry points to one product** with a shared visual language: section order, status colors, agent icons and type scale all match. The dropdown condenses the board into the menu bar — three colored circles count waiting/running/just-finished, tasks are grouped by status (max six per section, overflow collapsed), each with its official app icon and activity time, plus "updated at HH:mm" and "cleared today" at the bottom. Click a task or press ⌘O to open the full web board.

> 本目录是完整系统的源码。仓库根目录的 `index.html` 是对外的 github.io 跳转页，**不要改动**——它只负责把访客送到真正跑在云端的看板。
> This folder holds the full system source. The root `index.html` is the public github.io redirect page — **leave it untouched**; it only sends visitors to the real cloud-hosted board.

---

## 四块内容 | Four parts

| 目录 | 是什么 | 跑在哪 |
|---|---|---|
| `web/` | 线上看板（访客看到的） | 云端 `*.app.workbuddy.host`，用手机号/邮箱验证码登录 |
| `sync/` | 同步器：把本机采集的数据推到云端 | 本机常驻进程，由本地服务自动拉起 |
| `local/` | 本机预览版 + 采集服务（`server.py`） | 本机 `127.0.0.1:8790` |
| `desktop/` | macOS 菜单栏小工具源码（`main.swift`） | 编译成 `任务看板.app`，状态栏显示数量 |

`web/` 和 `local/` 的**界面永远保持同一份**（分区顺序、文案、按钮、Tab 一致）；只是数据源不同：线上走云端数据库，本机走 `server.py` 的 `/api/board`。


![macOS 菜单栏下拉](../../docs/screenshot-menubar.png)

---

## 一眼看懂数据怎么流 | How data flows

```
各 AI 窗口的会话记录 / 界面状态
   ~/.workbuddy/ 数据库与 projects/*.jsonl  +  各 App 的实时界面
                    │
                    ▼
         local/server.py 采集 + 判定状态
         （每 8 秒刷新，汇总成一份快照；你的标记存 state.json）
                    │  http://127.0.0.1:8790/api/board
                    ▼
              sync/sync.js 同步器
         （拉本机快照 → 推到云端 board_snapshot 表，单实例加锁）
                    │  云端 RPC board_push
                    ▼
       云端数据库（按账号隔离 + RLS 行级权限）
                    │
                    ▼
   web/index.html —— 访客登录（手机/邮箱验证码）后读自己账号的数据
                    │
                    ├── 本机预览版 local/board.html（同一套 UI）
                    └── macOS 菜单栏 App（状态栏数量）
```

**为什么要"本机采集 → 云端 → 网页"这么绕？** 因为会话数据只在她自己的电脑上，而看板要能在任何设备、一个链接打开。本机服务负责读本地数据并判定状态，同步器把它推到云端，网页只读云端——这样网页不含任何本机路径、也不用装任何东西。

---

## 状态是怎么判定的 | How status is classified

这是整个系统最容易出错、也反复修过的地方。原始信号来自每个窗口的会话记录：

- **等你确认**：最后一条是助手提问、且没有新回复。
- **正在跑**：数据库标记 `working`，且最近有活动（含"工具调用间隙"——助手在两步工具之间会先说一句话，这时不能算完成）。判定阈值 `RUNNING_FRESH = 150` 秒。
- **刚完成 · 还没看**：助手已给出最终答复、用户还没点开。
- **去跟进**：用户主动标记的独立待办分区，点「已搞定」才消失，有新回复会标「有新回复」并置顶。

两个只有两个操作按钮：**看过了**（收掉）、**去跟进**（挪进待办区）。"忽略"是历史遗留，已并入"看过了"。

关键教训（都踩过坑）：
1. 助手在两次工具调用之间先吐一句话，曾被误判成"已完成"——修法是"数据库 working + 近期有活动 ⇒ 正在跑"，不管此刻有没有工具在跑。
2. 判定代码在 `server.py` 的 `classify()`，改动务必跑覆盖四种场景的单测。

---

## 界面分区顺序 | Section order

固定为四段，网页/本机/菜单栏三处都要一致：

1. 等你确认
2. 去跟进
3. 正在跑
4. 刚完成 · 还没看

顺序可拖拽调整（存在本地 localStorage），筛选按来源（哪个 AI 窗口）。

---

## 登录与数据隔离 | Login & data isolation

- 登录方式：**手机号或邮箱验证码**（OTP），不用 WorkBuddy 账号登录。
- 云端两张表：`board_snapshot`（数据快照，单行 id=1）、`board_marks`（每个用户对每个任务的标记）。
- 行级权限（RLS）：`owner_id = auth.uid()`。默认每个账号只看自己的。
- **多账号共享**：手机号账号与邮箱账号要看到同一份数据时，把两个 uid 加进这两张表的 SELECT 策略 `IN (...)` 列表。写入策略保持 owner-only。

验证码收不到时，先查 `LimitExceeded.PhoneNumberDailyLimit`——同一手机号当天短信发太多会被限流，页面已把它翻译成人话并建议改用邮箱。

---

## 自动刷新 | Auto refresh

页面写"每 8 秒刷新"，靠一个 `setInterval` 每 8 秒拉一次云端。踩过的坑：定时器原本挂在"登录后绑定账号"这个联网动作**之后**，网络一抖那步卡住，定时器就永远没注册——页面看着"已登录"，却只能手动点刷新。修法：定时器独立于任何联网动作，页面一显示登录态就先挂上（`ensureAutoRefresh()`）。

---

## 同步器单实例 | Sync single-instance

`sync.js` 用 `sync.lock` 文件保证只有一个实例在跑（记录 PID）。**只能有一个**：本机服务 `server.py` 的主线程会自动拉起并保活它。手动再起第二个、或删锁文件，会导致多实例抢锁、推送间歇失败。

要重启同步器：只 kill 掉 sync 进程，约 5 秒后服务会自动拉起新的。绝不删 `sync.lock`、绝不再起第二个。

---

## 本机运行 | Run locally

```bash
# 1) 起本机采集服务（默认 8790，避开 8765）
python3 local/server.py

# 2) 打开 http://127.0.0.1:8790/
```

本机版只读 `~/.workbuddy` 的数据，不会外传。

云同步（可选，需要自己的云服务凭证）：
```bash
cd system/sync
npm install
cp config.example.json config.json   # 然后填入真实的 publishableKey 和 token
node sync.js
```
**`config.json` 含设备密钥，已在 `.gitignore` 中排除，切勿提交真实值。**

菜单栏 App：`desktop/main.swift`，用 `swiftc -O` 编译后替换进 App bundle 并 `codesign -s -`，重启后生效。状态栏图标是本产品的第二个入口，README 顶部有实际效果截图。快捷键：⌘O 打开看板、⌘R 立即刷新、⌘Q 退出；下拉里可直接开关「登录时自动启动」。

---

## 设计取舍 | Design decisions

- **不登录看示例、登录看真实**：让任何人打开链接都能立刻理解这东西是干嘛的，不用注册；登录后才绑自己的数据。
- **状态判定以本机为准、云端只做搬运**：判定逻辑复杂且依赖本机会话文件，放本机算最准；云端只存结果。
- **网页与本机 UI 强制一致**：同一套交互，在哪看都不 confusion；改一处必须两边都改。
- **对外链接用 github.io 跳转页**：云端鉴权只允许 `workbuddy.host` 自身域名跨域，所以真实看板必须跑在 workbuddy.host，github.io 只做 0 秒跳转。

MIT License
