"""资产数字清理与历史回放。"""
from __future__ import annotations

import pytest

from config.settings import settings
from memory import chat_store


@pytest.fixture()
def store(tmp_path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "plantrade.db")
    chat_store._READY.clear()
    yield chat_store
    chat_store._READY.clear()


@pytest.mark.parametrize("text,leaked", [
    ("我持仓 30%", "30"),
    ("成本价 1600", "1600"),
    ("账户余额 50000", "50000"),
    ("我打算投 30%", "30"),
    ("本金 8 万，亏损 5000", "5000"),
])
def test_keyword_plus_number_is_redacted(store, text: str, leaked: str) -> None:
    s = store.new_session()
    store.add_turn(s["id"], "user", text)
    stored = store.get_session(s["id"])["turns"][0]["text"]
    assert leaked not in stored
    assert store.REDACTED in stored


def test_market_percent_not_redacted(store) -> None:
    s = store.new_session()
    q = "为什么创业板跌 5%？"
    store.add_turn(s["id"], "user", q)
    assert store.get_session(s["id"])["turns"][0]["text"] == q


@pytest.mark.parametrize("text", ["我想投资600519", "想配置2026年的计划", "600519 这只怎么样？"])
def test_stock_code_and_year_not_redacted(store, text: str) -> None:
    s = store.new_session()
    store.add_turn(s["id"], "user", text)
    assert store.get_session(s["id"])["turns"][0]["text"] == text


def test_scrub_masks_user_tokens_in_payload(store) -> None:
    tokens = store.asset_tokens("我有 10 万")
    payload = {"one_liner": "按 10 万来算，先看期限",
               "why": [{"point": "2026-10-26 的公告提到营收 1231 亿元"}]}
    out = store.scrub(payload, tokens)
    assert "10 万" not in out["one_liner"] and store.REDACTED in out["one_liner"]
    assert out["why"][0]["point"] == "2026-10-26 的公告提到营收 1231 亿元"


def test_scrub_is_noop_without_tokens(store) -> None:
    assert store.scrub({"a": "10 万"}, []) == {"a": "10 万"}


def test_chinese_amount_is_removed_from_question_and_answer(store) -> None:
    question = "我有十万元，怎么分配？"
    tokens = store.asset_tokens(question)
    assert tokens == ["十万"]
    s = store.new_session()
    store.add_turn(s["id"], "user", question)
    answer = store.scrub({"one_liner": "十万元先看使用期限"}, tokens)
    store.add_turn(s["id"], "assistant", answer["one_liner"], answer)
    turns = store.get_session(s["id"])["turns"]
    assert "十万" not in turns[0]["text"]
    assert "十万" not in turns[1]["text"]
    assert "十万" not in turns[1]["brief"]["one_liner"]


def test_scrub_keeps_replay_structure_intact(store) -> None:
    tokens = store.asset_tokens("我有 10 万")
    brief = {
        "one_liner": "按 10 万来算",
        "why": [{"point": "10 万要留备用", "evidence": ["e10"]}],
        "charts": [{"spec": {"caption": "10 万的示例", "data_ref": "series:10"},
                    "image_path": "data:image/png;base64,10abc"}],
        "sources": [{"label": "2025-10 公告", "url": "https://example.com/10"}],
        "citations": ["2025-10 公告"],
    }
    cleaned = store.scrub(brief, tokens)
    assert store.REDACTED in cleaned["one_liner"]
    assert store.REDACTED in cleaned["why"][0]["point"]
    assert store.REDACTED in cleaned["charts"][0]["spec"]["caption"]
    assert cleaned["why"][0]["evidence"] == ["e10"]
    assert cleaned["charts"][0]["image_path"] == brief["charts"][0]["image_path"]
    assert cleaned["charts"][0]["spec"]["data_ref"] == "series:10"
    assert cleaned["sources"] == brief["sources"]
    assert cleaned["citations"] == brief["citations"]
    s = store.new_session()
    store.add_turn(s["id"], "assistant", cleaned["one_liner"], cleaned)
    assert store.get_session(s["id"])["turns"][0]["brief"] == cleaned


def test_single_digit_token_requires_unit(store) -> None:
    """「1 万元」的 token 是「1」；不能把「第 1 条依据」也洗掉。"""
    tokens = store.asset_tokens("我有 1 万元")
    assert tokens == ["1"]
    out = store.scrub({"one_liner": "这是第 1 条依据，按 1 万元算"}, tokens)
    assert "第 1 条依据" in out["one_liner"], "序号被误伤"
    assert "1 万元" not in out["one_liner"]
    assert store.REDACTED in out["one_liner"]
