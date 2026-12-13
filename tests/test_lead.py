"""问句对上的事实放到第一条。假序列，不调模型。"""
from __future__ import annotations

from contracts.argdoc import ArgDoc, Claim, Evidence
from pipeline.lead import arrange, compare_sentence, rank_sentence
from pipeline.research import _focus_news


def _bars(dates: list[str], values: list[float]) -> list[dict]:
    return [{"date": day, "value": value} for day, value in zip(dates, values)]


def test_trend_question_leads_with_the_window() -> None:
    doc = ArgDoc(task="stock_outlook", code="600519", as_of="2026-12-13", claims=[
        Claim(id="ann", type="fact", text="每股现金红利25.60元", evidence=["AN1"]),
        Claim(id="window_ret", type="fact",
              text="600519：最近一个交易日（2026-12-11）上涨 1.08%",
              evidence=["window:600519"]),
    ])
    arrange(doc, "600519最近的走势", "600519", "2026-12-13")
    assert doc.claims[0].id == "window_ret"
    assert "红利" in doc.claims[1].text


def test_compare_sentence_and_it_leads(monkeypatch) -> None:
    subject = _bars(["2026-12-10", "2026-12-11"], [-1.0, 2.0])
    bench = _bars(["2026-12-10", "2026-12-11"], [100.0, 99.0])
    text = compare_sentence("白酒Ⅲ", subject, False, bench, "白酒行业和大盘比怎么样")
    assert text == ("白酒Ⅲ最近一个交易日（2026-12-11）上涨 2.00%，"
                    "上证指数同期下跌 1.00%，相对跑赢 3.00 个百分点。")
    monkeypatch.setattr("pipeline.lead.windows.load",
                        lambda *args, **kwargs: ("白酒Ⅲ", "window:BK1575", subject, False))
    monkeypatch.setattr("pipeline.lead.windows.benchmark", lambda as_of: bench)
    doc = ArgDoc(task="market_event", as_of="2026-12-13", claims=[
        Claim(id="ann", type="fact", text="每股现金红利25.60元", evidence=["AN1"]),
    ])
    arrange(doc, "白酒行业和大盘比怎么样", None, "2026-12-13")
    assert doc.claims[0].id == "compare_ret"
    assert "相对跑赢 3.00 个百分点" in doc.claims[0].text
    assert {item.id for item in doc.evidence} >= {"window:BK1575", "window:1.000001"}


def test_rank_sentence_sorts_gainers_first(monkeypatch) -> None:
    rows = [
        {"board_code": "BK1", "board_name": "银行", "pct_chg": -3.0, "date": "2026-12-11"},
        {"board_code": "BK2", "board_name": "白酒Ⅲ", "pct_chg": 1.5, "date": "2026-12-11"},
        {"board_code": "BK3", "board_name": "医药", "pct_chg": 2.2, "date": "2026-12-11"},
    ]
    text = rank_sentence(rows)
    assert text.startswith("截至 2026-12-11，涨幅靠前：医药")
    assert text.index("医药") < text.index("白酒Ⅲ") < text.index("银行")
    monkeypatch.setattr("pipeline.lead.db.board_pct_changes", lambda *args, **kwargs: rows)
    doc = ArgDoc(task="market_event", as_of="2026-12-13", claims=[
        Claim(id="idx", type="fact", text="上证指数下跌 0.65%", evidence=["index:1.000001"]),
    ])
    arrange(doc, "最近什么板块涨得最好", None, "2026-12-13")
    assert doc.claims[0].id == "board_rank"
    assert doc.claims[0].text == text


def test_empty_claims_use_index_evidence() -> None:
    doc = ArgDoc(task="market_event", as_of="2026-12-13", evidence=[
        Evidence(id="index:1.000001", source="上证指数", doc_type="market_data",
                 publish_time="2026-12-11", quote="close=3629.10, pct_chg=-0.65%"),
        Evidence(id="index:1.000688", source="科创50", doc_type="market_data",
                 publish_time="2026-12-11", quote="close=1347.97, pct_chg=-2.82%"),
    ])
    arrange(doc, "今天上证指数怎么样", None, "2026-12-13")
    assert doc.claims[0].text == "上证指数收报 3629.10 点，当日下跌 0.65%。"
    assert "科创50" not in doc.claims[0].text


def test_baijiu_news_ignores_the_word_wine() -> None:
    noise = [{"title": "地产老将转行卖果汁", "summary": "四川地产大亨抄底酒厂"}]
    assert _focus_news("最近白酒行业怎么样", noise) == []
    hit = [{"title": "贵州茅台分红公告", "summary": ""}]
    assert _focus_news("最近白酒行业怎么样", hit) == hit
