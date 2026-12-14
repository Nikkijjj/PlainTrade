"""★ agent 的唯一数据入口。

铁律
----
* as-of 一律用 publish_time / announce_date，**绝不用 ingested_at**。
* 回放模式 as_of 是「决策日」（当天不可见）；实时模式 as_of 是「当前时刻」。
* 业务代码不许写裸 SQL，只调本文件的函数。
* 重依赖（pandas）惰性导入。
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import TYPE_CHECKING, Iterator

from config.settings import settings

if TYPE_CHECKING:
    import pandas as pd


def _bound(as_of: str) -> str:
    """统一 as-of 上界。

    '2025-01-04'            -> '2025-01-04 00:00:00'（回放：当天公告不可见）
    '2026-11-20 15:30:00'   -> 原样（实时：此刻之前都可见）
    """
    as_of = as_of.strip()
    return as_of if len(as_of) > 10 else as_of[:10] + " 00:00:00"


def _date_bound(as_of: str) -> str:
    """日线查询的比较符：live（as_of 是时刻）同日可见（<=），replay 同日不可见（<）。"""
    return "<=" if len(as_of.strip()) > 10 else "<"


@contextmanager
def connect(readonly: bool = True) -> Iterator[sqlite3.Connection]:
    """默认只读打开，防止 agent 误写。"""
    if readonly:
        conn = sqlite3.connect(f"file:{settings.db_path}?mode=ro", uri=True)
    else:
        conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def last_ingest(dataset: str) -> str | None:
    """该数据集最后一次成功抓取的时间（用于 TTL 判断）。"""
    sql = ("SELECT run_at FROM ingest_log WHERE dataset=? AND status='ok'"
           " ORDER BY id DESC LIMIT 1")
    with connect() as c:
        row = c.execute(sql, (dataset,)).fetchone()
    return row["run_at"] if row else None


def asof_docs(code: str, as_of: str, k: int = 10) -> list[dict]:
    """只返回 publish_time < as_of 的公告，按时间倒序。"""
    sql = ("SELECT art_code, code, title, notice_date, publish_time, doc_type,"
           " url, content, content_len FROM announcements"
           " WHERE code = ? AND publish_time < ? ORDER BY publish_time DESC LIMIT ?")
    with connect() as c:
        rows = c.execute(sql, (code, _bound(as_of), k)).fetchall()
    return [dict(r) for r in rows]


def asof_financials(code: str, as_of: str) -> dict[str, float]:
    """只返回 announce_date < as_of 的最近一期财务指标。"""
    sql = ("SELECT report_period, item, value FROM financials"
           " WHERE code = ? AND announce_date IS NOT NULL AND announce_date < ?"
           " ORDER BY announce_date DESC, report_period DESC")
    with connect() as c:
        rows = c.execute(sql, (code, _bound(as_of))).fetchall()
    if not rows:
        return {}
    latest = rows[0]["report_period"]
    return {r["item"]: r["value"] for r in rows if r["report_period"] == latest}


def asof_valuation(code: str, as_of: str) -> dict:
    """贵不贵：as_of 当天收盘价 + 已披露的最后一份财报，自己算 PE / PB。

    口径：PE = 总市值 / 年化净利润（年化 = 累计净利润 x 12/累计月数）；PB = 总市值 / 净资产。
    """
    from data.sources.em_finance import quarter_months
    with connect() as c:
        px = c.execute(
            "SELECT date, close FROM prices_daily WHERE code=? AND adj='qfq'"
            " AND date < ? ORDER BY date DESC LIMIT 1", (code, as_of[:10])).fetchone()
        ins = c.execute("SELECT total_shares FROM instruments WHERE code=?",
                        (code,)).fetchone()
        fin = c.execute(
            "SELECT report_period, item, value FROM financials"
            " WHERE code=? AND announce_date < ? ORDER BY announce_date DESC",
            (code, _bound(as_of))).fetchall()
    if not px or not ins or not ins["total_shares"] or not fin:
        return {}
    latest = fin[0]["report_period"]
    items = {r["item"]: r["value"] for r in fin if r["report_period"] == latest}
    mkt = float(px["close"]) * float(ins["total_shares"])
    months = quarter_months(latest) or 12
    net_profit, equity = items.get("net_profit"), items.get("total_equity")
    pe = round(mkt / (net_profit * 12 / months), 1) if net_profit and net_profit > 0 else None
    pb = round(mkt / equity, 2) if equity and equity > 0 else None
    return {"date": px["date"], "close": px["close"], "total_mv": mkt, "pe": pe,
            "pb": pb, "report_period": latest, "debt_ratio": items.get("debt_ratio")}


def series(code: str, start: str, end: str, adj: str = "hfq") -> "pd.DataFrame":
    """日线序列。adj 必须显式传（展示用 qfq，算收益用 hfq/qfq 等价）。"""
    import pandas as pd
    sql = ("SELECT date, open, high, low, close, volume, amount FROM prices_daily"
           " WHERE code = ? AND adj = ? AND date BETWEEN ? AND ? ORDER BY date")
    with connect() as c:
        rows = c.execute(sql, (code, adj, start, end)).fetchall()
    return pd.DataFrame([dict(r) for r in rows])


def index_series(secid: str, start: str, end: str) -> "pd.DataFrame":
    """指数日线序列（含 date/close/pct_chg），用于画指数走势线。"""
    import pandas as pd
    sql = ("SELECT date, close, pct_chg FROM index_daily"
           " WHERE secid = ? AND date BETWEEN ? AND ? ORDER BY date")
    with connect() as c:
        rows = c.execute(sql, (secid, start, end)).fetchall()
    return pd.DataFrame([dict(r) for r in rows])


def trade_dates(start: str, end: str) -> list[str]:
    """交易日历 = 指数日线的日期集合，不单独维护。"""
    sql = "SELECT DISTINCT date FROM index_daily WHERE date BETWEEN ? AND ? ORDER BY date"
    with connect() as c:
        rows = c.execute(sql, (start, end)).fetchall()
    return [r["date"] for r in rows]


def is_trading_day(day: str) -> bool:
    """判断某天是否交易日（index_daily 当天有没有行情数据）。"""
    with connect() as c:
        row = c.execute("SELECT 1 FROM index_daily WHERE date = ? LIMIT 1",
                        (day[:10],)).fetchone()
    return bool(row)


def search_docs(query: str, as_of: str, k: int = 10, since: str | None = None) -> list[dict]:
    """FTS5 检索（必须带 as_of 约束）。返回 doc_id/title/publish_time/url/snippet/score。

    since：可选时间下界（如 as_of 前 60 天），避免搜出与当下无关的旧公告。
    url 用于「依据可跳转」：市场分析师的公告证据直接取这一列。
    """
    if not (query or "").strip():
        return []
    from data.text import fts_expr
    sql = ("SELECT d.doc_id, d.title, a.publish_time, a.url,"
           " snippet(docs_fts, 4, '[', ']', '...', 12) AS snippet,"
           " bm25(docs_fts) AS score"
           " FROM docs_fts d JOIN announcements a ON a.art_code = d.doc_id"
           " WHERE docs_fts MATCH ? AND a.publish_time < ?")
    args: list = [fts_expr(query), _bound(as_of)]
    if since:
        sql += " AND a.publish_time >= ?"
        args.append(since[:10] + " 00:00:00")
    sql += " ORDER BY score LIMIT ?"
    args.append(k)
    with connect() as c:
        rows = c.execute(sql, args).fetchall()
    return [dict(r) for r in rows]


def news_since(since: str, keyword: str | None = None, k: int = 20,
               until: str | None = None) -> list[dict]:
    """近端新闻。警告：历史决策点禁止调用（新闻只有最近 40 天）。

    until：可选上界（as_of），防止历史决策点读到未来新闻（前视偏差）。
    """
    sql = "SELECT time, title, summary, media, url FROM news WHERE time >= ?"
    args: list = [since[:10] + " 00:00:00"]
    if until:
        sql += " AND time < ?"
        args.append(_bound(until))
    if keyword:
        sql += " AND (title LIKE ? OR summary LIKE ?)"
        args += [f"%{keyword}%", f"%{keyword}%"]
    sql += " ORDER BY time DESC LIMIT ?"
    args.append(k)
    with connect() as c:
        rows = c.execute(sql, args).fetchall()
    return [dict(r) for r in rows]

def board_pct_changes(as_of: str, k: int = 8, order: str = "abs") -> list[dict]:
    """事件场景：as_of 当天各板块涨跌幅。

    order="abs" 按绝对值倒序，用来看波动最大的板块。
    order="gainers" 按涨幅从高到低，用来回答「谁涨得最好」。
    取「<= as_of 的最近一个交易日」，避免周末/节假日取不到数据。
    返回含 date（用于 evidence.publish_time，保证早于 as_of）。
    """
    sort = "d.pct_chg DESC" if order == "gainers" else "abs(d.pct_chg) DESC"
    with connect() as c:
        day = c.execute(f"SELECT max(date) FROM board_daily WHERE date {_date_bound(as_of)} ?",
                        (as_of[:10],)).fetchone()[0]
        if not day:
            return []
        rows = c.execute(
            "SELECT d.date, d.board_code,"
            " COALESCE(b.board_name, d.board_code) AS board_name, d.pct_chg"
            " FROM board_daily d LEFT JOIN boards b USING(board_code)"
            " WHERE d.date = ? AND d.pct_chg IS NOT NULL"
            f" ORDER BY {sort} LIMIT ?", (day, k)).fetchall()
    return [dict(r) for r in rows]


def board_series(board_code: str, start: str, end: str) -> list[dict]:
    """板块近一段时间的每日涨跌幅（用于解释"为什么涨跌"的近期走势）。"""
    with connect() as c:
        rows = c.execute(
            "SELECT d.date, d.board_code,"
            " COALESCE(b.board_name, d.board_code) AS board_name, d.pct_chg"
            " FROM board_daily d LEFT JOIN boards b USING(board_code)"
            " WHERE d.board_code = ? AND d.date BETWEEN ? AND ?"
            " AND d.pct_chg IS NOT NULL ORDER BY d.date",
            (board_code, start[:10], end[:10])).fetchall()
    return [dict(r) for r in rows]


def board_series(board_code: str, start: str, end: str) -> list[dict]:
    """板块近一段时间的每日涨跌幅（用于解释"为什么涨跌"的近期走势）。"""
    with connect() as c:
        rows = c.execute(
            "SELECT d.date, d.board_code,"
            " COALESCE(b.board_name, d.board_code) AS board_name, d.pct_chg"
            " FROM board_daily d LEFT JOIN boards b USING(board_code)"
            " WHERE d.board_code = ? AND d.date BETWEEN ? AND ?"
            " AND d.pct_chg IS NOT NULL ORDER BY d.date",
            (board_code, start[:10], end[:10])).fetchall()
    return [dict(r) for r in rows]


def asof_index(as_of: str, k: int | None = None) -> list[dict]:
    """指数行情：as_of 最近交易日各指数涨跌（含 date）。k=None 返回全部指数。"""
    with connect() as c:
        day = c.execute(f"SELECT max(date) FROM index_daily WHERE date {_date_bound(as_of)} ?",
                        (as_of[:10],)).fetchone()[0]
        if not day:
            return []
        sql = ("SELECT secid, name, date, close, pct_chg FROM index_daily"
               " WHERE date = ? ORDER BY secid")
        args: list = [day]
        if k is not None:
            sql += " LIMIT ?"
            args.append(k)
        rows = c.execute(sql, args).fetchall()
    return [dict(r) for r in rows]


def asof_industry(code: str) -> str | None:
    """标的所属行业（用于判断"是行业性的还是它自己的问题"）。"""
    with connect() as c:
        row = c.execute("SELECT industry FROM instruments WHERE code=?",
                        (code,)).fetchone()
    return row["industry"] if row else None


def board_stocks(board_name: str) -> list[str]:
    """板块内**已收录**的股票代码（用于搜板块相关公告，解释板块涨跌）。"""
    with connect() as c:
        rows = c.execute(
            "SELECT DISTINCT bm.code FROM board_members bm"
            " JOIN boards b ON bm.board_code = b.board_code"
            " JOIN instruments i ON bm.code = i.code"
            " WHERE b.board_name = ?", (board_name,)).fetchall()
    return [r["code"] for r in rows]


def board_announcements(board_name: str, as_of: str, k_per_stock: int = 2) -> list[dict]:
    """板块内已收录股票的近期公告，用于解释"为什么板块涨跌"。

    返回 dict 与 search_docs 对齐（doc_id/title/publish_time/snippet）。
    """
    from data.text import announcement_snippet
    codes = board_stocks(board_name)
    out: list[dict] = []
    for code in codes:
        for d in asof_docs(code, as_of, k=k_per_stock):
            out.append({"doc_id": d["art_code"], "title": d["title"],
                        "publish_time": d["publish_time"],
                        "snippet": announcement_snippet(d.get("content"), d["title"]),
                        "url": d.get("url", "") or ""})
    return out


def latest_data_date() -> str:
    """库里最新交易日（跨行情/指数/板块），前端显示"数据截至 XX"用。"""
    sql = ("SELECT max(d) FROM ("
           "SELECT max(date) AS d FROM prices_daily UNION ALL "
           "SELECT max(date) FROM index_daily UNION ALL "
           "SELECT max(date) FROM board_daily)")
    with connect() as c:
        return c.execute(sql).fetchone()[0] or ""
