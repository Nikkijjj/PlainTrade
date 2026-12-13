"""市场分析师 + market_event 链路测试：离线 mock，不依赖 key。"""
from __future__ import annotations

import json

import pytest

from agents.analysts.market import MarketAnalyst
from pipeline.research import _focus_market, _market_focus, research


def _market_ctx() -> dict:
    return {
        "task": "market_event", "code": None, "as_of": "2025-04-08",
        "question": "今天创业板怎么样",
        "docs": [], "financials": {}, "valuation": {}, "indicators": {},
        "market_index": [
            {"secid": "0.399006", "name": "创业板指", "date": "2025-04-07",
             "close": 1812.0, "pct_chg": -12.5},
            {"secid": "1.000001", "name": "上证指数", "date": "2025-04-07",
             "close": 3022.0, "pct_chg": -7.0},
        ],
        "market_boards": [
            {"date": "2025-04-07", "board_code": "BK0001",
             "board_name": "计算机设备", "pct_chg": -9.0},
        ],
        "market_news": [],
        "evidence_ids": ["index:0.399006", "index:1.000001", "board:BK0001"],
    }


def test_market_analyst_only_fact(monkeypatch: pytest.MonkeyPatch) -> None:
    """市场分析师只保留 fact，丢掉 inference（不做因果推断）。"""
    from agents.analysts.market import _Payload
    from contracts.argdoc import Claim
    payload = _Payload(claims=[
        Claim(id="m1", type="fact", text="创业板指跌 12.5%",
              evidence=["index:0.399006"]),
        Claim(id="m2", type="inference", text="可能是流动性收紧导致",
              evidence=[]),
    ])
    claims = MarketAnalyst().parse(payload, {})
    assert [c.type for c in claims] == ["fact"]
    assert claims[0].text == "创业板指跌 12.5%"


def test_research_market_event_produces_argdoc(monkeypatch: pytest.MonkeyPatch) -> None:
    """market_event 走市场分析师：调工具拿证据 → 产出带证据的 ArgDoc，不再 no_view。"""
    # mock DB：工具结果用假数据，不碰真实库
    monkeypatch.setattr("data.db.asof_index", lambda as_of: [
        {"secid": "0.399006", "name": "创业板指", "date": "2025-04-07",
         "close": 1812.0, "pct_chg": -12.5},
    ])
    monkeypatch.setattr("data.db.board_pct_changes", lambda as_of, k=8: [])
    monkeypatch.setattr("data.db.news_since", lambda since, k=30, until=None: [])
    monkeypatch.setattr("data.db.search_docs", lambda *a, **kw: [])
    monkeypatch.setattr("data.db.board_announcements", lambda *a, **kw: [])

    # MarketAnalyst 第一次调 get_index，第二次输出最终 JSON
    state = {"n": 0}

    def fake_complete_with_tools(prompt_name, messages, tools=None, **kw):
        state["n"] += 1
        if state["n"] == 1:
            return {"content": None, "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "get_index", "arguments": "{}"}}]}
        return {"content": json.dumps({"claims": [
            {"id": "m1", "type": "fact", "text": "创业板指跌 12.5%",
             "evidence": ["index:0.399006"]}]}),
            "tool_calls": []}

    monkeypatch.setattr("llm.client.complete_with_tools", fake_complete_with_tools)

    # manager 仍走 llm.structured.complete（complete_json 内部）
    def fake_complete(prompt_name: str, **kw: object) -> str:
        if prompt_name == "manager":
            return json.dumps({
                "stance": "negative", "confidence": 0.7,
                "claims": [{"id": "c1", "type": "fact", "text": "创业板指跌 12.5%",
                            "evidence": ["index:0.399006"]}],
                "counter_arguments": [],
                "invalidation_conditions": ["出现官方确认的事件后重新评估"],
                "information_gaps": ["未找到单一确认原因"],
                "explanation_status": "unknown",
            })
        raise AssertionError(f"unexpected prompt {prompt_name}")

    monkeypatch.setattr("llm.structured.complete", fake_complete)
    argdoc = research(_market_ctx())
    assert argdoc.stance.value != "no_view"
    assert argdoc.claims
    assert argdoc.evidence
    assert argdoc.dangling_evidence() == []
    assert argdoc.explanation_status.value == "unknown"


def test_focus_market_index_only() -> None:
    """问"上证指数"→ 只看上证指数，不要板块。"""
    idx = [{"name": "上证指数"}, {"name": "创业板指"}]
    boards = [{"board_name": "银行"}, {"board_name": "计算机设备"}]
    i, b = _focus_market("今天上证指数什么情况", idx, boards)
    assert [x["name"] for x in i] == ["上证指数"]
    assert b == []


def test_focus_market_tech_boards() -> None:
    """问"科技板块"→ 只留科创50（科技指数），板块只留科技成长。"""
    idx = [{"name": "上证指数"}, {"name": "创业板指"}, {"name": "科创50"}]
    boards = [{"board_name": "银行"}, {"board_name": "计算机设备"},
              {"board_name": "电池"}, {"board_name": "白酒Ⅲ"}]
    i, b = _focus_market("今天科技板块怎么样", idx, boards)
    assert [x["name"] for x in i] == ["科创50"]
    assert [x["board_name"] for x in b] == ["计算机设备", "电池"]


def test_focus_market_generic_keeps_all() -> None:
    """问"大盘/市场"→ 全给。"""
    idx = [{"name": "上证指数"}, {"name": "创业板指"}]
    boards = [{"board_name": "银行"}, {"board_name": "计算机设备"}]
    i, b = _focus_market("今天大盘怎么样", idx, boards)
    assert len(i) == 2 and len(b) == 2


def test_market_focus_index() -> None:
    """问"上证/创业板"→ 识别出指数聚焦点。"""
    idx = [{"secid": "1.000001", "name": "上证指数"},
           {"secid": "0.399006", "name": "创业板指"}]
    assert _market_focus("今天上证指数怎么样", idx) == \
        {"type": "index", "secid": "1.000001", "name": "上证指数"}
    assert _market_focus("今天创业板怎么样", idx) == \
        {"type": "index", "secid": "0.399006", "name": "创业板指"}
    assert _market_focus("今天大盘怎么样", idx) is None


def test_chart_plan_index_focus_uses_trend() -> None:
    """指数问题 → 画指数走势线，不是板块柱状图。"""
    from adapt.chart import plan
    from contracts.argdoc import ArgDoc, ExplanationStatus, Stance
    argdoc = ArgDoc(task="market_event", as_of="2026-11-30",
                    stance=Stance.MILDLY_POSITIVE,
                    explanation_status=ExplanationStatus.MULTIPLE_CANDIDATES,
                    audit={"market_focus": {"type": "index", "secid": "1.000001",
                                            "name": "上证指数"}})
    spec = plan(argdoc)
    assert spec.data_ref == "index_series:1.000001"
    assert spec.need_type.value == "trend"
