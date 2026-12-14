"""板块市值前 10。假快照，不联网。"""
from __future__ import annotations

from config.settings import settings
from contracts.argdoc import ArgDoc, Claim
from data import db, leaders
from data.sources.em_board import compact_name
from pipeline.leaders import attach, describe, match_news, select, target_boards


def _row(code: str, name: str, cap: float, *, board: str = "计算机设备",
         day: str = "2026-12-11", pct: float = 1.2) -> dict:
    return {"board_code": board, "code": code, "name": name, "snapshot_date": day,
            "close": 10.0, "pct_chg": pct, "market_cap": cap}


def test_top_ten_dedupes_and_drops_smaller_names() -> None:
    rows = [_row(f"{i:06d}", f"股票{i}", i * 10) for i in range(1, 13)]
    rows.append(_row("000011", "股票11", 5, board="电池"))
    picked = select(rows, "2026-12-12")
    assert [row["code"] for row in picked] == [f"{i:06d}" for i in range(12, 2, -1)]
    assert picked[0]["market_cap"] == 120
    assert [row["code"] for row in picked].count("000011") == 1


def test_snapshot_after_decision_day_is_hidden() -> None:
    rows = [_row("300750", "宁德时代", 100)]
    assert select(rows, "2025-01-04") == []
    assert select(rows, "2026-12-11") == []
    assert len(select(rows, "2026-12-11 16:00:00")) == 1


def test_news_matches_full_name_only() -> None:
    people = [_row("300750", "宁德时代", 100, pct=-1.5),
              _row("002415", "海康威视", 80, pct=0.4)]
    news = [{"title": "时代周刊刊发评论", "summary": "", "url": "http://no",
             "time": "2026-12-10"},
            {"title": "宁德时代签订大单", "summary": "供应", "url": "http://yes",
             "time": "2026-12-10"}]
    hits = match_news(people, news)
    assert [row["name"] for row, _item in hits] == ["宁德时代"]
    text = describe("科技相关板块", people, hits)
    assert "宁德时代 下跌 1.50%" in text
    assert "海康威视 上涨 0.40%" in text
    assert "宁德时代签订大单" in text
    assert "987654321" not in text
    spaced = describe("白酒Ⅲ", [_row("000858", "五 粮 液", 10, pct=-2.06)], [])
    assert "五粮液 下跌 2.06%" in spaced
    assert "五 粮 液" not in spaced
    assert compact_name("五 粮 液") == "五粮液"


def test_tech_merges_three_boards_and_a_named_board_stays_one() -> None:
    assert target_boards("科技板块怎么样") == ["计算机设备", "电池", "蓄电池及其他电池"]
    assert target_boards("银行最近怎么样") == ["银行"]
    assert target_boards("今天大盘怎么样") == []


def test_attach_puts_leaders_after_the_conclusion(monkeypatch) -> None:
    monkeypatch.setattr("pipeline.leaders.visible", lambda as_of, names: [
        _row("300750", "宁德时代", 987654321, pct=-1.5),
    ])
    monkeypatch.setattr("pipeline.leaders.db.news_since", lambda *args, **kwargs: [{
        "title": "宁德时代签订大单", "summary": "供应", "url": "http://yes",
        "time": "2026-12-10 09:00:00",
    }])
    doc = ArgDoc(task="market_event", as_of="2026-12-12",
                 claims=[Claim(id="c0", type="fact", text="今天跌了", evidence=[])])
    attach(doc, "科技怎么样", None, "2026-12-12")
    assert doc.claims[0].text == "今天跌了"
    assert "宁德时代 下跌 1.50%" in doc.claims[1].text
    assert "987654321" not in doc.claims[1].text
    assert any(item.doc_type == "news" and item.url == "http://yes" for item in doc.evidence)

    skipped = ArgDoc(task="market_event", as_of="2026-12-12")
    attach(skipped, "科技怎么样", "300750", "2026-12-12")
    assert skipped.claims == []
    plain = ArgDoc(task="market_event", as_of="2026-12-12")
    attach(plain, "今天大盘怎么样", None, "2026-12-12")
    assert plain.claims == []


def test_visible_query_hides_a_future_snapshot(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "db_path", tmp_path / "plantrade.db")
    with db.connect(readonly=False) as conn:
        conn.execute("CREATE TABLE boards (board_code TEXT, board_name TEXT, snapshot_date TEXT)")
        conn.execute("INSERT INTO boards VALUES ('BK1033','电池','2026-11-25')")
        conn.commit()
    leaders.replace_snapshot([_row("300750", "宁德时代", 100, board="BK1033")], "2026-12-11")
    assert leaders.visible("2025-01-04", ["电池"]) == []
    assert leaders.visible("2026-12-11", ["电池"]) == []
    assert leaders.visible("2026-12-12", ["电池"])[0]["name"] == "宁德时代"


def test_refresh_skips_a_current_snapshot(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "db_path", tmp_path / "plantrade.db")
    leaders.replace_snapshot([_row("600036", "招商银行", 50, board="BK1283")], "2026-12-11")
    monkeypatch.setattr(leaders.db, "latest_data_date", lambda: "2026-12-11")
    called: list = []
    monkeypatch.setattr(leaders, "fetch_board_leaders", lambda *args, **kwargs: called.append(1))
    assert leaders.refresh_if_stale(object()) == 0
    assert called == []
