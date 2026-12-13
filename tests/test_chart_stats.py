"""区间涨跌、超额、回撤跨度、脚注，以及三种图能画出来。"""
from __future__ import annotations

from pathlib import Path

from adapt.chart_stats import drawdown_note, drawdown_span, excess_points, footer, period_return
from adapt.render import render
from contracts.chart import ChartSpec


def test_period_return_and_excess() -> None:
    got = period_return([100, 110])
    assert got is not None and abs(got - 10) < 1e-6
    assert period_return([0, 110]) is None
    assert excess_points([100, 110], [100, 103]) == 7


def test_drawdown_span_uses_the_peak_before_the_trough() -> None:
    span = drawdown_span([10, 12, 9, 11])
    assert span is not None
    assert span["peak_i"] == 1
    assert span["trough_i"] == 2
    assert span["depth"] == -25
    # 0% 是前高，不是另一个高点；标注写回撤幅度，不带负号。
    assert span["dd"][1] == 0
    note = drawdown_note([10, 12, 9, 11], ["2024-01-01", "2024-02-01", "2024-03-01", "2024-04-01"])
    assert note == "2024-02-01 高点 → 2024-03-01，回撤 25.00%"


def test_footer_names_source_asof_and_adjustment() -> None:
    text = footer("上证指数近半年走势", {
        "source": "东方财富", "dates": ["2024-07-08", "2025-01-02"], "adj": "指数点位"})
    assert "仅供理解，非投资建议" in text
    assert "资料来源：东方财富" in text
    assert "截至 2025-01-02" in text
    assert "指数点位" in text


def test_render_line_drawdown_and_benchmark_bar(tmp_path: Path) -> None:
    dates = [f"2024-01-{i:02d}" for i in range(1, 21)]
    close = [10, 12, 11, 14, 13, 15, 14, 16, 15, 17, 16, 18, 17, 19, 18, 20, 19, 18, 17, 16]
    line = render(ChartSpec(decision="emit", need_type="trend", caption="价格走势，供理解"),
                  {"dates": dates, "close": close, "source": "东方财富", "adj": "前复权",
                   "as_of": "2024-01-20"}, tmp_path)
    assert line.exists() and line.name.startswith("line_")

    risk = render(ChartSpec(decision="emit", need_type="risk", caption="回撤"),
                  {"dates": dates, "close": close, "source": "东方财富", "adj": "前复权"}, tmp_path)
    assert risk.exists() and risk.name.startswith("drawdown_curve_")

    bar = render(ChartSpec(decision="emit", need_type="attribution", caption="板块涨跌"),
                 {"names": ["银行", "食品"], "values": [1.2, -0.8],
                  "benchmark_name": "上证指数", "benchmark_value": 0.4,
                  "source": "东方财富", "as_of": "2025-01-02", "adj": "当日涨跌幅"}, tmp_path)
    assert bar.exists() and bar.name.startswith("bar_")


def test_chart_data_tags_index_series() -> None:
    if not Path("data_files/plantrade.db").exists():
        import pytest
        pytest.skip("无数据快照，跳过取数检查")
    from contracts.chart import ChartSpec
    from pipeline.chart_signals import chart_data

    spec = ChartSpec(decision="emit", need_type="trend", caption="上证指数近半年走势",
                     data_ref="index_series:1.000001")
    data = chart_data(spec, None, "2025-01-04")
    assert len(data["close"]) >= 20
    assert data["source"] == "东方财富"
    assert data["adj"] == "指数点位"
    assert str(data["dates"][-1])[:10] <= "2025-01-04"
