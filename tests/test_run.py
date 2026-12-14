"""pipeline.run 冒烟测试：mock 掉 router，验证短路与组装不崩（离线）。"""
from __future__ import annotations

import pytest

from agents.router import RouteResult
from pipeline.run import _asking_today, _shown_time, _trading_day_note, run


def test_run_chit_chat_short_circuit(monkeypatch: pytest.MonkeyPatch) -> None:
    """寒暄短路：不取数、不调分析师，只做一次轻量 LLM 回一句。"""
    monkeypatch.setattr("pipeline.run.route",
                        lambda user_text, as_of=None: RouteResult(task="chit_chat", as_of=as_of))
    monkeypatch.setattr("llm.structured.complete",
                        lambda prompt_name, **kw: '{"one_liner":"你好！我能帮你看市场、个股、怎么分配钱。"}')
    b = run("你好", "2025-01-04")
    assert b.task == "chit_chat"
    assert "你好" in b.one_liner
    assert b.charts == []


def test_run_chit_chat_llm_failure_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """chit_chat 的 LLM 挂了要落兜底话术，不能崩。"""
    monkeypatch.setattr("pipeline.run.route",
                        lambda user_text, as_of=None: RouteResult(task="chit_chat", as_of=as_of))
    def boom(prompt_name: str, **kw: object) -> str:
        raise RuntimeError("网络断")
    monkeypatch.setattr("llm.structured.complete", boom)
    b = run("珠穆朗玛峰多高", "2025-01-04")
    assert b.task == "chit_chat"
    assert "PlainTrade" in b.one_liner


def test_run_allocation_short_circuit(monkeypatch: pytest.MonkeyPatch) -> None:
    """钱怎么放：不跑分析师，走配置科普短路。"""
    monkeypatch.setattr("pipeline.run.route",
                        lambda user_text, as_of=None: RouteResult(task="allocation_literacy", as_of=as_of))
    monkeypatch.setattr("llm.structured.complete",
                        lambda prompt_name, **kw: '{"one_liner":"先看目标期限","points":["分散化","风险匹配"]}')
    b = run("我手上有10万怎么分", "2025-01-04")
    assert b.task == "allocation_literacy"
    assert [w.point for w in b.why] == ["分散化", "风险匹配"]


def test_closed_note_only_when_asking_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("pipeline.run.db.is_trading_day", lambda day: day != "2026-12-13")
    monkeypatch.setattr("pipeline.run.db.latest_data_date", lambda: "2026-12-11")
    assert _asking_today("2025年1月3日，上证指数的走势怎么样？", "2026-12-13") is False
    assert _asking_today("最近白酒行业怎么样？", "2026-12-13") is False
    assert _asking_today("今天上证指数怎么样？", "2026-12-13") is True
    note = _trading_day_note("2026-12-13")
    assert "周日" in note and "2026-12-11" in note
    assert _shown_time("2026-12-12 23:59:59") == "2026-12-12"
    assert _shown_time("2026-12-12 09:30:00") == "2026-12-12 09:30:00"
