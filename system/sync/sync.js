// 任务看板 · 本机 → 云端同步器
// 每 8 秒把本机 127.0.0.1:8790 的看板快照推到云端；同时把线上点的「看过了 / 跟进 / 忽略」写回本机。
// 2026-12-17 加固：单实例锁（防止重复进程堆积）、云端调用失败自动重试一次、写健康状态 status.json。
import { createWorkBuddyCloud } from "@tencent-ai/workbuddy-cloud-sdk";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const cfg = JSON.parse(fs.readFileSync(path.join(HERE, "config.json"), "utf8"));
const LOCAL = cfg.localBase || "http://127.0.0.1:8790";
const STATE_FILE = path.join(HERE, "applied.json");
const STATUS_FILE = path.join(HERE, "status.json");
const LOCK_FILE = path.join(HERE, "sync.lock");

// ---- 单实例锁：已经有一个同步器在跑就直接退出 ----
function acquireLock() {
  try {
    const old = parseInt(fs.readFileSync(LOCK_FILE, "utf8"), 10);
    if (old && old !== process.pid) {
      try { process.kill(old, 0); console.log(new Date().toISOString(), "another sync is running, pid", old, "-> exit"); process.exit(0); } catch {}
    }
  } catch {}
  fs.writeFileSync(LOCK_FILE, String(process.pid));
  const release = () => { try { if (fs.readFileSync(LOCK_FILE, "utf8") === String(process.pid)) fs.unlinkSync(LOCK_FILE); } catch {} };
  process.on("exit", release);
  process.on("SIGTERM", () => { release(); process.exit(0); });
  process.on("SIGINT", () => { release(); process.exit(0); });
}
acquireLock();

const cloud = createWorkBuddyCloud({
  endpoint: cfg.endpoint,
  publishableKey: cfg.publishableKey,
});

function loadApplied() {
  try { return JSON.parse(fs.readFileSync(STATE_FILE, "utf8")); } catch { return {}; }
}
function saveApplied(m) {
  fs.writeFileSync(STATE_FILE, JSON.stringify(m));
}
const applied = loadApplied();
let lastPushOk = 0;

function writeStatus(o) {
  try { fs.writeFileSync(STATUS_FILE, JSON.stringify(o)); } catch {}
}

async function localGet(p) {
  const r = await fetch(LOCAL + p, { cache: "no-store" });
  if (!r.ok) throw new Error("local " + r.status);
  return r.json();
}
async function localMark(id, act) {
  const r = await fetch(LOCAL + "/api/mark", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id, act }),
  });
  if (!r.ok) throw new Error("mark " + r.status);
}

// 云端网关偶尔 3~30 秒抖动/断连：失败后等 1.5 秒重试一次
async function rpc(fn, args, tries = 2) {
  let lastErr;
  const t0 = Date.now();
  for (let i = 0; i < tries; i++) {
    try {
      const r = await cloud.database.rpc(fn, args);
      if (!r.error) return { data: r.data, ms: Date.now() - t0 };
      lastErr = new Error(r.error.message || JSON.stringify(r.error));
    } catch (e) {
      lastErr = e;
    }
    if (i < tries - 1) await new Promise((r) => setTimeout(r, 1500));
  }
  throw lastErr;
}

async function tick() {
  const t0 = Date.now();
  // 1) 线上标记 → 本机
  const { data: marks } = await rpc("board_get_marks", { p_token: cfg.token });
  for (const m of marks || []) {
    const k = `${m.sid}|${m.act}|${m.ts}`;
    if (applied[m.sid] === k) continue;
    try {
      await localMark(m.sid, m.act);
      applied[m.sid] = k;
      saveApplied(applied);
    } catch (err) {
      // 本机服务没起来时先跳过，下一轮再试
    }
  }

  // 2) 本机快照 → 云端
  const board = await localGet("/api/board");
  const payload = {
    items: board.items || [],
    ts: board.ts || Date.now(),
    skipped_auto: board.skipped_auto || 0,
    window_days: board.window_days || 7,
    error: board.error || "",
  };
  const { ms: pushMs } = await rpc("board_push", { p_token: cfg.token, p_payload: payload });
  lastPushOk = Date.now();
  writeStatus({ ok: true, pid: process.pid, lastOkAt: lastPushOk, lastTryAt: t0, pushMs, totalMs: Date.now() - t0, items: payload.items.length, err: "" });
}

async function loop() {
  const tryAt = Date.now();
  try {
    await tick();
    console.log(new Date().toISOString(), "synced", (await localGet("/api/board")).items?.length ?? "?");
  } catch (err) {
    const cause = err && err.cause ? ` (cause: ${err.cause.code || err.cause.message || err.cause})` : "";
    const msg = String(err && err.message || err) + cause;
    writeStatus({ ok: false, pid: process.pid, lastOkAt: lastPushOk, lastTryAt: tryAt, err: msg.slice(0, 200) });
    console.error(new Date().toISOString(), "sync failed:", msg);
  }
  setTimeout(loop, 8000);
}
loop();
