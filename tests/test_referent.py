"""追问继承标的。不把上一轮回答正文送进下一轮。不调用模型。"""
from __future__ import annotations

import pytest

from config.settings import settings
from memory import chat_store
from memory.referent import bind, load
from pipeline.followup import selected


@pytest.fixture()
def store(tmp_path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "plantrade.db")
    chat_store._READY.clear()
    yield chat_store
    chat_store._READY.clear()


def _seed(store, *, pack, as_of="2025-01-04"):
    session = store.new_session()
    store.add_turn(session["id"], "user", "600519 今天涨了多少")
    store.add_turn(session["id"], "assistant", "涨了", {
        "one_liner": "营收还在增长这句话不能出现",
        "audit": {"task": "stock_outlook", "as_of": as_of,
                  "subject": {"kind": "stock", "code": "600519"},
                  "evidence_pack": pack},
    })
    return session["id"]


def test_why_inherits_code_without_previous_answer(store) -> None:
    sid = _seed(store, pack=[{
        "id": "ind", "source": "指标", "doc_type": "market_data",
        "publish_time": "2025-01-03", "quote": "收盘涨了1%",
    }])
    bound = bind(sid, "为什么", "2025-01-04")
    assert bound.locked and bound.reason
    assert bound.code == "600519"
    assert bound.task == "stock_outlook"
    assert "营收还在增长" not in bound.for_analysts()
    assert bound.pack[0]["quote"] == "收盘涨了1%"


def test_new_code_or_index_does_not_inherit(store) -> None:
    sid = _seed(store, pack=[])
    other = bind(sid, "000001 怎么样", "2025-01-04")
    assert not other.locked and other.code is None
    index = bind(sid, "上证指数怎么样", "2025-01-04")
    assert not index.locked


def test_no_session_adds_no_subject() -> None:
    bound = bind(None, "为什么", "2025-01-04")
    assert not bound.locked and not bound.reason
    assert bound.for_analysts() == "为什么"


def test_load_returns_quote_not_answer(store) -> None:
    sid = _seed(store, pack=[{
        "id": "doc1", "source": "公告", "doc_type": "announcement",
        "publish_time": "2025-01-02", "quote": "拟分红",
    }])
    got = load(sid)
    assert got is not None
    assert got["pack"][0]["quote"] == "拟分红"
    assert "one_liner" not in got
    assert "营收还在增长" not in str(got)


def test_reason_followup_skips_technical_and_known_filings() -> None:
    prices = [{"doc_type": "market_data"}]
    assert selected("stock_outlook", prices) == ["disclosure"]
    assert "technical" not in selected("stock_outlook", prices)
    filed = prices + [{"doc_type": "announcement"}]
    assert selected("stock_outlook", filed) == []
    assert selected("market_event", [{"doc_type": "market_data"}]) == ["news"]
    assert selected("market_event", [{"doc_type": "news"}]) == []


def test_compare_followup_keeps_the_board(store) -> None:
    session = store.new_session()
    store.add_turn(session["id"], "user", "最近白酒行业怎么样？")
    store.add_turn(session["id"], "assistant", "跌了", {
        "one_liner": "不能出现",
        "audit": {"task": "market_event", "as_of": "2026-12-13",
                  "subject": {"kind": "board", "name": "白酒Ⅲ"},
                  "evidence_pack": []},
    })
    bound = bind(session["id"], "和大盘比怎么样？", "2026-12-13")
    assert bound.locked and not bound.reason
    assert bound.subject == {"kind": "board", "name": "白酒Ⅲ"}
    assert bound.task == "market_event"
    assert "白酒" in bound.for_analysts()
    named = bind(session["id"], "上证指数怎么样", "2026-12-13")
    assert not named.locked


def test_named_board_compare_does_not_inherit(store) -> None:
    sid = _seed(store, pack=[])
    bound = bind(sid, "白酒行业和大盘比怎么样？", "2025-01-04")
    assert not bound.locked


def test_subject_records_board_and_theme() -> None:
    from pipeline.followup import subject_of
    assert subject_of("market_event", None, "最近白酒行业怎么样") == {
        "kind": "board", "name": "白酒Ⅲ"}
    assert subject_of("market_event", None, "这周科技股涨势如何") == {
        "kind": "theme", "name": "科技"}
    assert subject_of("stock_outlook", "600519", "和大盘比怎么样")["code"] == "600519"


def test_changed_as_of_keeps_code_but_drops_pack(store) -> None:
    sid = _seed(store, pack=[{"id": "ind", "doc_type": "market_data",
                              "source": "指标", "publish_time": "2025-01-03", "quote": "x"}])
    bound = bind(sid, "为什么", "2025-02-01")
    assert bound.locked and bound.code == "600519"
    assert not bound.reason
    assert bound.pack == []
