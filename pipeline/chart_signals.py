"""图表决策用的上下文与取数。adapt 不读库，信号写进 argdoc.audit。"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from adapt import chart, render
from contracts.brief import ChartBlock
from data import db
from observability.trace import span

# 快照里有完整日线的基准：上证指数。
_BENCHMARK = "1.000001"
_BENCH_NAME = "上证指数"
_EXAMPLE = {"names": ["活钱", "稳一点", "求增长"], "values": [30, 40, 30], "example": True}


def enrich(argdoc, *, question: str, code: str | None, as_of: str, boards: list | None):
    """把问题和数据是否够用写进 audit，供 chart.plan 纯函数读取。"""
    argdoc.audit["question"] = question or ""
    if boards is not None:
        argdoc.audit["board_count"] = len(boards)
    if code:
        argdoc.audit["series_len"] = _series_len(code, as_of)
    return argdoc


def _series_len(code: str, as_of: str) -> int:
    df = db.series(code, "2023-01-01", as_of[:10], adj="qfq")
    if df is None or getattr(df, "empty", True):
        return 0
    return int(len(df))


def chart_data(spec, code: str | None, as_of: str) -> dict:
    """按 data_ref 取数。相对收益附上证基准；配置示意不查库。"""
    ref = spec.data_ref or ""
    as_of_day = date.fromisoformat(as_of[:10])
    if ref == "allocation_example":
        return dict(_EXAMPLE)
    if ref.startswith("relative:"):
        return _relative(code or ref.split(":", 1)[1], as_of_day, as_of)
    if ref.startswith("series:") and code:
        return _closes(db.series(code, _start(as_of_day, 365), as_of[:10], adj="qfq"))
    if ref.startswith("index_series:"):
        secid = ref.split(":", 1)[1]
        return _closes(db.index_series(secid, _start(as_of_day, 180), as_of[:10]))
    if ref == "board_pct_changes":
        rows = db.board_pct_changes(as_of, k=8)
        return {"names": [x["board_name"] for x in rows],
                "values": [x["pct_chg"] for x in rows]}
    return {}


def render_blocks(argdoc, *, question: str, code: str | None, as_of: str,
                  boards: list | None, enabled: bool) -> list[ChartBlock]:
    """enrich → plan → 取数 → confirm → 渲染。skip 或失败都不塞空图。"""
    with span("chart"):
        enrich(argdoc, question=question, code=code, as_of=as_of, boards=boards)
        spec = chart.plan(argdoc) if enabled else None
    if spec is None or spec.decision.value != "emit":
        return []
    with span("render"):
        data = chart_data(spec, code, as_of)
        spec = chart.confirm(spec, data)
        if spec.decision.value != "emit":
            return []
        try:
            png = render.render(spec, data, Path("data_files/charts"))
        except Exception:                           # noqa: BLE001 出图失败=无图，不崩
            return []
    return [ChartBlock(spec=spec, image_path=str(png))]


def _start(as_of_day: date, days: int) -> str:
    return (as_of_day - timedelta(days=days)).isoformat()


def _closes(df) -> dict:
    if df is None or getattr(df, "empty", True):
        return {"dates": [], "close": []}
    return {"dates": df["date"].tolist(), "close": df["close"].tolist()}


def _rebase(closes: list) -> list[float]:
    base = next((c for c in closes if c), None)
    if not base:
        return []
    return [float(c) / float(base) * 100 for c in closes]


def _relative(code: str, as_of_day: date, as_of: str) -> dict:
    start, end = _start(as_of_day, 365), as_of[:10]
    stock, bench = db.series(code, start, end, adj="qfq"), db.index_series(_BENCHMARK, start, end)
    empty = {"dates": [], "close": [], "benchmark": [], "benchmark_name": _BENCH_NAME}
    if getattr(stock, "empty", True) or getattr(bench, "empty", True):
        return empty
    s_map = dict(zip(stock["date"].tolist(), stock["close"].tolist()))
    b_map = dict(zip(bench["date"].tolist(), bench["close"].tolist()))
    dates = [d for d in stock["date"].tolist() if d in b_map]
    return {"dates": dates, "close": _rebase([s_map[d] for d in dates]),
            "benchmark": _rebase([b_map[d] for d in dates]), "benchmark_name": _BENCH_NAME}
