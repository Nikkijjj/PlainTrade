"""图表决策：六种 need_type、硬性 skip、取数后降级。不需要 API key。"""
from __future__ import annotations

import json
from pathlib import Path

from adapt.chart import confirm, plan
from adapt.render import render
from contracts.argdoc import ArgDoc, Claim, ExplanationStatus, Stance
from contracts.chart import ChartSpec

FIXTURES = Path(__file__).resolve().parent.parent / "cases" / "fixtures"


def _load(name: str) -> ArgDoc:
    raw = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return ArgDoc(**{k: v for k, v in raw.items() if not k.startswith("_")})


def _stock(text: str, *, question: str = "", stance=Stance.NEUTRAL,
           series_len: int | None = 40, code: str | None = "600519") -> ArgDoc:
    audit: dict = {"question": question}
    if series_len is not None:
        audit["series_len"] = series_len
    claims = [Claim(id="c1", type="inference", text=text)] if text else []
    return ArgDoc(task="stock_outlook", code=code, as_of="2025-01-04",
                  stance=stance, claims=claims, audit=audit)


def test_unknown_fixture_must_skip() -> None:
    spec = plan(_load("argdoc_unknown.json"))
    assert spec.decision.value == "skip"
    assert spec.need_type.value == "no_attribution"
    assert "确定性" in spec.reason


def test_unknown_beats_index_focus() -> None:
    doc = _load("argdoc_unknown.json")
    doc.audit["market_focus"] = {"type": "index", "secid": "1.000001", "name": "上证指数"}
    spec = plan(doc)
    assert spec.decision.value == "skip"
    assert spec.need_type.value == "no_attribution"


def test_fundamental_sample_skips() -> None:
    """只讲营收和估值时不出图，避免暗示判断来自走势。"""
    spec = plan(_load("argdoc_sample.json"))
    assert spec.decision.value == "skip"
    assert "不依赖价格图" in spec.reason


def test_compare_risk_trend_and_priority() -> None:
    compare = plan(_stock("它跑赢了同业"))
    assert compare.need_type.value == "compare"
    assert compare.chart_type == "relative_line"
    assert compare.caption
    assert "baseline_100" in compare.annotations

    risk = plan(_stock("近一年回撤不小"))
    assert risk.need_type.value == "risk"
    assert risk.chart_type == "drawdown_curve"

    trend = plan(_stock("看一下走势"))
    assert trend.need_type.value == "trend"
    assert trend.chart_type == "line"

    # 对比优先于风险
    both = plan(_stock("跑赢大盘，但回撤很大"))
    assert both.need_type.value == "compare"


def test_question_can_trigger_without_claim_keywords() -> None:
    spec = plan(_stock("营收还在增长", question="它相对大盘怎么样"))
    assert spec.need_type.value == "compare"


def test_price_word_alone_does_not_trigger_trend() -> None:
    spec = plan(_stock("价格中已包含较高预期"))
    assert spec.decision.value == "skip"


def test_short_series_and_no_view_and_no_code() -> None:
    short = plan(_stock("看走势", series_len=10))
    assert short.decision.value == "skip"
    assert "序列不足" in short.reason

    no_view = plan(_stock("看走势", stance=Stance.NO_VIEW))
    assert no_view.decision.value == "skip"
    assert "无明确结论" in no_view.reason

    missing = plan(_stock("看走势", code=None))
    assert missing.decision.value == "skip"
    assert "没有股票代码" in missing.reason


def test_series_len_missing_does_not_skip_at_plan() -> None:
    """长度要等取数后的 confirm；audit 里没有 series_len 时 plan 仍可 emit。"""
    spec = plan(_stock("看走势", series_len=None))
    assert spec.decision.value == "emit"
    assert spec.need_type.value == "trend"


def test_market_index_empty_boards_and_multiple_causes() -> None:
    index = ArgDoc(
        task="market_event", as_of="2025-01-04", stance=Stance.NO_VIEW,
        explanation_status=ExplanationStatus.SINGLE_CAUSE,
        audit={"market_focus": {"type": "index", "secid": "1.000001", "name": "上证指数"},
               "board_count": 0})
    spec = plan(index)
    assert spec.decision.value == "emit"
    assert spec.need_type.value == "trend"
    assert spec.data_ref == "index_series:1.000001"

    empty = ArgDoc(
        task="market_event", as_of="2025-01-04",
        explanation_status=ExplanationStatus.SINGLE_CAUSE,
        audit={"board_count": 0})
    skipped = plan(empty)
    assert skipped.decision.value == "skip"
    assert "板块数据不可用" in skipped.reason

    multi = ArgDoc(
        task="market_event", as_of="2025-01-04", stance=Stance.NO_VIEW,
        explanation_status=ExplanationStatus.MULTIPLE_CANDIDATES,
        audit={"board_count": 8})
    bar = plan(multi)
    assert bar.need_type.value == "attribution"
    assert bar.chart_type == "bar"
    assert "不是认定单一原因" in bar.caption


def test_allocation_emits_example() -> None:
    spec = plan(ArgDoc(task="allocation_literacy", as_of="2025-01-04",
                       stance=Stance.NO_VIEW))
    assert spec.decision.value == "emit"
    assert spec.need_type.value == "allocation"
    assert spec.chart_type == "stacked_bar"
    assert spec.data_ref == "allocation_example"
    assert "示例" in spec.caption
    assert "watermark_example_only" in spec.annotations


def test_confirm_downgrades_empty_data() -> None:
    trend = ChartSpec(decision="emit", need_type="trend", caption="走势")
    assert "序列不足" in confirm(trend, {"close": [1, 2, 3]}).reason

    boards = ChartSpec(decision="emit", need_type="attribution", caption="板块")
    assert "板块数据不可用" in confirm(boards, {"names": [], "values": []}).reason

    compare = ChartSpec(decision="emit", need_type="compare", caption="对比")
    out = confirm(compare, {"close": list(range(20)), "benchmark": []})
    assert "缺少基准" in out.reason

    kept = confirm(trend, {"close": list(range(20))})
    assert kept.decision.value == "emit"


def test_render_relative_and_stacked(tmp_path: Path) -> None:
    rel = ChartSpec(decision="emit", need_type="compare", caption="相对强弱",
                    chart_type="relative_line")
    path = render(rel, {
        "dates": [f"d{i}" for i in range(20)],
        "close": [100 + i for i in range(20)],
        "benchmark": [100] * 20,
        "benchmark_name": "上证指数",
    }, tmp_path)
    assert path.exists() and path.suffix == ".png"

    alloc = ChartSpec(decision="emit", need_type="allocation", caption="这是分配示意，不是建议",
                      chart_type="stacked_bar", annotations=["watermark_example_only"])
    path2 = render(alloc, {"names": ["活钱", "稳一点", "求增长"], "values": [30, 40, 30]},
                   tmp_path)
    assert path2.exists() and path2.name.startswith("stacked_bar_")
