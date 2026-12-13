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
_SECID_BY_NAME = {
    "上证指数": "1.000001", "深证成指": "0.399001", "创业板指": "0.399006",
    "沪深300": "1.000300", "中证500": "1.000905", "科创50": "1.000688",
    "恒生指数": "100.HSI",
}


def focus_from_question(question: str) -> dict | None:
    """从问句认出指数。不依赖预先塞进上下文的行情列表。"""
    from pipeline.research import _index_name
    name = _index_name(question or "")
    secid = _SECID_BY_NAME.get(name or "")
    if not secid:
        return None
    return {"type": "index", "secid": secid, "name": name}


def enrich(argdoc, *, question: str, code: str | None, as_of: str, boards: list | None):
    """把问题和数据是否够用写进 audit，供 chart.plan 纯函数读取。"""
    argdoc.audit["question"] = question or ""
    if argdoc.task == "market_event":
        focus = focus_from_question(question)
        if focus:
            argdoc.audit["market_focus"] = focus
        elif boards:
            argdoc.audit["board_count"] = len(boards)
        else:
            argdoc.audit["board_count"] = len(db.board_pct_changes(as_of, k=8))
    elif boards is not None:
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
        return _tag(dict(_EXAMPLE), as_of, "示例，非行情", "示意比例")
    if ref.startswith("relative:"):
        data = _relative(code or ref.split(":", 1)[1], as_of_day, as_of)
        return _tag(data, as_of, "东方财富", "前复权，起点=100")
    if ref.startswith("series:") and code:
        data = _closes(db.series(code, _start(as_of_day, 365), as_of[:10], adj="qfq"))
        return _tag(data, as_of, "东方财富", "前复权")
    if ref.startswith("index_series:"):
        secid = ref.split(":", 1)[1]
        data = _closes(db.index_series(secid, _start(as_of_day, 180), as_of[:10]))
        return _tag(data, as_of, "东方财富", "指数点位")
    if ref == "board_pct_changes" or ref.startswith("board_pct_changes:"):
        order = "gainers" if ref.endswith(":gainers") else "abs"
        return _boards(as_of, order)
    return {}


def _tag(data: dict, as_of: str, source: str, adj: str) -> dict:
    data["source"] = source
    data["adj"] = adj
    data["as_of"] = as_of[:10]
    return data


def _boards(as_of: str, order: str = "abs") -> dict:
    if order == "gainers":
        rows = db.board_pct_changes(as_of, k=8, order="gainers")
    else:
        rows = db.board_pct_changes(as_of, k=8)
    name, pct, day = _bench_pct(as_of)
    data = {"names": [x["board_name"] for x in rows],
            "values": [x["pct_chg"] for x in rows],
            "as_of": (rows[0]["date"] if rows else day) or as_of[:10]}
    if pct is not None:
        data["benchmark_name"] = name
        data["benchmark_value"] = pct
    return _tag(data, data["as_of"], "东方财富", "当日涨跌幅")


def _bench_pct(as_of: str) -> tuple[str, float | None, str]:
    hit = next((row for row in db.asof_index(as_of) if row.get("secid") == _BENCHMARK), None)
    if not hit:
        return _BENCH_NAME, None, ""
    return hit.get("name") or _BENCH_NAME, hit.get("pct_chg"), hit.get("date") or ""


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
