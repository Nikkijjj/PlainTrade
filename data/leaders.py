"""板块市值前 10 的快照。实时刷新写入，回答只读早于 as_of 的那一份。"""
from __future__ import annotations

import time

from data import db
from data.etl import DELAY
from data.sources.em_board import fetch_board_leaders

_SQL = """
CREATE TABLE IF NOT EXISTS board_leaders (
  board_code TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL,
  snapshot_date TEXT NOT NULL, close REAL, pct_chg REAL, market_cap REAL,
  PRIMARY KEY (board_code, code, snapshot_date));
"""


def ensure_table() -> None:
    with db.connect(readonly=False) as conn:
        conn.executescript(_SQL)
        conn.commit()


def latest_snapshot() -> str:
    ensure_table()
    with db.connect() as conn:
        row = conn.execute("SELECT max(snapshot_date) FROM board_leaders").fetchone()
    return (row[0] or "") if row else ""


def replace_snapshot(rows: list[dict], snapshot_date: str) -> None:
    """整表换成这一交易日的快照。不保留更早的名单。"""
    ensure_table()
    payload = [(row["board_code"], row["code"], row["name"], snapshot_date,
                row.get("close"), row.get("pct_chg"), row.get("market_cap"))
               for row in rows]
    with db.connect(readonly=False) as conn:
        conn.execute("DELETE FROM board_leaders")
        conn.executemany(
            "INSERT INTO board_leaders(board_code,code,name,snapshot_date,"
            "close,pct_chg,market_cap) VALUES (?,?,?,?,?,?,?)", payload)
        conn.commit()


def visible(as_of: str, board_names: list[str]) -> list[dict]:
    """这些板块里、决策日之前可见的快照行。回放当天不可见。"""
    ensure_table()
    if not board_names:
        return []
    op = "<=" if len(as_of.strip()) > 10 else "<"
    marks = ",".join("?" for _ in board_names)
    sql = ("SELECT l.board_code, l.code, l.name, l.snapshot_date, l.close,"
           " l.pct_chg, l.market_cap, b.board_name"
           " FROM board_leaders l JOIN boards b ON b.board_code = l.board_code"
           f" WHERE b.board_name IN ({marks}) AND l.snapshot_date {op} ?")
    with db.connect() as conn:
        rows = conn.execute(sql, [*board_names, as_of[:10]]).fetchall()
    return [dict(row) for row in rows]


def refresh_if_stale(sess) -> int:
    """快照不旧于最近交易日则不请求。抓不到任何股票时保留旧快照。"""
    day = (db.latest_data_date() or "")[:10]
    if not day or latest_snapshot() >= day:
        return 0
    with db.connect() as conn:
        codes = [row["board_code"] for row in conn.execute("SELECT board_code FROM boards")]
    rows: list[dict] = []
    for i, code in enumerate(codes):
        if i:
            time.sleep(DELAY)
        try:
            rows.extend(fetch_board_leaders(sess, code))
        except Exception:                           # noqa: BLE001  单板失败不影响其他板
            continue
    if not rows:
        return 0
    replace_snapshot(rows, day)
    return len(rows)
