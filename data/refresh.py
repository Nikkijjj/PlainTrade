"""增量更新器：让 live 模式能看到最新数据，同时不破坏历史（append-only）。

设计
----
* **as_of 驱动按需拉取**：解析出用户问的日期后，只补「DB 最新 → 目标日期」之间的缺口；
  目标日期已在库里的历史问题直接查库、不联网，避免数据库无谓膨胀。
* TTL 驱动（兜底）：没有 as_of 时（如命令行）仍按 TTL 拉最近窗口。
* 幂等：所有写入都是 INSERT OR REPLACE / IGNORE，重复跑不产生脏数据。
* 水印：从 ingest_log 读最后成功时间；行情从 prices_daily 的最后日期续拉。
* 单步失败不阻断：返回 dict[dataset] -> "updated" / "fresh" / "failed:xxx"。

用法
----
python -m data.refresh                       # 按 TTL 检查全部
python -m data.refresh --datasets news        # 只更新新闻
python -m data.refresh --force                # 忽略 TTL
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from config.settings import settings
from data import boards, db, etl
from data.sources.base import session
from observability.logger import now_iso

CST = timezone(timedelta(hours=8))

_INDEX_SECIDS = {
    "1.000001": "上证指数",
    "0.399001": "深证成指",
    "0.399006": "创业板指",
    "1.000300": "沪深300",
    "1.000905": "中证500",
    "1.000688": "科创50",
    "100.HSI": "恒生指数",
}
_DAILY_TABLES = {"prices": "prices_daily", "index": "index_daily",
                 "board": "board_daily"}


def _ttl(dataset: str) -> int:
    return {"news": settings.ttl_news_s,
            "announcements": settings.ttl_announcement_s,
            "prices": settings.ttl_price_s,
            "index": settings.ttl_price_s,
            "board": settings.ttl_price_s,
            "financials": settings.ttl_financial_s}.get(dataset, 86400)


def _stale(dataset: str) -> bool:
    last = db.last_ingest(dataset)
    if not last:
        return True
    try:
        dt = datetime.fromisoformat(last)
    except ValueError:
        return True
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CST)
    return (datetime.now(CST) - dt).total_seconds() > _ttl(dataset)


def _codes() -> list[str]:
    with db.connect() as c:
        return [r["code"] for r in c.execute("SELECT code FROM instruments").fetchall()]


def _compact(dt: datetime) -> str:
    """东财 kline 要 'YYYYMMDD'（无横线）。"""
    return dt.strftime("%Y%m%d")


def _recent_start(days: int) -> str:
    return _compact(datetime.now(CST) - timedelta(days=days))


def _daily_latest(dataset: str) -> str:
    """DB 里日线数据集的最新日期（'YYYY-MM-DD' 或 ''）。"""
    tbl = _DAILY_TABLES.get(dataset)
    if not tbl:
        return ""
    with db.connect() as c:
        row = c.execute(f"SELECT max(date) FROM {tbl}").fetchone()
    return (row[0] if row and row[0] else "")[:10]


def _run_one(dataset: str, sess, codes: list[str], start: str | None = None,
             end: str | None = None) -> tuple[list, str, str]:
    """按给定日期范围拉取；start/end 不给就按最近窗口兜底。"""
    end = end or _compact(datetime.now(CST))
    if dataset == "news":
        return etl.load_news(sess, pages=3)   # 3 页 ≈ 60 条，覆盖近 2-3 天
    if dataset == "financials":
        return etl.load_financials(sess, codes or [], 20)
    if dataset == "announcements":
        if not codes:
            return [], "", ""
        return etl.load_announcements(sess, codes, start or _recent_start(30), end, 0, True)
    if dataset == "prices":
        if not codes:
            return [], "", ""
        return etl.load_prices(sess, codes, start or _recent_start(20), end)
    if dataset == "index":
        return etl.load_index(sess, _INDEX_SECIDS, start or _recent_start(20), end)
    if dataset == "board":
        return boards.load_board_daily(sess, start or _recent_start(20), end)
    raise ValueError(f"未知数据集：{dataset}")


def _log(dataset: str, rows: list, lo: str, hi: str) -> None:
    with db.connect(readonly=False) as c:
        c.execute("INSERT INTO ingest_log(dataset,run_at,rows,min_date,"
                  "max_date,status,meta_json) VALUES (?,?,?,?,?,?,?)",
                  (dataset, now_iso(), len(rows), lo, hi, "ok", '{"via":"refresh"}'))
        c.commit()


def _fill_daily_gap(dataset: str, sess, codes: list[str], as_of: str,
                    verbose: bool) -> str:
    """只补「DB 最新 → as_of 当天」之间缺失的日线；目标已在库里则 fresh。"""
    target_day = as_of[:10]
    last = _daily_latest(dataset)
    if last and last >= target_day:
        return "fresh"
    try:
        if last:
            start = _compact(datetime.strptime(last, "%Y-%m-%d") + timedelta(days=1))
        else:
            start = _recent_start(30)          # 空表兜底：先补最近 30 天
        target = _compact(datetime.strptime(target_day, "%Y-%m-%d"))
        if start > target:
            return "fresh"                     # 问的历史日期比库里还早，无需拉
        rows, lo, hi = _run_one(dataset, sess, codes, start=start, end=target)
        _log(dataset, rows, lo, hi)
        return "updated"
    except Exception as e:                      # noqa: BLE001
        return f"failed:{type(e).__name__}"


def _leaders(sess) -> None:
    """板块行情就绪后补市值前 10。快照不旧于最近交易日则不请求。"""
    try:
        from data import leaders
        leaders.refresh_if_stale(sess)
    except Exception:                           # noqa: BLE001  名单失败不挡行情刷新
        pass


def ensure_fresh(datasets: list[str] | None = None, force: bool = False,
                 verbose: bool = True, as_of: str | None = None) -> dict[str, str]:
    """按需增量更新，返回各数据集状态。live 模式在请求前调用。

    as_of 给定时（live）：日线类数据集只补缺口；新闻/公告/财务仍按 TTL。
    """
    targets = datasets or ["news", "index", "prices", "announcements", "financials"]
    status: dict[str, str] = {}
    codes = _codes()
    sess = session()
    for ds in targets:
        # as_of 驱动：日线只拉缺口（历史日期直接 fresh，不联网）
        if as_of and ds in _DAILY_TABLES:
            status[ds] = _fill_daily_gap(ds, sess, codes, as_of, verbose)
        elif not force and not _stale(ds):
            status[ds] = "fresh"
        else:
            try:
                rows, lo, hi = _run_one(ds, sess, codes)
                _log(ds, rows, lo, hi)
                status[ds] = "updated"
            except Exception as e:                  # noqa: BLE001
                status[ds] = f"failed:{type(e).__name__}"
        if ds == "board" and not str(status[ds]).startswith("failed"):
            _leaders(sess)
        if verbose:
            print(f"  [refresh] {ds:<14} {status[ds]}", file=sys.stderr)
    return status


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--datasets", nargs="*", default=None)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    res = ensure_fresh(args.datasets, args.force)
    print("刷新结果：", res)


if __name__ == "__main__":
    main()
