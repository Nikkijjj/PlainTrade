"""图上要写的数字。不含绘图。"""
from __future__ import annotations


def pct_text(value: float) -> str:
    return f"{value:+.2f}%"


def period_return(closes: list) -> float | None:
    """区间涨跌幅（%）。起点为 0 或序列太短时不计算。"""
    if len(closes) < 2 or not closes[0]:
        return None
    return (float(closes[-1]) / float(closes[0]) - 1.0) * 100.0


def excess_points(stock: list, bench: list) -> float | None:
    """两条都从 100 起算时，期末差就是超额（百分点）。"""
    if not stock or not bench:
        return None
    n = min(len(stock), len(bench))
    return float(stock[n - 1]) - float(bench[n - 1])


def drawdown_span(closes: list) -> dict | None:
    """最大回撤那一段：当时的前高下标、低点下标、回撤幅度（%）。"""
    if not closes:
        return None
    peak_px = -float("inf")
    peak_at = 0
    underwater = []
    peaks = []
    for i, px in enumerate(closes):
        if px >= peak_px:
            peak_px = px
            peak_at = i
        peaks.append(peak_at)
        underwater.append((px - peak_px) / peak_px * 100 if peak_px else 0.0)
    trough = min(range(len(underwater)), key=lambda i: underwater[i])
    return {"dd": underwater, "peak_i": peaks[trough], "trough_i": trough,
            "depth": underwater[trough]}


def range_note(closes: list) -> str:
    ret = period_return(closes)
    return "" if ret is None else f"区间 {pct_text(ret)}"


def excess_note(stock: list, bench: list, bench_name: str = "上证") -> str:
    extra = excess_points(stock, bench)
    if extra is None:
        return range_note(stock)
    return f"相对{bench_name}超额 {pct_text(extra)}"


def drawdown_note(closes: list, dates) -> str:
    span = drawdown_span(closes)
    if not span:
        return ""
    peak = _day(dates, span["peak_i"])
    trough = _day(dates, span["trough_i"])
    left = f"{peak} 高点" if peak else "高点"
    return f"{left} → {trough or '低点'}，回撤 {abs(span['depth']):.2f}%"


def footer(caption: str, data: dict) -> str:
    parts = []
    if caption:
        parts.append(caption + "｜仅供理解，非投资建议")
    meta = []
    if data.get("source"):
        meta.append("资料来源：" + str(data["source"]))
    dates = data.get("dates") or []
    end = str(dates[-1])[:10] if dates else str(data.get("as_of") or "")[:10]
    if end:
        meta.append("截至 " + end)
    if data.get("adj"):
        meta.append(str(data["adj"]))
    if meta:
        parts.append(" · ".join(meta))
    return "    ".join(parts)


def _day(dates, index: int) -> str:
    if dates and index < len(dates):
        return str(dates[index])[:10]
    return ""
