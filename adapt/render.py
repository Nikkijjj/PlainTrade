"""确定性渲染：ChartSpec + 数据 -> PNG。LLM 不接触数值。涨红跌绿。"""
from __future__ import annotations

import uuid
from pathlib import Path

from adapt.chart_stats import drawdown_note, drawdown_span, excess_note, footer, range_note

_UP, _DOWN, _INK = "#c0392b", "#1e8449", "#1c2833"
_MUTED, _GRID, _NAVY = "#5d6d7e", "#e5e8eb", "#1a5276"


def render(spec, data: dict, out_dir: Path) -> Path:
    """按 chart_type 画图。标题带区间数字，脚注带来源、截止日期和口径。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Arial Unicode MS", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{spec.chart_type or 'chart'}_{uuid.uuid4().hex[:8]}.png"
    fig, ax = plt.subplots(figsize=(9.2, 4.8), dpi=140)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    drawers = {"drawdown_curve": _drawdown, "bar": _bar, "relative_line": _relative, "stacked_bar": _stacked}
    note = drawers.get(spec.chart_type, _line)(ax, data)
    title = (spec.caption or "").split("，")[0].strip() or "走势"
    _frame(ax, f"{title}    {note}" if note else title)
    fig.text(0.01, 0.012, footer(spec.caption or "", data), fontsize=8, color=_MUTED)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.savefig(path, bbox_inches="tight", pad_inches=0.28, facecolor="white")
    plt.close(fig)
    return path


def _frame(ax, title: str) -> None:
    ax.set_title(title, loc="left", fontsize=12, color=_INK, pad=10)
    ax.grid(axis="y", color=_GRID, lw=0.8, zorder=0)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(labelsize=8, colors=_INK)
    ax.spines["left"].set_color("#d5d8dc")
    ax.spines["bottom"].set_color("#d5d8dc")


def _date_ticks(ax, dates) -> None:
    if not dates:
        return
    step = max(1, len(dates) // 6)
    ax.set_xticks(list(range(len(dates)))[::step])
    ax.set_xticklabels([str(d)[:10] for d in list(dates)[::step]], rotation=30, ha="right", fontsize=8)


def _fmt(value: float, unit: str = "") -> str:
    if unit == "%":
        return f"{value:+.2f}%"
    return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:.2f}"


def _pad(ax, values: list) -> None:
    lo, hi = min(values), max(values)
    span = (hi - lo) or abs(hi) or 1
    ax.set_ylim(lo - span * 0.22, hi + span * 0.22)


def _mark(ax, index: int, y: float, text: str, *, n: int, above: bool, drop: int = 18) -> None:
    ax.scatter([index], [y], s=26, zorder=5, color=_INK)
    side = index < n / 2
    ax.annotate(
        text, (index, y), textcoords="offset points",
        xytext=(8 if side else -8, 14 if above else -drop),
        ha="left" if side else "right", va="bottom" if above else "top",
        fontsize=8, color=_INK,
        bbox=dict(boxstyle="round,pad=0.2", fc="white", ec=_GRID, alpha=0.94))


def _mark_hi_lo(ax, values: list, dates, *, end_above: bool = True) -> None:
    if not values:
        return
    imax = max(range(len(values)), key=lambda i: values[i])
    imin = min(range(len(values)), key=lambda i: values[i])
    last = len(values) - 1
    marks = [(imax, "高", True)]
    if imin != imax:
        marks.append((imin, "低", False))
    for index, tag, above in marks:
        if index == last:
            tag += "·期末"
        _mark(ax, index, values[index], _callout(tag, dates, index, values[index]),
              n=len(values), above=above)
    if last not in (imax, imin):
        _mark(ax, last, values[last], _callout("期末", dates, last, values[last]),
              n=len(values), above=end_above)


def _callout(tag: str, dates, index: int, value: float) -> str:
    day = str(dates[index])[:10] if dates and index < len(dates) else ""
    return f"{tag} {day} {_fmt(value)}".strip()


def _line(ax, data: dict) -> str:
    close = data.get("close") or []
    ax.plot(list(range(len(close))), close, color=_NAVY, lw=1.8, zorder=3)
    ax.set_ylabel("收盘")
    if close:
        _pad(ax, close)
        _mark_hi_lo(ax, close, data.get("dates") or [])
    _date_ticks(ax, data.get("dates") or [])
    return range_note(close)


def _drawdown(ax, data: dict) -> str:
    close = data.get("close") or []
    span = drawdown_span(close)
    if not span:
        raise ValueError("drawdown 需要 close 序列")
    dd, dates = span["dd"], data.get("dates") or []
    x = list(range(len(dd)))
    ax.plot(x, dd, color=_UP, lw=1.6, zorder=3)
    ax.fill_between(x, dd, 0, color=_UP, alpha=0.12, zorder=2)
    ax.axhline(0, color=_MUTED, lw=0.7)
    _mark(ax, span["trough_i"], span["depth"], f"低点 {_fmt(span['depth'], '%')}",
          n=len(dd), above=False)
    if span["peak_i"] != span["trough_i"]:
        day = str(dates[span["peak_i"]])[:10] if dates else ""
        _mark(ax, span["peak_i"], dd[span["peak_i"]], f"前高 {day}".strip(), n=len(dd), above=True)
    ax.set_ylabel("自高点回撤（%）")
    _pad(ax, dd)
    _date_ticks(ax, dates)
    return drawdown_note(close, dates)


def _bar(ax, data: dict) -> str:
    pairs = sorted(zip(data.get("names") or [], data.get("values") or []), key=lambda item: item[1])
    names = [name for name, _ in pairs]
    values = [value for _, value in pairs]
    ax.barh(names, values, color=[_DOWN if v < 0 else _UP for v in values], height=0.62, zorder=3)
    bench = data.get("benchmark_value")
    span = max([abs(v) for v in values] + ([abs(bench)] if bench is not None else []), default=1) or 1
    bounds = [0, *values] + ([bench] if bench is not None else [])
    right = max(bounds) + span * 0.06
    for index, value in enumerate(values):
        ax.text(right, index, _fmt(value, "%"), va="center", ha="left", fontsize=8, color=_INK)
    ax.set_xlim(min(bounds) - span * 0.1, right + span * 0.4)
    ax.axvline(0, color=_MUTED, lw=0.8)
    note = ""
    if bench is not None and names:
        name = data.get("benchmark_name") or "上证"
        ax.axvline(bench, color=_NAVY, ls="--", lw=1.0, zorder=2)
        note = f"{name}当日 {_fmt(bench, '%')}"
    ax.set_xlabel("涨跌幅（%）")
    return note


def _relative(ax, data: dict) -> str:
    close = data.get("close") or []
    bench = list(data.get("benchmark") or [])
    name = data.get("benchmark_name") or "上证"
    ax.plot(list(range(len(close))), close, color=_UP, lw=1.8, zorder=3, label="这只")
    bench_up = True
    if bench and close:
        n = min(len(close), len(bench))
        ax.plot(range(n), bench[:n], color=_NAVY, lw=1.4, label=name)
        bench_up = bench[n - 1] >= close[n - 1]
        _mark(ax, n - 1, bench[n - 1], f"{name} {_fmt(bench[n - 1])}",
              n=len(close), above=bench_up)
    ax.axhline(100, color=_MUTED, lw=0.8, ls="--")
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    ax.set_ylabel("起点 = 100")
    if close:
        _pad(ax, close + bench)
        _mark_hi_lo(ax, close, data.get("dates") or [], end_above=not bench_up)
    _date_ticks(ax, data.get("dates") or [])
    return excess_note(close, bench, name)


def _stacked(ax, data: dict) -> str:
    names, values = data.get("names") or [], data.get("values") or []
    palette = ["#5d6d7e", _NAVY, _UP]
    left = 0.0
    for index, (name, value) in enumerate(zip(names, values)):
        ax.barh([0], [value], left=left, height=0.42, color=palette[index % 3], label=f"{name} {value:g}")
        if value >= 8:
            ax.text(left + value / 2, 0, f"{value:.0f}", ha="center", va="center", color="white", fontsize=10)
        left += value
    ax.set_yticks([])
    ax.set_xlabel("示例比例")
    ax.legend(loc="upper center", ncol=max(1, len(names)), frameon=False, fontsize=8)
    ax.text(0.5, 0.55, "示例非建议", transform=ax.transAxes, fontsize=20, color=_MUTED, alpha=0.35, ha="center")
    return "示例非建议"
