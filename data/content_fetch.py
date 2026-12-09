"""公告正文按需拉取：找到相关公告但无正文时，现场拉取并记录触发原因。

设计
----
* 只拉 content_len = 0 的公告（幂等，已有正文就不重复拉）。
* 拉到后写入 announcements.content + docs_fts，并记一条 content_fetch_log（含 triggered_by）。
* 拉不到也记 failed，不阻塞主流程。
"""
from __future__ import annotations

from data import db
from data.sources import em_notice
from data.sources.base import session
from data.text import tokenize
from observability.logger import now_iso

# 每次请求最多现场拉几篇，避免请求太慢（东财正文接口有 IP 限流）
_MAX_PER_REQUEST = 3


def _ensure_log_table() -> None:
    with db.connect(readonly=False) as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS content_fetch_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                art_code TEXT,
                triggered_by TEXT,
                fetched_at TEXT,
                status TEXT
            )""")
        c.commit()


def has_content(art_code: str) -> bool:
    with db.connect() as c:
        row = c.execute("SELECT content_len FROM announcements WHERE art_code=?",
                        (art_code,)).fetchone()
    return bool(row and row["content_len"])


def fetch_on_demand(art_code: str, triggered_by: str) -> bool:
    """现场拉取一篇公告正文；已有正文则跳过。返回是否成功。"""
    if has_content(art_code):
        return True
    _ensure_log_table()
    sess = session()
    try:
        body = em_notice.fetch_content(sess, art_code)
        if not body:
            raise ValueError("空正文")
        with db.connect(readonly=False) as c:
            c.execute("UPDATE announcements SET content=?, content_len=? WHERE art_code=?",
                      (body, len(body), art_code))
            c.execute("INSERT INTO content_fetch_log(art_code, triggered_by, fetched_at, status)"
                      " VALUES (?,?,?,?)", (art_code, triggered_by, now_iso(), "ok"))
            row = c.execute("SELECT code, title FROM announcements WHERE art_code=?",
                            (art_code,)).fetchone()
            if row:
                c.execute("INSERT OR REPLACE INTO docs_fts(doc_id, source, code, title, body)"
                          " VALUES (?,?,?,?,?)",
                          (art_code, "announcement", row["code"], row["title"], tokenize(body)))
            c.commit()
        return True
    except Exception as e:                              # noqa: BLE001
        _ensure_log_table()
        with db.connect(readonly=False) as c:
            c.execute("INSERT INTO content_fetch_log(art_code, triggered_by, fetched_at, status)"
                      " VALUES (?,?,?,?)",
                      (art_code, triggered_by, now_iso(), f"failed:{type(e).__name__}"))
            c.commit()
        return False


def fetch_cited(evidence: list, triggered_by: str, limit: int = _MAX_PER_REQUEST) -> int:
    """给被引用的公告证据按需补正文，返回成功篇数。"""
    n = 0
    for e in evidence:
        if n >= limit:
            break
        if e.doc_type == "announcement" and not has_content(e.id):
            if fetch_on_demand(e.id, triggered_by):
                n += 1
    return n
