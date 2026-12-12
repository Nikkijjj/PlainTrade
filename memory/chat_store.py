"""对话历史：会话表 + 轮次表，存在**独立的** data_files/chat.db。

为什么不写进 plantrade.db
------------------------
`plantrade.db` 是只读的事实快照（还进了 git、52MB）。往里写会话会：
① 每次对话都弄脏仓库里的二进制；② 破坏「replay 只读快照」的假设；
③ 让评估复现性依赖"有没有人聊过天"。所以事实库归 data/，会话库归本模块。

合规红线：只存 提问 / 回答摘要 / 时间戳 / 完整 PlainBrief（用于回放），
**绝不存资产、收入、持仓等真实财务信息**。

接口（memory/README.md 同步维护）
--------------------------------
new_session(title="") -> dict     新建会话
ensure_session(sid) -> dict|None  存在就取，不存在就建
add_turn(sid, role, text, payload="") -> dict|None
list_sessions(limit=30) -> list[dict]
get_session(sid) -> dict|None     含 turns[{role,text,brief,created_at}]
delete_session(sid) -> bool
"""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

from config.settings import settings

CST = timezone(timedelta(hours=8))
DB_NAME = "chat.db"
TITLE_CHARS = 20

# 合规红线：用户问题里的金额/持仓**先脱敏再落盘**。
# 只匹配「数字/中文数词 + 单位」，所以股票代码（600519）、日期（2026年）不会误伤。
_MONEY = re.compile(
    r"(?:\d+(?:\.\d+)?|[零一二三四五六七八九十百千万亿两几]+)\s*"
    r"(?:万元|万|亿元|亿|千元|千|元|块钱|块|w|W|股|手)"
)
REDACTED = "【金额已隐去】"


def redact(text: str) -> str:
    """把金额/持仓数字替换成占位符，返回可落盘的文本。"""
    return _MONEY.sub(REDACTED, text or "")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS turns(
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role       TEXT NOT NULL,
    text       TEXT NOT NULL,
    payload    TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_turns_session ON turns(session_id, id);
"""

_READY: set[str] = set()


def db_path() -> Path:
    """与事实库同目录，但不同文件 —— 测试里 monkeypatch settings.db_path 即可改道。"""
    return Path(settings.db_path).parent / DB_NAME


def now() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if str(path) not in _READY:
        conn.executescript(_SCHEMA)
        conn.commit()
        _READY.add(str(path))
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _title(text: str) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= TITLE_CHARS else flat[:TITLE_CHARS] + "…"


def _session_row(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "title": row["title"],
            "created_at": row["created_at"], "updated_at": row["updated_at"]}


def new_session(title: str = "") -> dict:
    sid = "s_" + uuid.uuid4().hex[:12]
    ts = now()
    with _conn() as c:
        c.execute("INSERT INTO sessions(id,title,created_at,updated_at) VALUES(?,?,?,?)",
                  (sid, (title or "").strip(), ts, ts))
    return {"id": sid, "title": title or "", "created_at": ts, "updated_at": ts, "turns": 0}


def ensure_session(sid: str) -> dict | None:
    """前端可能带着上次的 session_id 来（localStorage），服务端没有就补建。"""
    if not sid:
        return None
    with _conn() as c:
        row = c.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        if row is None:
            ts = now()
            c.execute("INSERT INTO sessions(id,title,created_at,updated_at) VALUES(?,?,?,?)",
                      (sid, "", ts, ts))
            return {"id": sid, "title": "", "created_at": ts, "updated_at": ts, "turns": 0}
        return _session_row(row)


def add_turn(session_id: str, role: str, text: str, payload: object = "") -> dict | None:
    """追加一轮。`payload` 可以是 dict（会转 JSON）——存完整 PlainBrief 用于回放。"""
    if not session_id:
        return None
    body = payload if isinstance(payload, str) else (
        json.dumps(payload, ensure_ascii=False) if payload else "")
    # 用户原话先脱敏：金额/持仓不进库（assistant 的文案是我们自己生成的，不动）
    safe = redact(text) if role == "user" else (text or "")
    ts = now()
    with _conn() as c:
        row = c.execute("SELECT title FROM sessions WHERE id=?", (session_id,)).fetchone()
        if row is None:
            return None
        c.execute("INSERT INTO turns(session_id,role,text,payload,created_at)"
                  " VALUES(?,?,?,?,?)", (session_id, role, safe, body, ts))
        # 标题取第一句用户提问，之后不再改（同样用脱敏后的文本）
        if role == "user" and not row["title"]:
            c.execute("UPDATE sessions SET title=?, updated_at=? WHERE id=?",
                      (_title(safe), ts, session_id))
        else:
            c.execute("UPDATE sessions SET updated_at=? WHERE id=?", (ts, session_id))
    return {"role": role, "text": safe, "created_at": ts}


def list_sessions(limit: int = 30) -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            "SELECT s.*, COUNT(t.id) AS turns FROM sessions s"
            " LEFT JOIN turns t ON t.session_id = s.id"
            " GROUP BY s.id ORDER BY s.updated_at DESC, s.id DESC LIMIT ?",
            (max(1, int(limit)),)).fetchall()
    return [{**_session_row(r), "turns": r["turns"]} for r in rows]


def get_session(sid: str) -> dict | None:
    with _conn() as c:
        row = c.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        if row is None:
            return None
        turns = c.execute("SELECT role,text,payload,created_at FROM turns"
                          " WHERE session_id=? ORDER BY id", (sid,)).fetchall()
    out = _session_row(row)
    out["turns"] = [{"role": t["role"], "text": t["text"], "created_at": t["created_at"],
                     "brief": json.loads(t["payload"]) if t["payload"] else None}
                    for t in turns]
    return out


def delete_session(sid: str) -> bool:
    with _conn() as c:
        cur = c.execute("DELETE FROM sessions WHERE id=?", (sid,))
    return cur.rowcount > 0


def clear_all() -> None:
    """清空全部会话（只给测试/调试用，前端没有入口）。"""
    with _conn() as c:
        c.execute("DELETE FROM turns")
        c.execute("DELETE FROM sessions")
