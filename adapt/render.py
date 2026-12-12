"""确定性渲染：ChartSpec + 数据 -> PNG。LLM 不接触任何数值。

涨红跌绿。相对收益两条线基准 100；配置示意带「示例非建议」。
"""
from __future__ import annotations

import uuid
from pathlib import Path

_UP = "#c0392b"       # 涨红
_DOWN = "#27ae60"     # 跌绿


def render(spec, data: dict, out_dir: Path) -> Path:
    """按 chart_type 画图，强制加 caption 与免责标注。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    # 中文字体：不设会整图中文变方框（DejaVu Sans 无 CJK 字形）
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei",
                                       "Arial Unicode MS", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{spec.chart_type or 'chart'}_{uuid.uuid4().hex[:8]}.png"
    fig, ax = plt.subplots(figsize=(8, 4))
    kind = spec.chart_type
    if kind == "drawdown_curve":
        _drawdown(ax, data)
    elif kind == "bar":
        _bar(ax, data)
    elif kind == "relative_line":
        _relative(ax, data)
    elif kind == "stacked_bar":
        _stacked(ax, data)
    else:
        _line(ax, data)
    if spec.caption:
        fig.text(0.01, 0.01, spec.caption + "｜仅供理解，非投资建议",
                 fontsize=8, color="gray")
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path


def _date_ticks(ax, dates) -> None:
    if not dates:
        return
    step = max(1, len(dates) // 6)
    x = list(range(len(dates)))
    ax.set_xticks(x[::step])
    ax.set_xticklabels(list(dates)[::step], rotation=45, fontsize=8)


def _drawdown(ax, data: dict) -> None:
    close = data.get("close") or []
    if not close:
        raise ValueError("drawdown 需要 close 序列")
    peak, dd = -float("inf"), []
    for c in close:
        peak = max(peak, c)
        dd.append((c - peak) / peak * 100 if peak else 0.0)
    x = list(range(len(dd)))
    ax.plot(x, dd, color=_UP)
    ax.fill_between(x, dd, 0, color=_UP, alpha=0.15)
    ax.set_title("回撤曲线（%）")
    _date_ticks(ax, data.get("dates") or [])


def _bar(ax, data: dict) -> None:
    names, values = data.get("names") or [], data.get("values") or []
    colors = [_DOWN if v < 0 else _UP for v in values]
    ax.barh(names, values, color=colors)
    ax.set_title("板块涨跌幅（%）")
    ax.axvline(0, color="gray", lw=0.8)


def _line(ax, data: dict) -> None:
    close = data.get("close") or []
    ax.plot(list(range(len(close))), close, color="#2c3e50")
    ax.set_title("价格")
    _date_ticks(ax, data.get("dates") or [])


def _relative(ax, data: dict) -> None:
    close = data.get("close") or []
    bench = data.get("benchmark") or []
    x = list(range(len(close)))
    ax.plot(x, close, color=_UP, label="这只")
    if bench:
        n = min(len(x), len(bench))
        ax.plot(x[:n], list(bench)[:n], color="#2c3e50",
                label=data.get("benchmark_name") or "基准")
    ax.axhline(100, color="gray", lw=0.8, ls="--")
    ax.legend()
    ax.set_title("相对强弱（起点=100）")
    _date_ticks(ax, data.get("dates") or [])


def _stacked(ax, data: dict) -> None:
    names, values = data.get("names") or [], data.get("values") or []
    palette = ["#5d6d7e", "#1a5276", _UP]
    left = 0.0
    for i, (name, value) in enumerate(zip(names, values)):
        ax.barh([0], [value], left=left, color=palette[i % len(palette)], label=name)
        left += value
    ax.set_yticks([])
    ax.legend(loc="upper center", ncol=max(1, len(names)))
    ax.set_title("分配示意（示例非建议）")
    ax.text(0.5, 0.42, "示例非建议", transform=ax.transAxes, fontsize=22,
            color="gray", alpha=0.35, ha="center", va="center")
