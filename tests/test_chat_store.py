"""D-24 对话历史：会话/轮次的落盘、回放与隔离。

关键约束：
* 会话写**独立** chat.db，绝不写 plantrade.db（事实库是只读快照，还在 git 里）；
* 标题取第一句用户提问，之后不再变；
* 完整 PlainBrief 存 payload，回放时反序列化成 `brief`。
"""
from __future__ import annotations

import pytest

from config.settings import settings
from memory import chat_store


@pytest.fixture()
def store(tmp_path, monkeypatch: pytest.MonkeyPatch):
    """每个用例一个独立的临时库，避免污染 data_files/。"""
    monkeypatch.setattr(settings, "db_path", tmp_path / "plantrade.db")
    chat_store._READY.clear()
    yield chat_store
    chat_store._READY.clear()


def test_db_is_separate_from_fact_db(store, tmp_path) -> None:
    assert store.db_path() == tmp_path / "chat.db"
    assert store.db_path() != settings.db_path


def test_new_session_is_listed(store) -> None:
    s = store.new_session()
    rows = store.list_sessions()
    assert [r["id"] for r in rows] == [s["id"]]
    assert rows[0]["turns"] == 0


def test_add_turn_and_replay(store) -> None:
    s = store.new_session()
    store.add_turn(s["id"], "user", "600519 这只怎么样？")
    store.add_turn(s["id"], "assistant", "谨慎偏乐观", {"one_liner": "生意还在增长"})

    got = store.get_session(s["id"])
    assert [t["role"] for t in got["turns"]] == ["user", "assistant"]
    assert got["turns"][1]["brief"]["one_liner"] == "生意还在增长"


def test_title_comes_from_first_user_turn(store) -> None:
    s = store.new_session()
    store.add_turn(s["id"], "user", "今天科技股跌这么多，到底是发生什么了？能具体说说吗")
    store.add_turn(s["id"], "user", "第二个问题不该改标题")
    title = store.get_session(s["id"])["title"]
    assert title.startswith("今天科技股跌这么多")
    assert title.endswith("…") and len(title) == store.TITLE_CHARS + 1


def test_turn_on_unknown_session_returns_none(store) -> None:
    assert store.add_turn("s_not_exist", "user", "hi") is None
    assert store.get_session("s_not_exist") is None


def test_ensure_session_creates_missing(store) -> None:
    created = store.ensure_session("s_client_side_id")
    assert created["id"] == "s_client_side_id"
    again = store.ensure_session("s_client_side_id")
    assert again["id"] == created["id"]


def test_list_sessions_newest_first(store, monkeypatch: pytest.MonkeyPatch) -> None:
    stamps = iter(["2026-12-01T10:00:00+08:00", "2026-12-02T10:00:00+08:00",
                   "2026-12-03T10:00:00+08:00", "2026-12-04T10:00:00+08:00"])
    monkeypatch.setattr(store, "now", lambda: next(stamps))
    a = store.new_session("A")
    b = store.new_session("B")
    store.add_turn(a["id"], "user", "把 A 顶上来")
    assert [r["id"] for r in store.list_sessions()] == [a["id"], b["id"]]


def test_delete_session_cascades_turns(store) -> None:
    s = store.new_session()
    store.add_turn(s["id"], "user", "你好")
    assert store.delete_session(s["id"]) is True
    assert store.get_session(s["id"]) is None
    with store._conn() as c:
        assert c.execute("SELECT count(*) FROM turns").fetchone()[0] == 0


def test_clear_all(store) -> None:
    store.new_session()
    store.clear_all()
    assert store.list_sessions() == []


def test_two_sessions_are_isolated(store) -> None:
    a, b = store.new_session(), store.new_session()
    store.add_turn(a["id"], "user", "会话 A 的问题")
    store.add_turn(b["id"], "user", "会话 B 的问题")
    assert [t["text"] for t in store.get_session(a["id"])["turns"]] == ["会话 A 的问题"]
    assert [t["text"] for t in store.get_session(b["id"])["turns"]] == ["会话 B 的问题"]


def test_no_user_assets_stored_by_design(store) -> None:
    """合规：落盘字段只有问题/回答/时间戳，没有资产字段。"""
    s = store.new_session()
    store.add_turn(s["id"], "user", "我有 10 万该怎么分配？")
    row = store.get_session(s["id"])["turns"][0]
    assert set(row) == {"role", "text", "created_at", "brief"}


# ── 合规：金额与持仓必须先脱敏再落盘 ──────────────────
def test_amount_is_redacted_before_storage(store) -> None:
    """用户说「我有 10 万」时，库里不能留下这个数字（红线：不存资产信息）。"""
    s = store.new_session()
    store.add_turn(s["id"], "user", "我有 10 万，该怎么分配？")
    text = store.get_session(s["id"])["turns"][0]["text"]
    assert "10" not in text and "万" not in text
    assert store.REDACTED in text


def test_holdings_are_redacted(store) -> None:
    s = store.new_session()
    store.add_turn(s["id"], "user", "我手里有 500 股茅台，成本 1600 元")
    text = store.get_session(s["id"])["turns"][0]["text"]
    for leaked in ("500", "1600", "股", "元"):
        assert leaked not in text


def test_title_is_redacted_too(store) -> None:
    """标题是从用户原话截的，也必须脱敏，否则照样泄露。"""
    s = store.new_session()
    store.add_turn(s["id"], "user", "我有 1000 万想配置一下")
    assert "1000" not in store.get_session(s["id"])["title"]


def test_redact_keeps_stock_code_and_date(store) -> None:
    """股票代码、日期、百分比不能被误伤。"""
    s = store.new_session()
    q = "600519 在 2026 年 12 月的回撤是多少？"
    store.add_turn(s["id"], "user", q)
    assert store.get_session(s["id"])["turns"][0]["text"] == q


def test_assistant_text_not_redacted(store) -> None:
    """回答里的行情数字是公开数据，不该被抹掉。"""
    s = store.new_session()
    store.add_turn(s["id"], "assistant", "营收 1231 亿元，同比增长 12%")
    assert "1231 亿元" in store.get_session(s["id"])["turns"][0]["text"]
