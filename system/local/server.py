#!/usr/bin/env python3
"""WorkBuddy 任务看板 —— 本地小服务，汇总多个对话窗口的任务状态。

只读 ~/.workbuddy 里的会话数据；自己的标记存在同目录 state.json。
默认监听 127.0.0.1:8790（避开量化 App 的 8765，那个端口浏览器会命中它的缓存页）。
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import select
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HOME = os.path.expanduser("~")
WB = os.path.join(HOME, ".workbuddy")
DB = os.path.join(WB, "workbuddy.db")
PROJECTS = os.path.join(WB, "projects")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor"))  # 本地解压依赖（zstandard / cramjam）
STATE_FILE = os.path.join(HERE, "state.json")
HTML_FILE = os.path.join(HERE, "board.html")
MANIFEST_FILE = os.path.join(HERE, "manifest.webmanifest")
SW_FILE = os.path.join(HERE, "sw.js")
ICON_DIR = os.path.join(HERE, "icons")
ICON_FILES = {
    "/icons/icon-192.png": "icon-192.png",
    "/icons/icon-512.png": "icon-512.png",
    "/icons/icon-maskable-512.png": "icon-maskable-512.png",
    "/icons/apple-touch-icon.png": "apple-touch-icon.png",
}
PORT = int(os.environ.get("WB_BOARD_PORT", "8790"))

WINDOW_DAYS = 7          # 默认只看最近 7 天有动静的对话
RUNNING_FRESH = 150      # 秒：最后一次动作在这么久以内算"跑着呢"
LOCK = threading.Lock()

# ---------- 状态文件 ----------
def load_state() -> dict:
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            s = json.load(f)
    except Exception:
        s = {}
    s.setdefault("install_ts", today_start_ms())
    s.setdefault("seen", {})
    s.setdefault("flag", {})
    s.setdefault("flag_ts", {})
    s.setdefault("cleared_at", {})
    return s


def today_start_ms() -> int:
    lt = time.localtime()
    return int(time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1)) * 1000)


def save_state(s: dict) -> None:
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_FILE)


def now_ms() -> int:
    return int(time.time() * 1000)


def ts_ms(v):
    if v is None:
        return 0
    try:
        n = int(float(v))
    except Exception:
        return 0
    return n if n > 10**11 else n * 1000


# ---------- 会话记录解析 ----------
_parse_cache: dict = {}
_path_cache = {"ts": 0, "map": {}}
_a_ts_cache: dict = {}


def session_paths() -> dict:
    if time.time() - _path_cache["ts"] > 60 or not _path_cache["map"]:
        m = {}
        for p in glob.glob(os.path.join(PROJECTS, "*", "*.jsonl")):
            m[os.path.basename(p)[:-6]] = p
        _path_cache.update(ts=time.time(), map=m)
    return _path_cache["map"]


Q_PATTERNS = re.compile(
    r"(要不要|需不需要|是不是要|你确认一下|请确认|帮我确认|等你回复|等你说|你选|选哪个|选哪一|哪个方案|可以吗|行不行|好不好|是否继续|要继续吗|同意吗|你决定|你定就行|回我|跟我说一声|告诉我一声|告诉我结果|拍个板|给个答复|要我帮|需要我帮|要我现在|要我直接|要我把|想试的话|想试试的话|你告诉我|你发我|发我看看|还是你)"
)


def clean_full(t: str) -> str:
    """展开全文用：保留段落换行和 markdown 的加粗/小标题标记，其余装饰去掉。"""
    if not t:
        return ""
    t = re.sub(r"```[a-zA-Z0-9_+-]*\n?", "", t)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"^[ \t]*>[ \t]?", "", t, flags=re.M)
    t = re.sub(r"`([^`\n]+)`", r"\1", t)
    t = re.sub(r"[ \t]+\n", "\n", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def clean_text(t: str) -> str:
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"[#>*_`|~]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def looks_like_question(text: str) -> bool:
    """只认「最后一段里真的有一个问句（以？结尾、且不长）」。
    光出现“你告诉我”“选哪个”这类字眼不算——回复正文里顺带提一句不算在等她。"""
    if not text:
        return False
    paras = [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    para = clean_text(paras[-1]) if paras else ""
    para = re.sub(r"https?://\S+", " ", para)  # 链接里的问号不算问句
    if not para.strip():
        return False
    for seg in re.split(r"(?<=[。！!？?])", para):
        seg = seg.strip().rstrip("”\"’'」』）)】] ").strip()
        if not seg or len(seg) > 120:
            continue
        if seg.endswith(("？", "?")):
            return True
    return False


def parse_transcript(path: str) -> dict:
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (path, st.st_mtime_ns, st.st_size)
    if key in _parse_cache:
        return _parse_cache[key]
    out = {
        "title": None,
        "last_event_ts": int(st.st_mtime * 1000),
        "last_assistant_ts": 0,
        "last_assistant_text": "",
        "last_user_ts": 0,
        "last_user_text": "",
        "pending": [],
    }
    pending: dict = {}
    last_a_text = ""
    last_a_ts = 0
    last_u_ts = 0
    last_u_text = ""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                typ = d.get("type")
                ts = ts_ms(d.get("timestamp"))
                if ts > out["last_event_ts"]:
                    out["last_event_ts"] = ts
                if typ == "ai-title" and d.get("aiTitle"):
                    out["title"] = d["aiTitle"]
                elif typ == "function_call":
                    cid = d.get("callId") or d.get("id")
                    pending[cid] = (d.get("name") or "?", ts)
                elif typ == "function_call_result":
                    pending.pop(d.get("callId"), None)
                elif typ == "message":
                    role = d.get("role")
                    c = d.get("content")
                    texts, has_img = [], False
                    if isinstance(c, list):
                        for b in c:
                            if not isinstance(b, dict):
                                continue
                            if b.get("type") == "output_text":
                                texts.append(b.get("text") or "")
                            elif b.get("type") == "input_text":
                                texts.append(b.get("text") or "")
                            elif b.get("type") in ("image_blob_ref", "image_url", "input_image"):
                                has_img = True
                    elif isinstance(c, str):
                        texts.append(c)
                    text = "\n".join(t for t in texts if t).strip()
                    if role == "assistant":
                        if text:
                            last_a_text, last_a_ts = text, ts
                    elif role == "user":
                        plain = text
                        # 去掉系统注入块
                        if "<system-reminder" in plain:
                            plain = re.sub(r"<system-reminder.*?</system-reminder>", "", plain, flags=re.S).strip()
                        if plain or has_img:
                            last_u_ts = ts
                            last_u_text = plain[:200] or "[图片]"
    except Exception:
        pass
    # 只保留还在等待结果的调用（超 24h 的遗留不算）
    cutoff = now_ms() - 24 * 3600 * 1000
    out["pending"] = [
        {"name": n, "ts": t} for n, t in pending.values() if t > cutoff
    ]
    out["last_assistant_ts"] = last_a_ts
    out["last_assistant_text"] = last_a_text
    out["last_user_ts"] = last_u_ts
    out["last_user_text"] = last_u_text
    if len(_parse_cache) > 400:
        _parse_cache.clear()
    _parse_cache[key] = out
    return out


# ---------- 其他 Agent 的记录 ----------
AG_DIR = os.path.join(HOME, ".gemini", "antigravity")
AG_DB = os.path.join(AG_DIR, "conversation_summaries.db")
CX_ROOT = os.path.join(HOME, ".codex", "sessions")
CL_ROOT = os.path.join(HOME, ".claude", "projects")
DSH_ROOT = os.path.join(HOME, ".dsh", "sessions")
MUSE_CACHE = os.path.join(
    HOME, "Library", "Caches", "com.meta.endo", "HatchEmbedDurableCache", "chat-main-transcript.json"
)

SOURCE_NAMES = {
    "workbuddy": "WorkBuddy",
    "antigravity": "Antigravity",
    "codex": "Codex",
    "claude": "Claude",
    "dsh": "DeepSeek Harness",
    "muse": "Muse",
    "doubao": "豆包",
    "dot": "Dot",
    "grok": "Grok Build",
    "grokweb": "Grok",
    "grokbot": "Grok Bot",
}


def parse_iso_ms(v) -> int:
    if not v:
        return 0
    if isinstance(v, (int, float)):
        return ts_ms(v)
    s = str(v).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    m = re.match(r"^(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2})(\.\d+)?(.*)$", s)
    if m:
        frac = (m.group(2) or "")[:7]
        s = m.group(1) + frac + (m.group(3) or "")
    try:
        dt = datetime.fromisoformat(s)
    except Exception:
        return 0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def _blocks_text(content) -> str:
    """把消息里的文本块拼出来（跳过 thinking/signature 之类）。"""
    texts = []
    if isinstance(content, str):
        texts.append(content)
    elif isinstance(content, list):
        for b in content:
            if isinstance(b, dict) and str(b.get("type") or "").lower() in ("text", "output_text", "input_text"):
                texts.append(b.get("text") or "")
    return "\n".join(t for t in texts if t).strip()


def _prune_pending(pending: dict) -> list:
    cutoff = now_ms() - 24 * 3600 * 1000
    return [{"name": n, "ts": t} for n, t in pending.items() if t > cutoff]


def collect_antigravity(cutoff: int, state=None) -> list:
    if not os.path.isfile(AG_DB):
        return []
    out = []
    try:
        # 用 immutable 只读打开：该库在 WAL/锁上会拒绝普通只读连接，且这样不会改动它
        con = sqlite3.connect("file:" + AG_DB + "?mode=ro&immutable=1", uri=True, timeout=2)
        rows = con.execute(
            """select conversation_id, title, preview, last_modified_time, last_user_input_time,
                      step_count, status, not_fully_idle, workspace_uris, parent_conversation_id, agent_name
               from conversation_summaries
               order by last_modified_time desc limit 200"""
        ).fetchall()
        for r in rows:
            (cid, title, preview, lmt, lut, steps, status, nfi, ws, parent, agent_name) = r
            ts = parse_iso_ms(lmt)
            if not ts or ts < cutoff:
                continue
            title = (title or "").strip()
            if parent or (agent_name or "").strip() == "self" or not title:
                continue  # 子任务/未命名的不算一个独立窗口
            u_ts = parse_iso_ms(lut)
            a_text, u_text = "", ""
            try:
                chunks = con.execute(
                    "select chunk_index, user_body, agent_body from conversations_fts where conversation_id=? and chunk_index>=0 order by chunk_index desc limit 3",
                    (cid,),
                ).fetchall()
            except Exception:
                chunks = []
            u_lines = []
            for _, ub, ab in chunks:
                if not a_text and ab and str(ab).strip():
                    a_text = str(ab)
                if ub:
                    u_lines.append(str(ub))
            if u_lines:
                lines = [ln.strip() for ln in "\n".join(reversed(u_lines)).splitlines() if ln.strip()]
                if lines:
                    u_text = lines[-1]
            # 收到回复 = 最后修改时间晚于最后一次用户输入
            answered = bool(u_ts and ts > u_ts) or (bool(a_text) and ts > u_ts)
            a_ts = ts if answered else 0
            working = (status not in ("CASCADE_RUN_STATUS_IDLE", "", None)) or bool(nfi) or (ts > u_ts and not answered)
            ws_path = ""
            if ws:
                try:
                    arr = json.loads(ws)
                    if arr:
                        ws_path = str(arr[0]).replace("file://", "")
                except Exception:
                    ws_path = ""
            rec = {
                "id": cid,
                "title": title or (preview or "").strip() or "Antigravity 对话",
                "cwd": ws_path,
                "last_event_ts": ts,
                "last_assistant_ts": a_ts,
                "last_assistant_text": a_text,
                "last_user_ts": u_ts,
                "last_user_text": u_text,
                "pending": [],
                "running_hint": working,
                "db_status": status or "",
            }
            out.append(classify_ext("antigravity", "ag:" + cid, rec, state))
    except Exception:
        return out
    return out


_codex_cache: dict = {}


def parse_codex(path: str) -> dict:
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (path, st.st_mtime_ns, st.st_size)
    if key in _codex_cache:
        return _codex_cache[key]
    out = {
        "id": os.path.basename(path)[:-6],
        "title": "",
        "cwd": "",
        "originator": "",
        "last_event_ts": int(st.st_mtime * 1000),
        "last_assistant_ts": 0,
        "last_assistant_text": "",
        "last_user_ts": 0,
        "last_user_text": "",
        "pending": [],
        "running_hint": False,
        "db_status": "",
        "skip": False,
    }
    pending: dict = {}
    first_user = ""
    state = "idle"
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                ts = parse_iso_ms(d.get("timestamp"))
                t = d.get("type")
                pl = d.get("payload") if isinstance(d.get("payload"), dict) else {}
                if ts > out["last_event_ts"]:
                    out["last_event_ts"] = ts
                if t == "session_meta":
                    out["id"] = pl.get("id") or pl.get("session_id") or out["id"]
                    out["cwd"] = pl.get("cwd") or out["cwd"]
                    out["originator"] = pl.get("originator") or ""
                    # 跳过自动复核 / 子代理的会话，只留你自己的对话窗口
                    tsr = pl.get("thread_source")
                    src = pl.get("source")
                    if tsr and tsr != "user":
                        out["skip"] = True
                    if isinstance(src, dict):
                        out["skip"] = True
                    if pl.get("parent_thread_id"):
                        out["skip"] = True
                elif t == "event_msg":
                    pt = pl.get("type")
                    if pt == "task_started":
                        state = "started"
                    elif pt == "task_complete":
                        state = "done"
                        pending.clear()
                        lt = pl.get("last_agent_message") or ""
                        if lt.strip():
                            out["last_assistant_text"] = lt
                            out["last_assistant_ts"] = ts_ms(pl.get("completed_at")) or ts
                    elif pt == "item_completed":
                        item = pl.get("item") if isinstance(pl.get("item"), dict) else {}
                        it_type = str(item.get("type") or "")
                        text = _blocks_text(item.get("content"))
                        it_ts = ts_ms(item.get("completed_at_ms")) or ts
                        if "UserMessage" in it_type and text:
                            out["last_user_ts"] = it_ts
                            out["last_user_text"] = text[:200]
                            if not first_user:
                                first_user = text
                        elif ("AgentMessage" in it_type or "AssistantMessage" in it_type) and text:
                            out["last_assistant_ts"] = it_ts
                            out["last_assistant_text"] = text
                elif t == "response_item":
                    pt = pl.get("type")
                    if pt == "message":
                        role = pl.get("role")
                        text = _blocks_text(pl.get("content"))
                        if role == "assistant" and text:
                            out["last_assistant_ts"] = ts
                            out["last_assistant_text"] = text
                    elif pt in ("custom_tool_call", "function_call", "local_shell_call"):
                        cid = pl.get("call_id") or pl.get("id") or ""
                        if cid:
                            pending[cid] = ts
                    elif pt in ("custom_tool_call_output", "function_call_output"):
                        pending.pop(pl.get("call_id"), None)
    except Exception:
        pass
    out["pending"] = _prune_pending(pending) if state == "started" else []
    out["running_hint"] = (state == "started")
    out["db_status"] = state
    if first_user:
        t0 = re.sub(r"^(\[[^\]]{0,400}\]\s*)+", "", first_user).strip()
        out["title"] = clean_text(t0 or first_user)[:44]
    if not out["title"]:
        out["title"] = os.path.basename(out["cwd"].rstrip("/")) or "Codex 对话"
    if len(_codex_cache) > 200:
        _codex_cache.clear()
    _codex_cache[key] = out
    return out


def collect_codex(cutoff: int, state=None) -> list:
    if not os.path.isdir(CX_ROOT):
        return []
    out = []
    for p in glob.glob(os.path.join(CX_ROOT, "**", "*.jsonl"), recursive=True):
        try:
            if os.stat(p).st_mtime * 1000 < cutoff:
                continue
        except OSError:
            continue
        rec = parse_codex(p)
        if not rec or rec.get("skip") or rec["last_event_ts"] < cutoff:
            continue
        out.append(classify_ext("codex", "cx:" + rec["id"], rec, state))
    return out


_claude_cache: dict = {}


def parse_claude(path: str) -> dict:
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (path, st.st_mtime_ns, st.st_size)
    if key in _claude_cache:
        return _claude_cache[key]
    out = {
        "id": os.path.basename(path)[:-6],
        "title": "",
        "cwd": "",
        "last_event_ts": int(st.st_mtime * 1000),
        "last_assistant_ts": 0,
        "last_assistant_text": "",
        "last_user_ts": 0,
        "last_user_text": "",
        "pending": [],
        "running_hint": False,
        "db_status": "",
    }
    pending: dict = {}
    first_user = ""
    agent_name = ""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                t = d.get("type")
                if t == "custom-title" and d.get("customTitle"):
                    out["title"] = str(d["customTitle"]).strip()
                    continue
                if t == "agent-name" and d.get("agentName"):
                    agent_name = str(d["agentName"]).strip()
                    continue
                if t not in ("user", "assistant"):
                    continue
                if d.get("isSidechain"):
                    continue
                ts = parse_iso_ms(d.get("timestamp"))
                if ts > out["last_event_ts"]:
                    out["last_event_ts"] = ts
                if not out["cwd"] and d.get("cwd"):
                    out["cwd"] = d["cwd"]
                msg = d.get("message") if isinstance(d.get("message"), dict) else {}
                content = msg.get("content")
                if t == "user":
                    texts = []
                    if isinstance(content, str):
                        texts.append(content)
                    elif isinstance(content, list):
                        for b in content:
                            if not isinstance(b, dict):
                                continue
                            if b.get("type") == "text":
                                texts.append(b.get("text") or "")
                            elif b.get("type") == "tool_result":
                                pending.pop(b.get("tool_use_id"), None)
                    text = "\n".join(texts).strip()
                    if text:
                        if "<system-reminder" in text:
                            text = re.sub(r"<system-reminder.*?</system-reminder>", "", text, flags=re.S).strip()
                        if text:
                            out["last_user_ts"] = ts
                            out["last_user_text"] = text[:200]
                            if not first_user:
                                first_user = text
                else:
                    if isinstance(content, list):
                        texts = []
                        for b in content:
                            if not isinstance(b, dict):
                                continue
                            if b.get("type") == "text" and (b.get("text") or "").strip():
                                texts.append(b.get("text"))
                            elif b.get("type") == "tool_use":
                                tid = b.get("id") or ""
                                if tid:
                                    pending[tid] = ts
                        text = "\n".join(texts).strip()
                        if text:
                            out["last_assistant_ts"] = ts
                            out["last_assistant_text"] = text
                    elif isinstance(content, str) and content.strip():
                        out["last_assistant_ts"] = ts
                        out["last_assistant_text"] = content.strip()
    except Exception:
        pass
    out["pending"] = _prune_pending(pending)
    out["running_hint"] = bool(out["pending"])
    out["db_status"] = "working" if out["pending"] else "done"
    if out["last_assistant_text"].strip().upper() == "NO_REPLY" and not out["pending"]:
        out["skip"] = True
    if not out["title"]:
        out["title"] = clean_text(first_user)[:44] or agent_name or (os.path.basename(out["cwd"].rstrip("/")) if out["cwd"] else "") or "Claude 对话"
    if len(_claude_cache) > 200:
        _claude_cache.clear()
    _claude_cache[key] = out
    return out


def collect_claude(cutoff: int, state=None) -> list:
    if not os.path.isdir(CL_ROOT):
        return []
    out = []
    for p in glob.glob(os.path.join(CL_ROOT, "*", "*.jsonl")):
        try:
            if os.stat(p).st_mtime * 1000 < cutoff:
                continue
        except OSError:
            continue
        rec = parse_claude(p)
        if not rec or rec.get("skip") or rec["last_event_ts"] < cutoff:
            continue
        out.append(classify_ext("claude", "cl:" + rec["id"], rec, state))
    return out


# ---------- DeepSeek Harness（~/.dsh/sessions/**/session.v4.jsonl.zstd） ----------
_dsh_cache: dict = {}
_muse_cache = {"key": None, "rec": None}


def _dsh_read(path: str) -> str:
    try:
        import zstandard as zstd
    except Exception:
        return ""
    try:
        with open(path, "rb") as fh:
            data = zstd.ZstdDecompressor().stream_reader(fh).read()
        return data.decode("utf-8", "ignore")
    except Exception:
        return ""


def parse_dsh(path: str):
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_mtime_ns, st.st_size)
    if key in _dsh_cache:
        return _dsh_cache[key]
    if len(_dsh_cache) > 300:
        _dsh_cache.clear()
    text = _dsh_read(path)
    out = {
        "id": os.path.basename(os.path.dirname(path)),
        "title": "",
        "cwd": "",
        "last_user_ts": 0,
        "last_user_text": "",
        "last_assistant_ts": 0,
        "last_assistant_text": "",
        "last_event_ts": 0,
        "pending": [],
        "running_hint": False,
        "waiting_approval": False,
        "db_status": "",
        "skip": False,
    }
    if not text:
        _dsh_cache[key] = out
        return out
    fallback_title = ""
    titled = ""
    first_user = ""
    tool_calls = {}
    approvals = {}
    open_turn = False
    for line in text.split("\n"):
        if not line.strip():
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        typ = d.get("type")
        dat = d.get("data") if isinstance(d.get("data"), dict) else {}
        ts = ts_ms(d.get("time"))
        if ts > out["last_event_ts"]:
            out["last_event_ts"] = ts
        if typ == "session":
            out["id"] = d.get("id") or out["id"]
            out["cwd"] = d.get("cwd") or ""
            try:
                if int(d.get("delegationDepth") or 0) > 0:
                    out["skip"] = True
            except Exception:
                pass
            # Orca 机器人/子代理跑的会话不是你自己开的对话窗口
            if "/.orca/" in out["cwd"] or "/orca/" in out["cwd"] or "/orca-" in out["cwd"]:
                out["skip"] = True
        elif typ == "session/title":
            t = (dat.get("title") or "").strip()
            if t:
                src = dat.get("source") or {}
                if isinstance(src, dict) and src.get("kind") == "fallback":
                    fallback_title = t
                else:
                    titled = t
        elif typ == "user/message":
            c = dat.get("content")
            txt = ""
            if isinstance(c, list):
                for b in c:
                    if isinstance(b, dict) and b.get("type") == "text":
                        txt += b.get("text") or ""
            elif isinstance(c, str):
                txt = c
            txt = txt.strip()
            if not txt or txt.startswith("<system-reminder>"):
                continue
            if not first_user:
                first_user = txt
                head = txt[:160]
                if any(head.startswith(x) for x in (
                    "你是「AI 并排」的裁判",
                    "You are working inside Orca",
                    "[Orca:",
                    "──── From: ORCA_SESSION_ID",
                    "The saved chat history below",
                    "BEGIN MEMORY.md",
                )):
                    out["skip"] = True
            out["last_user_ts"] = ts
            out["last_user_text"] = txt[:600]
        elif typ == "assistant/message":
            msg = dat.get("message") or {}
            content = msg.get("content") if isinstance(msg, dict) else None
            parts = []
            if isinstance(content, list):
                for b in content:
                    if isinstance(b, dict) and b.get("type") == "text":
                        parts.append(b.get("text") or "")
            txt = "\n".join(x for x in parts if x).strip()
            if txt:
                out["last_assistant_ts"] = ts
                out["last_assistant_text"] = txt[:4000]
        elif typ == "tool/call":
            cid = dat.get("callId")
            if cid:
                tool_calls[cid] = dat.get("name") or "tool"
        elif typ == "tool/result":
            cid = dat.get("toolCallId") or dat.get("callId")
            if cid:
                tool_calls.pop(cid, None)
        elif typ == "approval/asked":
            approvals[dat.get("id") or str(ts)] = dat.get("toolName") or "tool"
        elif typ == "approval/decided":
            approvals.pop(dat.get("id"), None)
        elif typ == "turn/start":
            open_turn = True
        elif typ == "turn/end":
            open_turn = False
    if out["skip"]:
        _dsh_cache[key] = out
        return out
    out["title"] = (titled or fallback_title or clean_text(out["last_user_text"] or "DeepSeek Harness"))[:44]
    out["waiting_approval"] = bool(approvals)
    out["pending"] = [{"name": n, "ts": out["last_event_ts"]} for n in approvals.values()]
    out["running_hint"] = bool(open_turn or approvals)
    out["db_status"] = "waiting" if approvals else ("working" if open_turn else "done")
    _dsh_cache[key] = out
    return out


def collect_dsh(cutoff: int, state=None) -> list:
    if not os.path.isdir(DSH_ROOT):
        return []
    out = []
    for p in glob.glob(os.path.join(DSH_ROOT, "*", "*", "session.v4.jsonl.zstd")):
        try:
            if os.stat(p).st_mtime * 1000 < cutoff:
                continue
        except OSError:
            continue
        rec = parse_dsh(p)
        if not rec or rec.get("skip") or rec["last_event_ts"] < cutoff:
            continue
        out.append(classify_ext("dsh", "dsh:" + rec["id"], rec, state))
    return out


# ---------- 通用小工具（界面型来源共用） ----------
def _join_segs(parts):
    text = ""
    for seg in parts:
        if text and not re.match(r"^[，。；：、！？）】」』”’…,.!?;:)]", seg):
            text += "\n"
        text += seg
    return text.strip()


def _load_json_state(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            return d
    except Exception:
        pass
    return dict(default)


def _save_json_state(path, st):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
    except Exception:
        pass


def _ax_live_item(source, sid_prefix, st, state, ui=None):
    phase = st.get("phase", "done")
    ts = st.get("ts", 0)
    text = st.get("text", "") or ""
    name = SOURCE_NAMES.get(source, source)
    ttl = ((ui or {}).get("title") or "").strip()
    title = (name + " · " + ttl[:40]) if ttl else (name + " · 当前对话")
    rec = {
        "id": "live",
        "title": title,
        "cwd": "",
        "last_user_ts": 0,
        "last_user_text": ((ui or {}).get("last_user") or st.get("user", "") or ""),
        "last_assistant_ts": ts,
        "last_assistant_text": text or (name + (" 正在回复…" if phase == "running" else "（这一轮没有读到文字）")),
        "last_event_ts": ts,
        "pending": [],
        "running_hint": phase == "running",
        "waiting_approval": False,
        "db_status": "ui-generating" if phase == "running" else "ui-done",
        "skip": False,
    }
    # 每条回复用自己的 id：点过看过了只收掉这一条，下次新回复照样会亮起来
    sid = sid_prefix + hashlib.md5((st.get("user", "") + "|" + text).encode("utf-8")).hexdigest()[:12]
    it = classify_ext(source, sid, rec, state)
    if phase == "running":
        it["kind"] = "running" if (now_ms() - ts) < 1800 * 1000 else "stalled"
    return it


def _collect_ax_live(source, sid_prefix, state_file, snapshot_fn, parser, cutoff, state=None):
    now = now_ms()
    txt = snapshot_fn()
    st = _load_json_state(state_file, {"phase": "idle", "ts": 0, "text": "", "last": "", "user": ""})
    if st.get("ts", 0) < cutoff and st.get("phase") in ("running", "done"):
        # 太老的旧卡片不再摆出来，状态也一并清空
        st = {"phase": "idle", "ts": 0, "text": "", "last": "", "user": ""}
    items = []
    if not txt:
        if st.get("phase") in ("running", "done") and st.get("ts", 0) >= cutoff and st.get("text"):
            items.append(_ax_live_item(source, sid_prefix, st, state, None))
        return items
    ui = parser(txt) or {}
    phase = st.get("phase", "idle")
    prev = st.get("last", "")
    last = (ui.get("last_assistant") or "").strip()
    user = (ui.get("last_user") or "").strip()
    changed = False
    if ui.get("running"):
        new = {"phase": "running", "ts": now, "text": last or st.get("text", ""), "last": last or prev, "user": user or st.get("user", "")}
        if phase != "running" or st.get("text") != new["text"]:
            changed = True
        st, phase = new, "running"
    elif phase == "running":
        st = {"phase": "done", "ts": now, "text": last or st.get("text", ""), "last": last or prev, "user": user or st.get("user", "")}
        phase, changed = "done", True
    elif last and prev and last != prev:
        # 回复太快没赶上“正在回复”，但最后一条变了 → 也算刚完成
        st = {"phase": "done", "ts": now, "text": last, "last": last, "user": user}
        phase, changed = "done", True
    elif last and not prev:
        # 第一次读到：把最新这条当作刚完成摆上来（点过看过了才会收掉）
        st = {"phase": "done", "ts": now, "text": last, "last": last, "user": user}
        phase, changed = "done", True
    elif user and not st.get("user"):
        st = dict(st, user=user)
        changed = True
    if changed:
        _save_json_state(state_file, st)
    if phase in ("running", "done") and st.get("text"):
        items.append(_ax_live_item(source, sid_prefix, st, state, ui))
    return items


# ---------- Muse 桌面版：没有可用的本地会话记录，读界面 AX 文字 ----------
MUSE_APP = "com.meta.endo"
MUSE_STATE_FILE = os.path.join(HERE, "muse_state.json")
MUSE_GEN_RE = re.compile(r"停止(?:生成|回答|输出|响应)|正在(?:生成|思考|回答)|思考中|生成中|Stop (?:generating|responding)")
_muse_lock = threading.Lock()
_muse_ax_cache = {"ts": 0.0, "text": None}


def _muse_snapshot():
    now = time.time()
    with _muse_lock:
        if now - _muse_ax_cache["ts"] < 6.0:
            return _muse_ax_cache["text"]
    txt = _kimi_get_app_state(timeout=8.0, app=MUSE_APP)
    with _muse_lock:
        _muse_ax_cache["ts"] = time.time()
        _muse_ax_cache["text"] = txt
    return txt


def parse_muse_ui(txt: str) -> dict:
    lines = (txt or "").splitlines()
    out = {"title": "", "running": False, "last_user": "", "last_assistant": ""}
    m = re.search(r"AXButton \((.+?) 打开聊天和旁聊\)", txt or "")
    if m:
        out["title"] = m.group(1).strip()
    si = ei = None
    for i, l in enumerate(lines):
        if si is None and "AXGroup (聊天消息)" in l:
            si = i
            continue
        if si is not None and "AXTextArea" in l:
            ei = i
            break
    if si is None or ei is None or ei <= si:
        return out
    region = lines[si + 1:ei]
    out["running"] = bool(MUSE_GEN_RE.search("\n".join(region)))
    role = None
    u_parts, a_parts = [], []
    for l in region:
        m = re.search(r'AXStaticText = "(.*)"\s*$', l)
        if not m:
            continue
        t = m.group(1).strip()
        if not t:
            continue
        if t in ("你：", "你:"):
            role = "user"
            continue
        if role is None:
            continue
        if re.match(r"^\d{1,2}:\d{2}$", t):
            continue
        if role == "user":
            u_parts.append(t)
            role = "assistant"
        else:
            a_parts.append(t)
    if u_parts:
        out["last_user"] = _join_segs(u_parts)
    if a_parts:
        out["last_assistant"] = _join_segs(a_parts)
    return out


def collect_muse(cutoff: int, state=None) -> list:
    return _collect_ax_live("muse", "muse:", MUSE_STATE_FILE, _muse_snapshot, parse_muse_ui, cutoff, state)


# ---------- 豆包：读界面（无本地记录可读，借助本机 KimiCU 驱动拿 AX 文字） ----------
KIMI_CU = "/Applications/KimiCU.app/Contents/MacOS/kimi-cu"
DOUBAO_STATE_FILE = os.path.join(HERE, "doubao_state.json")
DOUBAO_GEN_RE = re.compile(r"停止(?:生成|回答|输出|响应)|正在(?:生成|思考|回答)|思考中|生成中")
_doubao_lock = threading.Lock()
_doubao_ax_cache = {"ts": 0.0, "text": None}


def _app_is_running(bundle_id: str) -> bool:
    """只读判断 App 是否在运行；绝不启动它。运行中返回 True。"""
    try:
        r = subprocess.run(
            ["lsappinfo", "find", "bundleID=" + bundle_id],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, timeout=2,
        )
        return bool(r.stdout and "ASN:" in r.stdout)
    except Exception:
        return False


def _kimi_get_app_state(timeout=4.0, app="com.bot.pc.doubao"):
    """起一个短命的 kimi-cu MCP 进程，取指定 App 窗口的 AX 文字。失败返回 None。"""
    # 闸门：只有用户已主动打开的 App 才读取；没开就跳过，绝不调用会拉起 App 的 KimiCU。
    if not _app_is_running(app):
        return None
    if not os.path.isfile(KIMI_CU):
        return None
    env = {
        "HOME": HOME,
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "LANG": os.environ.get("LANG", "zh_CN.UTF-8"),
        "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
    }
    try:
        p = subprocess.Popen(
            [KIMI_CU, "mcp", "-s", "user"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1, env=env,
        )
    except Exception:
        return None
    deadline = time.time() + timeout

    def send(obj):
        p.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        p.stdin.flush()

    def wait(mid):
        while time.time() < deadline:
            r, _, _ = select.select([p.stdout], [], [], max(0.01, deadline - time.time()))
            if not r:
                return None
            line = p.stdout.readline()
            if not line:
                return None
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("id") == mid:
                return o
        return None

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "wb-taskboard", "version": "1.0"}}})
        if not wait(1):
            return None
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
              "params": {"name": "get_app_state", "arguments": {"app": app, "mode": "ax"}}})
        r = wait(2)
        if not r or "result" not in r:
            return None
        parts = []
        for c in r["result"].get("content", []):
            if isinstance(c, dict) and c.get("type") == "text":
                parts.append(c.get("text") or "")
        return "\n".join(parts) or None
    except Exception:
        return None
    finally:
        try:
            p.kill()
        except Exception:
            pass


def _doubao_snapshot():
    now = time.time()
    with _doubao_lock:
        if now - _doubao_ax_cache["ts"] < 6.0:
            return _doubao_ax_cache["text"]
    txt = _kimi_get_app_state()
    with _doubao_lock:
        _doubao_ax_cache["ts"] = time.time()
        _doubao_ax_cache["text"] = txt
    return txt


def parse_doubao_ui(txt: str) -> dict:
    lines = txt.splitlines()
    recent = []
    section = None
    for l in lines:
        if 'AXStaticText = "置顶"' in l:
            section = "pinned"; continue
        if 'AXStaticText = "项目"' in l:
            section = "project"; continue
        if 'AXStaticText = "最近"' in l:
            section = "recent"; continue
        m = re.search(r"AXLink \((.*?)\) .*URL: chrome://doubao-chat/chat/(\d+)", l)
        if m and section == "recent":
            t = m.group(1).strip()
            for suf in (" 归档对话 更多", " 归档对话", " 更多"):
                if t.endswith(suf):
                    t = t[: -len(suf)].strip()
            if t:
                recent.append((m.group(2), t))
    generating = bool(DOUBAO_GEN_RE.search(txt))
    # 对话正文在输入框上方的 AXGroup (doc_editor) 里（不含 AXTextArea 的那个）：
    # 第一条 AXStaticText 是用户提问，后面到操作按钮之前的是回复正文
    end = len(lines)
    for i, l in enumerate(lines):
        if "AXTextArea" in l:
            end = i
            break
    user = ""
    main = []
    started = False
    for l in lines[:end]:
        if not started:
            if "AXGroup (doc_editor)" in l:
                started = True
            continue
        if "AXGroup (doc_editor)" in l:
            break
        m = re.search(r'AXStaticText = "(.*)"\s*$', l)
        if m:
            t = m.group(1).strip()
            if t:
                if not user:
                    user = t
                else:
                    main.append(t)
            continue
        if user and re.search(r"AXButton |AXPopUpButton |AXCheckBox ", l):
            break
    return {"recent": recent, "generating": generating, "main_text": "\n".join(main).strip(), "user_text": user}


def _load_doubao_state() -> dict:
    try:
        with open(DOUBAO_STATE_FILE, "r", encoding="utf-8") as f:
            st = json.load(f)
        if isinstance(st, dict):
            return st
    except Exception:
        pass
    return {"phase": "idle", "ts": 0, "text": ""}


def _save_doubao_state(st: dict):
    try:
        with open(DOUBAO_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
    except Exception:
        pass


def collect_doubao(cutoff: int, state=None) -> list:
    now = now_ms()
    txt = _doubao_snapshot()
    st = _load_doubao_state()
    items = []
    if not txt:
        # 豆包没开 / 读不到界面：只保留之前抓到的完成记录
        if st.get("phase") == "done" and st.get("ts", 0) >= cutoff:
            items.append(_doubao_live_item(st, state))
        return items
    ui = parse_doubao_ui(txt)
    phase = st.get("phase", "idle")
    changed = False
    user_txt = ui.get("user_text") or st.get("user", "")
    if ui["generating"]:
        new = {"phase": "running", "ts": now, "text": ui["main_text"] or st.get("text", ""), "user": user_txt}
        if phase != "running" or st.get("text") != new["text"]:
            changed = True
        st = new
        phase = "running"
    elif phase == "running":
        # 上一轮还在生成，这一轮已经停了 → 刚完成
        st = {"phase": "done", "ts": now, "text": ui["main_text"] or st.get("text", ""), "user": user_txt}
        phase = "done"
        changed = True
    elif ui["main_text"] and ui["main_text"] != st.get("text"):
        # 回复太快没赶上“正在生成”，但正文变了 → 也算刚完成
        st = {"phase": "done", "ts": now, "text": ui["main_text"], "user": user_txt}
        phase, changed = "done", True
    if changed:
        _save_doubao_state(st)
    if phase in ("running", "done"):
        items.append(_doubao_live_item(st, state))
    # 侧边栏「最近」的会话标题（只是列出来，不代表状态）
    for cid, title in ui["recent"][:10]:
        items.append({
            "id": "doubao:c" + cid,
            "source": "doubao",
            "source_name": SOURCE_NAMES["doubao"],
            "title": title,
            "cwd": "",
            "workspace": "豆包",
            "kind": "idle",
            "question": False,
            "unseen": False,
            "answered": False,
            "is_auto": False,
            "flag": "",
            "pending": [],
            "last_event_ts": 0,
            "last_assistant_ts": 0,
            "last_user_ts": 0,
            "last_user_text": "",
            "snippet": "豆包侧边栏 · 最近对话",
            "full_text": "",
            "db_status": "ui",
            "started_ts": 0,
        })
    return items


def _doubao_live_item(st: dict, state) -> dict:
    phase = st.get("phase", "done")
    ts = st.get("ts", 0)
    text = st.get("text", "") or ""
    rec = {
        "id": "live",
        "title": "豆包 · 当前对话",
        "cwd": "",
        "last_user_ts": 0,
        "last_user_text": st.get("user", ""),
        "last_assistant_ts": ts,
        "last_assistant_text": text or ("豆包正在回复…" if phase == "running" else "（这一轮没有读到文字）"),
        "last_event_ts": ts,
        "pending": [],
        "running_hint": phase == "running",
        "waiting_approval": False,
        "db_status": "ui-generating" if phase == "running" else "ui-done",
        "skip": False,
    }
    # 每条回复用自己的 id：点过看过了只收掉这一条，下次新回复照样亮起来
    sid = "doubao:" + hashlib.md5((st.get("user", "") + "|" + text).encode("utf-8")).hexdigest()[:12]
    it = classify_ext("doubao", sid, rec, state)
    if phase == "running":
        it["kind"] = "running" if (now_ms() - ts) < 1800 * 1000 else "stalled"
    return it


# ---------- Dot：ChatGPT 桌面端里的 Dot 对话，没有本地记录，同样读界面 AX 文字 ----------
DOT_APP = "com.openai.codex"
DOT_STATE_FILE = os.path.join(HERE, "dot_state.json")
DOT_GEN_RE = re.compile(r"正在(?:输入|生成|思考|回复)|停止(?:生成|回答|思考)")
DOT_TS_RE = re.compile(r"^(\d{1,2}:\d{2}|(?:昨天|今天|星期[一二三四五六日天])\s*\d{1,2}:\d{2}|\d{1,2}月\d{1,2}日)$")
_dot_lock = threading.Lock()
_dot_ax_cache = {"ts": 0.0, "text": None}


def _dot_snapshot():
    now = time.time()
    with _dot_lock:
        if now - _dot_ax_cache["ts"] < 6.0:
            return _dot_ax_cache["text"]
    txt = _kimi_get_app_state(timeout=8.0, app=DOT_APP)
    with _dot_lock:
        _dot_ax_cache["ts"] = time.time()
        _dot_ax_cache["text"] = txt
    return txt


def parse_dot_ui(txt: str) -> dict:
    """从 ChatGPT 窗口的 AX 文字里拆出当前对话。界面改版前后两种结构都认。"""
    lines = (txt or "").splitlines()
    out = {"title": "", "running": False, "messages": [], "last_dot": "", "last_user": ""}
    for l in lines[:40]:
        m = re.search(r"- window_title:\s*(.*)$", l)
        if m:
            out["title"] = m.group(1).strip()
            break
    si = ei = None
    for i, l in enumerate(lines):
        if si is None and "AXGroup (对话)" in l:
            si = i
            continue
        if si is not None and i > si and "AXTextArea" in l:
            ei = i
            break
    if si is None or ei is None or ei <= si:
        return out
    region = lines[si + 1:ei]
    out["running"] = bool(DOT_GEN_RE.search("\n".join(region)))
    role = None
    buf = []

    def flush():
        nonlocal buf, role
        if role and buf:
            text = _join_segs(buf)
            if text:
                out["messages"].append({"role": role, "text": text})
                if role == "Dot":
                    out["last_dot"] = text
                else:
                    out["last_user"] = text
        buf = []

    role_pats = [
        (re.compile(r"AXHeading \((?:你说|你)[：:]"), "你"),
        (re.compile(r"AXHeading \((?:ChatGPT|Dot)\s*说[：:]"), "Dot"),
        (re.compile(r"AXGroup \((?:Dot|ChatGPT)\)\s*$"), "Dot"),
        (re.compile(r"AXGroup \(你\)\s*$"), "你"),
    ]
    stop_re = re.compile(r"AXHeading \((?:最新一条回复|Latest reply)")
    for l in region:
        if stop_re.search(l):
            flush()
            role = None
            continue
        matched = None
        for rx, r in role_pats:
            if rx.search(l):
                matched = r
                break
        if matched:
            flush()
            role = matched
            continue
        if role is None:
            continue
        m = re.search(r'AXStaticText = "(.*)"\s*$', l)
        if not m:
            continue
        t = m.group(1).strip()
        if not t or t in ("你说：", "你说:", "ChatGPT 说：", "ChatGPT 说:", "你", "Dot", "ChatGPT") or DOT_TS_RE.match(t):
            continue
        if t.startswith("ChatGPT 可能会出错") or t.startswith("ChatGPT can make mistakes"):
            continue
        if t.startswith("你说：") or t.startswith("你说:") or t.startswith("ChatGPT 说：") or t.startswith("ChatGPT 说:"):
            continue
        buf.append(t)
    flush()
    return out


def _load_dot_state() -> dict:
    try:
        with open(DOT_STATE_FILE, "r", encoding="utf-8") as f:
            st = json.load(f)
        if isinstance(st, dict):
            return st
    except Exception:
        pass
    return {"phase": "idle", "ts": 0, "text": "", "last_dot": ""}


def _save_dot_state(st: dict):
    try:
        with open(DOT_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
    except Exception:
        pass


def collect_dot(cutoff: int, state=None) -> list:
    now = now_ms()
    txt = _dot_snapshot()
    st = _load_dot_state()
    items = []
    if not txt:
        if st.get("phase") in ("running", "done") and st.get("ts", 0) >= cutoff:
            items.append(_dot_live_item(st, state))
        return items
    ui = parse_dot_ui(txt)
    phase = st.get("phase", "idle")
    prev_dot = st.get("last_dot", "")
    last_dot = ui["last_dot"]
    changed = False
    if ui["running"]:
        new = {"phase": "running", "ts": now, "text": last_dot or st.get("text", ""), "last_dot": last_dot or prev_dot}
        if phase != "running" or st.get("text") != new["text"]:
            changed = True
        st, phase = new, "running"
    elif phase == "running":
        # 上一轮还在输入，这一轮停了 → 刚完成
        st = {"phase": "done", "ts": now, "text": last_dot or st.get("text", ""), "last_dot": last_dot or prev_dot}
        phase, changed = "done", True
    elif last_dot and prev_dot and last_dot != prev_dot:
        # 回复太快没赶上“正在输入”，但 Dot 最后一条变了 → 也算刚完成
        st = {"phase": "done", "ts": now, "text": last_dot, "last_dot": last_dot}
        phase, changed = "done", True
    elif last_dot and not prev_dot:
        # 第一次读到：把 Dot 最新这条当作刚完成摆上来（点过“看过了”才会收掉）
        st = {"phase": "done", "ts": now, "text": last_dot, "last_dot": last_dot}
        phase, changed = "done", True
    if changed:
        _save_dot_state(st)
    if phase in ("running", "done") and st.get("text"):
        items.append(_dot_live_item(st, state, ui))
    return items


def _dot_live_item(st: dict, state, ui=None) -> dict:
    phase = st.get("phase", "done")
    ts = st.get("ts", 0)
    text = st.get("text", "") or ""
    win = ((ui or {}).get("title") or "").strip()
    title = "Dot · 当前对话" if win.lower() in ("", "dot", "chatgpt") else "Dot · " + win[:40]
    rec = {
        "id": "live",
        "title": title,
        "cwd": "",
        "last_user_ts": 0,
        "last_user_text": ((ui or {}).get("last_user") or ""),
        "last_assistant_ts": ts,
        "last_assistant_text": text or ("Dot 正在回复…" if phase == "running" else "（这一轮没有读到文字）"),
        "last_event_ts": ts,
        "pending": [],
        "running_hint": phase == "running",
        "waiting_approval": False,
        "db_status": "ui-generating" if phase == "running" else "ui-done",
        "skip": False,
    }
    # 每条 Dot 回复用自己的 id：点过“看过了/忽略”只收掉这一条，下次新回复照样会亮起来
    sid = "dot:" + hashlib.md5((text or "").encode("utf-8")).hexdigest()[:12]
    it = classify_ext("dot", sid, rec, state)
    if phase == "running":
        it["kind"] = "running" if (now_ms() - ts) < 1800 * 1000 else "stalled"
    return it


# ---------- Grok Build：会话记录在 ~/.grok/sessions/<cwd>/<会话id>/ ----------
GROK_ROOT = os.path.join(HOME, ".grok", "sessions")
GROK_RUN_PHASES = {
    "streaming_text", "streaming_reasoning", "streaming_tool", "thinking",
    "running", "tool_call", "tool_executing",
}


def _grok_query_text(t: str) -> str:
    m = re.search(r"<user_query>\s*(.*?)\s*</user_query>", t or "", re.S)
    if m:
        return m.group(1).strip()
    return (t or "").strip()


def parse_grok_session(d: str) -> dict:
    sp = os.path.join(d, "summary.json")
    hp = os.path.join(d, "chat_history.jsonl")
    if not (os.path.isfile(sp) and os.path.isfile(hp)):
        return {}
    try:
        with open(sp, "r", encoding="utf-8") as f:
            s = json.load(f)
    except Exception:
        return {}
    info = s.get("info") or {}
    sid = info.get("id") or os.path.basename(d)
    title = (s.get("generated_title") or s.get("session_summary") or "").strip()
    cwd = info.get("cwd") or ""
    ts = parse_iso_ms(s.get("last_active_at") or s.get("updated_at") or "")
    if not ts:
        try:
            ts = int(os.path.getmtime(hp) * 1000)
        except OSError:
            return {}
    last_user_text, last_asst_text, last_role = "", "", ""
    try:
        with open(hp, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                t = o.get("type")
                if t == "user" and not o.get("synthetic_reason"):
                    txt = _grok_query_text(_blocks_text(o.get("content")))
                    if txt:
                        last_user_text, last_role = txt, "user"
                elif t == "assistant":
                    txt = _blocks_text(o.get("content"))
                    if txt:
                        last_asst_text, last_role = txt, "assistant"
    except OSError:
        return {}
    answered = last_role == "assistant"
    if not title:
        title = clean_text(last_user_text)[:40] or "Grok Build 对话"
    # 是否还在跑：看 events.jsonl 最后一条状态事件（turn_ended = 这一轮结束了）
    running = False
    try:
        with open(os.path.join(d, "events.jsonl"), "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-100:]
        for line in reversed(lines):
            try:
                e = json.loads(line)
            except Exception:
                continue
            if e.get("type") == "turn_ended":
                running = False
                break
            if e.get("type") == "phase_changed":
                running = str(e.get("phase") or "") in GROK_RUN_PHASES
                break
    except OSError:
        pass
    return {
        "id": sid,
        "title": title[:80],
        "cwd": cwd,
        "last_event_ts": ts,
        "last_assistant_ts": ts if answered else 0,
        "last_assistant_text": last_asst_text,
        "last_user_ts": 0 if answered else ts,
        "last_user_text": last_user_text,
        "pending": [],
        "running_hint": bool(running and (now_ms() - ts) < 30 * 60 * 1000),
        "waiting_approval": False,
        "db_status": "grok-running" if running else ("grok-done" if answered else "grok-waiting"),
        "skip": False,
    }


def collect_grok(cutoff: int, state=None) -> list:
    if not os.path.isdir(GROK_ROOT):
        return []
    out = []
    for d in glob.glob(os.path.join(GROK_ROOT, "*", "*")):
        sp = os.path.join(d, "summary.json")
        if not os.path.isfile(sp):
            continue
        try:
            if os.path.getmtime(sp) * 1000 < cutoff:
                continue
        except OSError:
            continue
        rec = parse_grok_session(d)
        if not rec or rec["last_event_ts"] < cutoff:
            continue
        out.append(classify_ext("grok", "grok:" + rec["id"], rec, state))
    return out


# ---------- Grok Build 桌面端新会话库：~/.grok/agent-host-daemon/sessions/<id>/{meta.json,session.sqlite} ----------
# 新版 Grok Build 把对话按条存进 session.sqlite 的 cursorDiskKV，每条消息是一个 JSON blob（role=user/assistant）。
GROK_DESKTOP_ROOT = os.path.join(HOME, ".grok", "agent-host-daemon", "sessions")
_grok_desktop_cache = {}


def _grok_desktop_msgs(dbp: str) -> list:
    """按写入顺序读出会话里的 user / assistant 消息（只读打开，不碰原库）。"""
    con = sqlite3.connect("file:" + dbp + "?mode=ro", uri=True, timeout=2)
    try:
        rows = con.execute(
            "select value from cursorDiskKV where key like 'agentKv:blob:%' order by rowid"
        ).fetchall()
    finally:
        con.close()
    msgs = []
    for (v,) in rows:
        if not isinstance(v, (bytes, bytearray, memoryview)):
            continue
        try:
            o = json.loads(v)
        except Exception:
            continue
        if not isinstance(o, dict):
            continue
        role = o.get("role")
        if role not in ("user", "assistant"):
            continue
        c = o.get("content")
        texts, has_tool, has_img = [], False, False
        if isinstance(c, str):
            texts.append(c)
        elif isinstance(c, list):
            for b in c:
                if not isinstance(b, dict):
                    continue
                t = b.get("type")
                if t == "text":
                    texts.append(b.get("text") or "")
                elif t == "image":
                    has_img = True
                elif t and "tool" in str(t):
                    has_tool = True
        if role == "user":
            q = []
            for t in texts:
                if "<user_query>" in t:
                    qt = _grok_query_text(t)
                    if qt:
                        q.append(qt)
            if q:  # 纯 <user_info> / system-reminder 包装不算用户说话
                msgs.append({"role": "user", "text": "\n".join(q), "has_tool": False, "has_img": has_img})
        else:
            txt = "\n".join(x for x in texts if x).strip()
            if txt or has_tool:
                msgs.append({"role": "assistant", "text": txt, "has_tool": has_tool, "has_img": False})
    return msgs


def parse_grok_desktop_session(d: str, meta=None, ts: int = 0) -> dict:
    mp = os.path.join(d, "meta.json")
    dbp = os.path.join(d, "session.sqlite")
    if not (os.path.isfile(mp) and os.path.isfile(dbp)):
        return {}
    if meta is None:
        try:
            with open(mp, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except Exception:
            return {}
    sid = meta.get("sessionId") or os.path.basename(d)
    if not ts:
        ts = int(meta.get("updatedAtMs") or 0)
    if not ts:
        try:
            ts = int(os.path.getmtime(dbp) * 1000)
        except OSError:
            return {}
    try:
        wal = dbp + "-wal"
        key = (
            d, os.path.getmtime(dbp), os.path.getmtime(mp),
            os.path.getmtime(wal) if os.path.exists(wal) else 0,
            os.path.getsize(wal) if os.path.exists(wal) else 0,
        )
    except OSError:
        return {}
    msgs = _grok_desktop_cache.get(key)
    if msgs is None:
        try:
            msgs = _grok_desktop_msgs(dbp)
        except Exception:
            msgs = []
        if len(_grok_desktop_cache) > 300:
            _grok_desktop_cache.clear()
        _grok_desktop_cache[key] = msgs
    if not msgs:
        return {}
    idx_u = idx_a = -1
    for i, m in enumerate(msgs):
        if m["role"] == "user" and m["text"].strip():
            idx_u = i
        elif m["role"] == "assistant" and m["text"].strip():
            idx_a = i
    last = msgs[-1]
    # 最后一条是用户刚发的，或助手还在调工具 → 正在跑；最后一条是助手正文 → 已回复
    running = (last["role"] == "user") or bool(last.get("has_tool"))
    answered = (idx_a > idx_u) and not running
    last_user_text = msgs[idx_u]["text"] if idx_u >= 0 else ""
    last_asst_text = msgs[idx_a]["text"] if idx_a >= 0 else ""
    cwd = ""
    wp = meta.get("workspacePaths") or []
    if wp:
        cwd = wp[0] or ""
    title = (meta.get("title") or "").strip() or clean_text(last_user_text)[:40] or "Grok Build 对话"
    return {
        "id": sid,
        "title": title[:80],
        "cwd": cwd,
        "last_event_ts": ts,
        "last_assistant_ts": ts if answered else 0,
        "last_assistant_text": last_asst_text,
        "last_user_ts": 0 if answered else ts,
        "last_user_text": last_user_text,
        "pending": [],
        "running_hint": bool(running),
        "waiting_approval": False,
        "db_status": "grok-running" if running else ("grok-done" if answered else "grok-waiting"),
        "skip": False,
    }


def collect_grok_desktop(cutoff: int, state=None) -> list:
    if not os.path.isdir(GROK_DESKTOP_ROOT):
        return []
    out = []
    for d in glob.glob(os.path.join(GROK_DESKTOP_ROOT, "*")):
        mp = os.path.join(d, "meta.json")
        dbp = os.path.join(d, "session.sqlite")
        if not (os.path.isfile(mp) and os.path.isfile(dbp)):
            continue
        try:
            with open(mp, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except Exception:
            continue
        if meta.get("isArchived"):
            continue
        ts = int(meta.get("updatedAtMs") or 0)
        if not ts:
            try:
                ts = int(os.path.getmtime(mp) * 1000)
            except OSError:
                continue
        if ts < cutoff:
            continue
        rec = parse_grok_desktop_session(d, meta, ts)
        if not rec:
            continue
        out.append(classify_ext("grok", "grok:" + rec["id"], rec, state))
    return out


# ---------- Grok Bot：桌面端里的 Bot 对话，没有本地记录，读界面 AX 文字 ----------
GROKBOT_APP = "com.anysphere.sand"
GROKBOT_STATE_FILE = os.path.join(HERE, "grokbot_state.json")
GROKBOT_MSG_RE = re.compile(r"^(\s*)- \[\d+\] AXGroup \((.+?)\s+(\d{1,2}:\d{2}:\d{2})\)\s*$")
GROKBOT_TIME_RE = re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?$")
_grokbot_lock = threading.Lock()
_grokbot_ax_cache = {"ts": 0.0, "text": None}


def _grokbot_snapshot():
    now = time.time()
    with _grokbot_lock:
        if now - _grokbot_ax_cache["ts"] < 6.0:
            return _grokbot_ax_cache["text"]
    txt = _kimi_get_app_state(timeout=10.0, app=GROKBOT_APP)
    with _grokbot_lock:
        _grokbot_ax_cache["ts"] = time.time()
        _grokbot_ax_cache["text"] = txt
    return txt


def parse_grokbot_ui(txt: str) -> dict:
    """从 Grok Bot 窗口的 AX 文字里拆出当前对话。"""
    lines = (txt or "").splitlines()
    out = {"bot": "", "running": False, "messages": [], "last_bot": "", "last_user": ""}
    for l in lines:
        m = re.search(r"AXHeading \((.*)\)\s*$", l)
        if m:
            out["bot"] = m.group(1).strip()
            break
    si = ei = None
    for i, l in enumerate(lines):
        if si is None and "AXGroup (对话记录)" in l:
            si = i
            continue
        if si is not None and "AXTextArea" in l:
            ei = i
            break
    if si is None or ei is None or ei <= si:
        return out
    region = lines[si:ei]
    for l in region:
        if "AXButton (" in l and re.search(r"停止", l):
            out["running"] = True
            break
        m = re.search(r'AXStaticText = "(.*)"\s*$', l)
        if m and re.match(r"^(正在(?:生成|思考|输入|回复)|思考中|生成中)[…\.。\s]*$", m.group(1).strip()):
            out["running"] = True
            break
    base = len(lines[si]) - len(lines[si].lstrip()) + 2
    starts = []
    for i in range(si + 1, ei):
        m = GROKBOT_MSG_RE.match(lines[i])
        if not m or len(m.group(1)) != base:
            continue
        role = m.group(2).strip()
        if role and not role[0].isdigit():
            starts.append((i, role))
    for k, (i0, role) in enumerate(starts):
        i1 = starts[k + 1][0] if k + 1 < len(starts) else ei
        parts = []
        for l in lines[i0:i1]:
            m = re.search(r'AXStaticText = "(.*)"\s*$', l)
            if not m:
                continue
            t = m.group(1).strip()
            if not t or t == "你" or t == role or GROKBOT_TIME_RE.match(t):
                continue
            parts.append(t)
        text = ""
        for seg in parts:
            if text and not re.match(r"^[，。；：、！？）】」』”’…,.!?;:)]", seg):
                text += "\n"
            text += seg
        text = text.strip()
        if not text:
            continue
        is_user = role == "你"
        out["messages"].append({"role": "user" if is_user else "bot", "text": text})
        if is_user:
            out["last_user"] = text
        else:
            out["last_bot"] = text
    return out


def _load_grokbot_state() -> dict:
    try:
        with open(GROKBOT_STATE_FILE, "r", encoding="utf-8") as f:
            st = json.load(f)
        if isinstance(st, dict) and isinstance(st.get("bots"), dict):
            return st
    except Exception:
        pass
    return {"bots": {}}


def _save_grokbot_state(st: dict):
    try:
        with open(GROKBOT_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
    except Exception:
        pass


def collect_grokbot(cutoff: int, state=None) -> list:
    now = now_ms()
    txt = _grokbot_snapshot()
    st = _load_grokbot_state()
    bots = st.setdefault("bots", {})
    items = []
    if not txt:
        last = st.get("last") or ""
        cur = bots.get(last)
        if last and cur and cur.get("phase") in ("running", "done") and cur.get("ts", 0) >= cutoff:
            items.append(_grokbot_live_item(last, cur, state))
        return items
    ui = parse_grokbot_ui(txt)
    bot = (ui.get("bot") or "Grok Bot").strip() or "Grok Bot"
    cur = bots.get(bot) or {"phase": "idle", "ts": 0, "text": "", "last_bot": ""}
    phase = cur.get("phase", "idle")
    prev = cur.get("last_bot", "")
    last_bot = ui.get("last_bot", "")
    changed = False
    if ui.get("running"):
        new = {"phase": "running", "ts": now, "text": last_bot or cur.get("text", ""), "last_bot": last_bot or prev}
        if phase != "running" or cur.get("text") != new["text"]:
            changed = True
        cur, phase = new, "running"
    elif phase == "running":
        # 上一轮还在生成，这一轮停了 → 刚完成
        cur = {"phase": "done", "ts": now, "text": last_bot or cur.get("text", ""), "last_bot": last_bot or prev}
        phase, changed = "done", True
    elif last_bot and prev and last_bot != prev:
        # 回复太快没赶上“正在生成”，但最后一条变了 → 也算刚完成
        cur = {"phase": "done", "ts": now, "text": last_bot, "last_bot": last_bot}
        phase, changed = "done", True
    elif last_bot and not prev:
        # 第一次读到：把最新这条当作刚完成摆上来（点过“看过了”才会收掉）
        cur = {"phase": "done", "ts": now, "text": last_bot, "last_bot": last_bot}
        phase, changed = "done", True
    bots[bot] = cur
    if st.get("last") != bot:
        st["last"] = bot
        changed = True
    if changed:
        _save_grokbot_state(st)
    if phase in ("running", "done") and cur.get("text"):
        items.append(_grokbot_live_item(bot, cur, state, ui))
    return items


def _grokbot_live_item(bot: str, st: dict, state, ui=None) -> dict:
    phase = st.get("phase", "done")
    ts = st.get("ts", 0)
    text = st.get("text", "") or ""
    title = "Grok Bot · 当前对话" if bot in ("", "Grok Bot") else "Grok Bot · " + bot[:40]
    rec = {
        "id": "live",
        "title": title,
        "cwd": "",
        "last_user_ts": 0,
        "last_user_text": ((ui or {}).get("last_user") or ""),
        "last_assistant_ts": ts,
        "last_assistant_text": text or ("Grok Bot 正在回复…" if phase == "running" else "（这一轮没有读到文字）"),
        "last_event_ts": ts,
        "pending": [],
        "running_hint": phase == "running",
        "waiting_approval": False,
        "db_status": "ui-generating" if phase == "running" else "ui-done",
        "skip": False,
    }
    # 每条回复用自己的 id：点过“看过了”只收掉这一条，下次新回复照样会亮起来
    sid = "grokbot:" + hashlib.md5((bot + "|" + text).encode("utf-8")).hexdigest()[:12]
    it = classify_ext("grokbot", sid, rec, state)
    if phase == "running":
        it["kind"] = "running" if (now_ms() - ts) < 1800 * 1000 else "stalled"
    return it


# ---------- Claude 桌面端（claude.ai 的 Electron 外壳，没有本地会话文件，读界面 AX 文字） ----------
CLAUDE_APP = "com.anthropic.claudefordesktop"
CLAUDEAPP_STATE_FILE = os.path.join(HERE, "claudeapp_state.json")
CLAUDE_GEN_RE = re.compile(r"Stop (?:response|generating)|Claude is (?:thinking|responding|working)|停止(?:生成|回复|响应)")
_claudeapp_lock = threading.Lock()
_claudeapp_ax_cache = {"ts": 0.0, "text": None}


def _claudeapp_snapshot():
    now = time.time()
    with _claudeapp_lock:
        if now - _claudeapp_ax_cache["ts"] < 6.0:
            return _claudeapp_ax_cache["text"]
    txt = _kimi_get_app_state(timeout=10.0, app=CLAUDE_APP)
    with _claudeapp_lock:
        _claudeapp_ax_cache["ts"] = time.time()
        _claudeapp_ax_cache["text"] = txt
    return txt


def parse_claudeapp_ui(txt: str) -> dict:
    lines = (txt or "").splitlines()
    out = {"title": "", "running": False, "last_user": "", "last_assistant": ""}
    for l in lines[:30]:
        m = re.search(r"- window_title:\s*(.*)$", l)
        if m:
            t = m.group(1).strip()
            t = re.sub(r"\s+[—–-]\s+Claude\s*$", "", t).strip()
            out["title"] = t
            break
    si = ei = None
    for i, l in enumerate(lines):
        if si is None and "AXGroup (Chat messages)" in l:
            si = i
            continue
        if si is not None and "AXTextArea" in l:
            ei = i
            break
    if si is None or ei is None or ei <= si:
        return out
    region = lines[si + 1:ei]
    out["running"] = bool(CLAUDE_GEN_RE.search("\n".join(region)))
    cur = None
    u_parts, a_parts = [], []

    def flush():
        nonlocal cur, u_parts, a_parts
        if cur == "user" and u_parts:
            out["last_user"] = _join_segs(u_parts)
        elif cur == "assistant" and a_parts:
            out["last_assistant"] = _join_segs(a_parts)
        u_parts, a_parts = [], []

    for l in region:
        if re.search(r"AXHeading \((?:You said|你说|你问)", l):
            flush()
            cur = "user"
            continue
        if re.search(r"AXHeading \((?:Claude responded|Claude 回复|Claude 说)", l):
            flush()
            cur = "assistant"
            continue
        m = re.search(r'AXStaticText = "(.*)"\s*$', l)
        if not m or cur is None:
            continue
        t = m.group(1).strip()
        if not t:
            continue
        if t.startswith("You said:") or t.startswith("Claude responded:") or t.startswith("你说") or t.startswith("Claude 回复"):
            continue
        if t.startswith("Use the up and down arrow keys"):
            continue
        if re.match(r"^\d{1,2}:\d{2}\s*(?:AM|PM)?$", t):
            continue
        (u_parts if cur == "user" else a_parts).append(t)
    flush()
    return out


def collect_claudeapp(cutoff: int, state=None) -> list:
    return _collect_ax_live("claude", "claudeapp:", CLAUDEAPP_STATE_FILE, _claudeapp_snapshot, parse_claudeapp_ui, cutoff, state)


# ---------- Grok 网页（装在 Edge 里的 grok.com 应用，没有本地会话文件，读界面 AX 文字） ----------
GROKWEB_APP = "com.microsoft.edgemac.app.ggjocahimgaohmigbfhghnlfcnjemagj"
GROKWEB_STATE_FILE = os.path.join(HERE, "grokweb_state.json")
GROKWEB_GEN_RE = re.compile(r"正在思考|思考中|Grok is thinking|Stop (?:generating|responding)|停止(?:生成|回复)")
_grokweb_lock = threading.Lock()
_grokweb_ax_cache = {"ts": 0.0, "text": None}


def _grokweb_snapshot():
    now = time.time()
    with _grokweb_lock:
        if now - _grokweb_ax_cache["ts"] < 6.0:
            return _grokweb_ax_cache["text"]
    txt = _kimi_get_app_state(timeout=10.0, app=GROKWEB_APP)
    with _grokweb_lock:
        _grokweb_ax_cache["ts"] = time.time()
        _grokweb_ax_cache["text"] = txt
    return txt


def parse_grokweb_ui(txt: str) -> dict:
    lines = (txt or "").splitlines()
    out = {"title": "", "running": False, "last_user": "", "last_assistant": ""}
    m = re.search(r"AXWebArea \((.+?) - Grok\)", txt or "")
    if m:
        out["title"] = m.group(1).strip()
    si = ei = None
    for i, l in enumerate(lines):
        if si is None and "AXGroup (对话)" in l:
            si = i
            continue
        if si is not None and "AXTextArea" in l:
            ei = i
            break
    if si is None or ei is None or ei <= si:
        return out
    region = lines[si + 1:ei]
    out["running"] = bool(GROKWEB_GEN_RE.search("\n".join(region)))
    role = None
    buf = []

    def flush():
        nonlocal buf, role
        if role and buf:
            text = _join_segs(buf)
            if text:
                if role == "user":
                    out["last_user"] = text
                else:
                    out["last_assistant"] = text
        buf = []

    for l in region:
        if re.match(r"^\s*-\s*\[\d+\] AXGroup \(你\)\s*$", l):
            flush()
            role = "user"
            continue
        if re.match(r"^\s*-\s*\[\d+\] AXGroup \(Grok\)\s*$", l):
            flush()
            role = "assistant"
            continue
        m = re.search(r'AXStaticText = "(.*)"\s*$', l)
        if not m or role is None:
            continue
        t = m.group(1).strip()
        if not t or t in ("你", "Grok"):
            continue
        if t.startswith("Grok 已完成回复") or t.startswith("跳至主要内容") or t.startswith("Grok 可能会出错") or t.startswith("Grok is AI") or t.startswith("内容由"):
            continue
        if re.match(r"^\d{1,2}:\d{2}$", t):
            continue
        buf.append(t)
    flush()
    return out


def collect_grokweb(cutoff: int, state=None) -> list:
    return _collect_ax_live("grokweb", "grokweb:", GROKWEB_STATE_FILE, _grokweb_snapshot, parse_grokweb_ui, cutoff, state)


def classify_ext(source: str, sid: str, rec: dict, state) -> dict:
    now = now_ms()
    a_ts = rec.get("last_assistant_ts", 0)
    u_ts = rec.get("last_user_ts", 0)
    a_text = rec.get("last_assistant_text", "") or ""
    pending = rec.get("pending", [])
    last_event = rec.get("last_event_ts", 0)
    answered = bool(a_ts and a_ts > u_ts)
    unseen = False
    flag = ""
    seen_ts = 0
    if state is not None:
        seen_map = state.get("seen", {})
        baseline = state.get("install_ts", now)
        seen_ts = seen_map.get(sid, baseline)
        unseen = bool(a_ts and a_ts > seen_ts)
        flag = state.get("flag", {}).get(sid) or ""
    question = bool(a_text) and looks_like_question(a_text)
    age = (now - last_event) / 1000
    if rec.get("waiting_approval"):
        kind = "waiting_choice"
    elif pending:
        kind = "running" if age < RUNNING_FRESH else "stalled"
    elif rec.get("running_hint"):
        kind = "running" if age < 1800 else "stalled"
    elif answered:
        acknowledged = bool(state is not None and (sid in state.get("seen", {})) and not unseen)
        if flag == "action":
            kind = "action"
        elif question and not acknowledged:
            kind = "question"
        elif unseen:
            kind = "done"
        else:
            kind = "seen"
    else:
        kind = "running" if age < RUNNING_FRESH else "idle"
    if flag == "ignore" and kind != "running":
        kind = "ignored"
    snippet_src = a_text if answered else rec.get("last_user_text", "")
    cwd = rec.get("cwd") or ""
    workspace = os.path.basename(cwd.rstrip("/")) if cwd else ""
    return {
        "id": sid,
        "source": source,
        "source_name": SOURCE_NAMES.get(source, source),
        "title": rec.get("title") or "（未命名对话）",
        "cwd": cwd,
        "workspace": workspace,
        "kind": kind,
        "question": question,
        "unseen": bool(unseen and answered),
        "answered": answered,
        "is_auto": False,
        "flag": flag,
        "pending": [p["name"] for p in pending],
        "last_event_ts": last_event,
        "last_assistant_ts": a_ts,
        "last_user_ts": u_ts,
        "last_user_text": clean_text(rec.get("last_user_text", ""))[:120],
        "snippet": clean_text(snippet_src)[:220],
        "full_text": clean_full(a_text)[:4000] if answered else "",
        "db_status": rec.get("db_status", ""),
        "started_ts": 0,
    }


# ---------- 汇总 ----------
def classify(row: dict, tr: dict, state: dict) -> dict:
    sid = row["id"]
    now = now_ms()
    a_ts = tr.get("last_assistant_ts", 0)
    u_ts = tr.get("last_user_ts", 0)
    a_text = tr.get("last_assistant_text", "")
    pending = tr.get("pending", [])
    pending_ask = [p for p in pending if p["name"] == "AskUserQuestion"]
    pending_other = [p for p in pending if p["name"] != "AskUserQuestion"]
    # 挂起的工具调用按「调用发起时间」算新鲜度：结果行丢了的旧调用不能一直让人误以为还在跑
    fresh_other = [p for p in pending_other if now - p.get("ts", 0) < RUNNING_FRESH * 1000]
    last_event = tr.get("last_event_ts", 0)

    seen_map = state.get("seen", {})
    baseline = state.get("install_ts", now)
    seen_ts = seen_map.get(sid, baseline)
    unseen = bool(a_ts and a_ts > seen_ts)
    answered = a_ts > u_ts  # 最后一条是助手的回复（用户还没接着说话）
    flag = state.get("flag", {}).get(sid)
    is_auto = bool(row.get("is_background_automation"))
    question = bool(a_text) and looks_like_question(a_text)

    db_working = (row.get("status") == "working")
    age = (now - last_event) / 1000
    # 助手在两次工具调用之间会先吐一句文字（例如“我先查一下…”），此刻 pending 为空、
    # 但最后一条是助手文字 → answered 为真。这种“工具间隙”不能算完成。
    # 判据：数据库 status=working 且最近 RUNNING_FRESH 秒内还有活动，说明 agent 还在连续干活。
    # 只有长期无活动（数据库 status 滞留 working）才以最后回复为准判 done。
    recent_activity = age < RUNNING_FRESH
    if pending_ask:
        kind = "waiting_choice"
    elif fresh_other:
        # 还在调工具，且这个调用刚发起
        kind = "running"
    elif db_working and (not answered or fresh_other or recent_activity):
        # 数据库说还在跑，或最近还有活动（工具间隙），都算运行中；
        # 只有 answered + 长期无活动 + 无 pending 时，才不认数据库里滞留的 working
        kind = "running" if age < 1800 else "stalled"
    elif answered:
        acknowledged = (sid in seen_map) and not unseen
        if flag == "action":
            kind = "action"
        elif question and not acknowledged:
            kind = "question"
        elif unseen:
            kind = "done"
        else:
            kind = "seen"
    else:
        age = (now - last_event) / 1000
        kind = "running" if age < RUNNING_FRESH else "idle"

    if flag == "ignore" and kind != "running":
        kind = "ignored"

    snippet_src = a_text if answered else tr.get("last_user_text", "")
    snippet = clean_text(snippet_src)[:220]

    return {
        "id": sid,
        "source": "workbuddy",
        "source_name": SOURCE_NAMES["workbuddy"],
        "title": row.get("custom_title") or tr.get("title") or row.get("title") or "（未命名对话）",
        "cwd": row.get("cwd") or "",
        "workspace": os.path.basename((row.get("cwd") or "").rstrip("/")) or "",
        "kind": kind,
        "question": question,
        "unseen": unseen and answered,
        "answered": answered,
        "is_auto": is_auto,
        "flag": flag or "",
        "pending": [p["name"] for p in pending],
        "last_event_ts": last_event,
        "last_assistant_ts": a_ts,
        "last_user_ts": u_ts,
        "last_user_text": clean_text(tr.get("last_user_text", ""))[:120],
        "snippet": snippet,
        "full_text": clean_full(a_text)[:4000] if answered else "",
        "db_status": row.get("status") or "",
        "started_ts": ts_ms(row.get("created_at")),
    }


def collect(include_auto: bool = False, days: int = WINDOW_DAYS) -> dict:
    state = load_state()
    cutoff = now_ms() - days * 24 * 3600 * 1000
    paths = session_paths()
    rows = []
    try:
        con = sqlite3.connect("file:" + DB + "?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        cur = con.execute(
            """select id, title, custom_title, status, cwd, created_at, updated_at,
                      last_activity_at, is_background_automation, is_playground,
                      deleted_at, session_settings
               from sessions
               where deleted_at is null
                 and coalesce(last_activity_at, updated_at) > ?
               order by coalesce(last_activity_at, updated_at) desc
               limit 300""",
            (cutoff,),
        )
        rows = [dict(r) for r in cur.fetchall()]
        con.close()
    except Exception as e:  # noqa
        return {"error": f"读取会话数据库失败：{e}", "items": [], "ts": now_ms()}

    items, skipped_auto = [], 0
    for r in rows:
        ss = r.get("session_settings") or ""
        if "wbHomeTaskPrewarm" in ss:
            continue
        if not (r.get("cwd") or ""):
            continue
        p = paths.get(r["id"])
        if not p:
            continue
        tr = parse_transcript(p)
        if not tr:
            continue
        if tr.get("last_event_ts", 0) < cutoff:
            continue
        if r.get("is_background_automation") and not include_auto:
            skipped_auto += 1
            continue
        items.append(classify(r, tr, state))

    # 其他 Agent 的对话：同一块看板上汇总
    ext_errors = []
    for key, fn in (
        ("antigravity", collect_antigravity),
        ("codex", collect_codex),
        ("claude", collect_claude),
        ("claude", collect_claudeapp),
        ("dsh", collect_dsh),
        ("muse", collect_muse),
        ("doubao", collect_doubao),
        ("dot", collect_dot),
        ("grok", collect_grok),
        ("grok", collect_grok_desktop),
        ("grokweb", collect_grokweb),
        ("grokbot", collect_grokbot),
    ):
        try:
            items.extend(fn(cutoff, state))
        except Exception as e:  # noqa
            ext_errors.append(f"{SOURCE_NAMES.get(key, key)}: {e}")

    # 去跟进里「有新回复」：标记去跟进之后，助手又回了新内容
    flag_ts = state.get("flag_ts", {})
    seen_ts_map = state.get("seen", {})
    for it in items:
        if it.get("kind") == "action":
            base_ts = flag_ts.get(it["id"]) or seen_ts_map.get(it["id"], 0) or 0
            it["new_reply"] = bool(base_ts and (it.get("last_assistant_ts") or 0) > base_ts)

    items.sort(key=lambda x: x["last_event_ts"], reverse=True)
    with LOCK:
        _a_ts_cache.clear()
        for it in items:
            _a_ts_cache[it["id"]] = it.get("last_assistant_ts", 0)

    # 给菜单栏图标用的汇总
    now = now_ms()
    fresh = 36 * 3600 * 1000

    def is_waiting(x):
        return (
            x["kind"] == "waiting_choice"
            or (x["kind"] == "question" and (x["unseen"] or now - x["last_event_ts"] < fresh))
        )

    waiting_n = sum(1 for x in items if is_waiting(x))
    done_n = sum(1 for x in items if x["kind"] == "done")
    action_n = sum(1 for x in items if x["kind"] == "action")
    running_n = sum(1 for x in items if x["kind"] in ("running", "stalled"))
    day0 = today_start_ms()
    cleared_today = sum(1 for t in state.get("cleared_at", {}).values() if t and t >= day0)
    pending_n = waiting_n + done_n
    denom = cleared_today + pending_n + action_n
    progress = 1.0 if denom == 0 else cleared_today / denom
    summary = {
        "pending": pending_n,
        "waiting": waiting_n,
        "done": done_n,
        "running": running_n,
        "action": action_n,
        "cleared_today": cleared_today,
        "progress": round(progress, 4),
        "updated": now,
    }
    src_counts = {}
    for it in items:
        src_counts[it.get("source", "workbuddy")] = src_counts.get(it.get("source", "workbuddy"), 0) + 1
    sources = [
        {"key": k, "name": SOURCE_NAMES.get(k, k), "count": src_counts.get(k, 0)}
        for k in ("workbuddy", "antigravity", "codex", "claude", "dsh", "muse", "doubao", "dot", "grok", "grokweb", "grokbot")
    ]
    return {
        "items": items,
        "summary": summary,
        "sources": sources,
        "ext_errors": ext_errors,
        "ts": now,
        "skipped_auto": skipped_auto,
        "window_days": days,
        "error": "",
    }


def build_brief(data: dict) -> str:
    items = data.get("items") or []
    now = now_ms()
    fresh = 36 * 3600 * 1000

    def is_waiting(x):
        return x["kind"] == "waiting_choice" or (
            x["kind"] == "question" and (x["unseen"] or now - x["last_event_ts"] < fresh)
        )

    def rel(ts):
        m = int(max(0, now - ts) / 60000)
        if m < 1:
            return "刚刚"
        if m < 60:
            return f"{m} 分钟前"
        if m < 1440:
            return f"{m // 60} 小时前"
        return f"{m // 1440} 天前"

    def line(x):
        tag = x.get("source_name") or x.get("source") or ""
        return f"- [{tag}] {x['title']} · {rel(x['last_event_ts'])} · id={x['id']}" + (
            f"\n  {x['snippet'][:120]}" if x.get("snippet") else ""
        )

    # 顺序与网页看板 / 状态栏一致：等你确认 → 去跟进 → 正在跑 → 刚完成 · 还没看
    groups = [
        ("等你确认", [x for x in items if is_waiting(x)]),
        ("去跟进", [x for x in items if x["kind"] == "action"]),
        ("正在跑", [x for x in items if x["kind"] in ("running", "stalled")]),
        ("刚完成 · 还没看", [x for x in items if x["kind"] == "done"]),
    ]
    tstr = time.strftime("%m-%d %H:%M")
    out = [f"任务看板 · {tstr} 更新 · 共 {len(items)} 条对话"]
    for name, xs in groups:
        if xs:
            out.append("")
            out.append(f"{name}（{len(xs)}）")
            out.extend(line(x) for x in xs[:12])
    if len(out) == 1:
        out.append("")
        out.append("现在没有要你处理的事。")
    out.append("")
    out.append("操作：点「看过了」等标记只在上面的本机页面上做；要让某个对话进某组，打开 http://127.0.0.1:8790/")
    return "\n".join(out)


# ---------- HTTP ----------
class Handler(BaseHTTPRequestHandler):
    server_version = "WBTaskBoard/1.0"

    def log_message(self, *a):  # 静音
        pass

    def _send(self, code: int, body: bytes, ctype: str, extra_headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        # 允许本地打开的文件页（file:// 或预览面板的静态地址）直接调本机 8790 的接口。
        # 服务只监听 127.0.0.1、不带 cookie/凭证，放开跨源没有安全问题。
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            try:
                with open(HTML_FILE, "rb") as f:
                    page = f.read()
                ver = str(int(os.stat(HTML_FILE).st_mtime * 1000)).encode()
                page = page.replace(b"__UI_VER__", ver)
                self._send(200, page, "text/html; charset=utf-8")
            except Exception as e:
                self._send(500, str(e).encode(), "text/plain; charset=utf-8")
            return
        if u.path == "/api/board":
            q = parse_qs(u.query)
            include_auto = q.get("auto", ["0"])[0] == "1"
            days = int(q.get("days", [str(WINDOW_DAYS)])[0])
            data = collect(include_auto=include_auto, days=days)
            try:
                data["ui_ver"] = str(int(os.stat(HTML_FILE).st_mtime * 1000))
            except OSError:
                pass
            self._send(200, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")
            return
        if u.path == "/api/brief":
            q = parse_qs(u.query)
            data = collect(include_auto=q.get("auto", ["0"])[0] == "1")
            txt = build_brief(data)
            self._send(200, txt.encode("utf-8"), "text/plain; charset=utf-8")
            return
        if u.path == "/api/ping":
            self._send(200, b"ok", "text/plain")
            return
        # ---- PWA：可安装到桌面（Edge「将此站点作为应用安装」） ----
        if u.path == "/manifest.webmanifest":
            try:
                with open(MANIFEST_FILE, "rb") as f:
                    self._send(200, f.read(), "application/manifest+json; charset=utf-8")
            except Exception as e:
                self._send(404, str(e).encode(), "text/plain; charset=utf-8")
            return
        if u.path == "/sw.js":
            try:
                with open(SW_FILE, "rb") as f:
                    self._send(200, f.read(), "text/javascript; charset=utf-8",
                               extra_headers=[("Service-Worker-Allowed", "/")])
            except Exception as e:
                self._send(404, str(e).encode(), "text/plain; charset=utf-8")
            return
        if u.path == "/favicon.ico":
            u = urlparse("/icons/icon-192.png")
        if u.path in ICON_FILES:
            try:
                with open(os.path.join(ICON_DIR, ICON_FILES[u.path]), "rb") as f:
                    self._send(200, f.read(), "image/png")
            except Exception as e:
                self._send(404, str(e).encode(), "text/plain; charset=utf-8")
            return
        self._send(404, b"not found", "text/plain")

    def do_POST(self):
        u = urlparse(self.path)
        if u.path != "/api/mark":
            self._send(404, b"not found", "text/plain")
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            self._send(400, b'{"ok":false}', "application/json")
            return
        sid, act = body.get("id"), body.get("act")
        if not sid or act not in ("seen", "action", "ignore", "clear", "unseen"):
            self._send(400, b'{"ok":false,"error":"bad params"}', "application/json")
            return
        with LOCK:
            state = load_state()
            # 找这条会话最新的助手回复时间（WB 直接查记录，其他 Agent 用最近一次汇总的缓存）
            a_ts = _a_ts_cache.get(sid, 0)
            if not a_ts and not (":" in sid and sid.split(":", 1)[0] in ("ag", "cx", "cl")):
                p = session_paths().get(sid)
                if p:
                    a_ts = parse_transcript(p).get("last_assistant_ts", 0)
            if act == "seen":
                state["seen"][sid] = a_ts or now_ms()
                state["flag"].pop(sid, None)
                state.setdefault("flag_ts", {}).pop(sid, None)
                state.setdefault("cleared_at", {})[sid] = now_ms()
            elif act == "action":
                state["seen"][sid] = a_ts or now_ms()
                state["flag"][sid] = "action"
                state.setdefault("flag_ts", {})[sid] = now_ms()
                state.setdefault("cleared_at", {}).pop(sid, None)
            elif act == "ignore":
                state["seen"][sid] = a_ts or now_ms()
                state["flag"][sid] = "ignore"
                state.setdefault("flag_ts", {}).pop(sid, None)
                state.setdefault("cleared_at", {})[sid] = now_ms()
            elif act == "clear":
                state["flag"].pop(sid, None)
                state.setdefault("flag_ts", {}).pop(sid, None)
            elif act == "unseen":
                state["seen"].pop(sid, None)
                state["flag"].pop(sid, None)
                state.setdefault("flag_ts", {}).pop(sid, None)
                state.setdefault("cleared_at", {}).pop(sid, None)
            save_state(state)
        self._send(200, b'{"ok":true}', "application/json")


# ---------- 云端同步器：把看板快照推到外网看板（可选，没装配置就跳过） ----------
SYNC_SCRIPT = os.path.join(HOME, "Documents", "wb-board-sync", "sync.js")
SYNC_LOG = "/tmp/wb-board-sync.log"


def _find_node() -> str:
    import shutil
    base = os.path.join(HOME, ".workbuddy", "binaries", "node", "platforms", "darwin-arm64", "versions")
    try:
        for d in sorted(os.listdir(base), reverse=True):
            cand = os.path.join(base, d, "bin", "node")
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return cand
    except OSError:
        pass
    return shutil.which("node") or ""


def sync_supervisor():
    """菜单栏 App 拉起本服务后，由本服务负责把同步脚本带起来并保活。"""
    if not os.path.isfile(SYNC_SCRIPT):
        return
    node = _find_node()
    if not node:
        return
    while True:
        try:
            log = open(SYNC_LOG, "a")
            p = subprocess.Popen(
                [node, SYNC_SCRIPT],
                cwd=os.path.dirname(SYNC_SCRIPT),
                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                env={**os.environ, "PATH": os.path.dirname(node) + ":" + os.environ.get("PATH", "")},
            )
            p.wait()
        except Exception:
            pass
        time.sleep(5)


def main():
    port = PORT
    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except ValueError:
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"任务看板: http://127.0.0.1:{port}")

    def warm():
        try:
            collect()
        except Exception:
            pass

    threading.Thread(target=warm, daemon=True).start()
    threading.Thread(target=sync_supervisor, daemon=True).start()
    srv.serve_forever()


if __name__ == "__main__":
    main()
