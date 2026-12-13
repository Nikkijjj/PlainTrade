"""「最近」补近 7 个和近 30 个交易日涨跌。用假收盘，不调模型。"""
from __future__ import annotations

from contracts.argdoc import ArgDoc, Claim
from pipeline.windows import attach, clip, describe, load, wants, wants_week


def _bars(dates: list[str], values: list[float]) -> list[dict]:
    return [{"date": day, "value": value} for day, value in zip(dates, values)]


def test_eight_bars_give_seven_day_return() -> None:
    dates = [f"2024-12-{i:02d}" for i in range(1, 9)]
    text = describe("上证指数", _bars(dates, [100] * 7 + [110]), price=True)
    assert "近 7 个交易日（2024-12-01 至 2024-12-08）上涨 10.00%" in text
    assert "最近一个交易日（2024-12-08）上涨 10.00%" in text
    assert "近 30" not in text


def test_thirty_one_bars_give_thirty_day_return() -> None:
    dates = [f"2024-11-{i:02d}" for i in range(1, 31)] + ["2024-12-01"]
    values = [80] + [100] * 29 + [110]
    text = describe("上证指数", _bars(dates, values), price=True)
    assert "近 30 个交易日（2024-11-01 至 2024-12-01）上涨 37.50%" in text
    assert "近 7 个交易日（2024-11-24 至 2024-12-01）上涨 10.00%" in text


def test_without_recent_word_adds_nothing() -> None:
    doc = ArgDoc(task="market_event", as_of="2025-01-04")
    attach(doc, "今天大盘怎么样", None, "2025-01-04")
    attach(doc, "为什么一直跌", None, "2025-01-04")
    assert doc.claims == []
    assert doc.evidence == []
    assert wants("最近怎么样")
    assert wants("这周科技股涨势如何")
    assert wants_week("本周怎么样")
    assert not wants("今天")
    assert not wants("一直")
    assert not wants_week("最近怎么样")


class _Col:
    def __init__(self, values: list) -> None:
        self._values = values

    def tolist(self) -> list:
        return list(self._values)


class _Frame:
    empty = False

    def __init__(self, dates: list[str], closes: list[float]) -> None:
        self._dates = _Col(dates)
        self._closes = _Col(closes)

    def __getitem__(self, key: str) -> _Col:
        return self._dates if key == "date" else self._closes


def test_replay_drops_the_decision_day(monkeypatch) -> None:
    dates = [f"2024-12-{i:02d}" for i in range(1, 9)] + ["2025-01-04"]
    closes = [100] * 8 + [200]
    monkeypatch.setattr("pipeline.windows.db.series",
                        lambda *args, **kwargs: _Frame(dates, closes))
    doc = ArgDoc(task="stock_outlook", code="600519", as_of="2025-01-04",
                 claims=[Claim(id="c0", type="fact", text="今天涨了", evidence=[])])
    attach(doc, "最近600519怎么样", "600519", "2025-01-04")
    assert doc.claims[0].text == "今天涨了"
    assert "2025-01-04" not in doc.claims[1].text
    assert "上涨 100.00%" not in doc.claims[1].text
    assert "持平" in doc.claims[1].text
    assert doc.evidence[-1].doc_type == "market_data"
    assert doc.evidence[-1].publish_time < "2025-01-04"
    assert clip(_bars(dates, closes), "2025-01-04")[-1]["date"] == "2024-12-08"


def test_week_sentence_leads_and_tech_uses_star50(monkeypatch) -> None:
    dates = ["2024-12-06", "2024-12-09", "2024-12-10", "2024-12-11", "2024-12-12", "2024-12-13"]
    text = describe("科创50", _bars(dates, [100, 100, 100, 100, 100, 110]), price=True, week=True)
    assert text.startswith("科创50：本周（2024-12-09 至 2024-12-13）上涨 10.00%")
    monkeypatch.setattr("pipeline.windows.db.index_series",
                        lambda *args, **kwargs: _Frame(["2024-12-12", "2024-12-13"], [10, 11]))
    label, eid, bars, price = load("market_event", None, "这周科技股涨势如何", "2024-12-14")
    assert (label, eid, price) == ("科创50", "window:1.000688", True)
    assert [bar["date"] for bar in bars] == ["2024-12-12", "2024-12-13"]
