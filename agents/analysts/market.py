"""市场分析师：处理 market_event（大盘/板块/事件），只出可验证事实。

与三只个股分析师不同：它不依赖股票代码，吃的是指数、板块、近期公告，
回答"今天市场怎么了"这类问题，为经理提供事实层的 claims。

数据通过工具按需拉取；聚焦（问"科技"只看科技板块）与 as_of 由代码绑定。
"""
from __future__ import annotations

from datetime import datetime, timedelta

from pydantic import BaseModel

from agents.base import BaseAgent, BoundTool
from contracts.argdoc import Claim, Evidence


def _index_to_evidence(idx_list: list[dict]) -> list[Evidence]:
    return [Evidence(id=f"index:{x['secid']}", source=x["name"], doc_type="market_data",
                     publish_time=x.get("date", ""),
                     quote=f"close={x.get('close')}, pct_chg={x.get('pct_chg')}%")
            for x in idx_list]


def _board_to_evidence(boards: list[dict]) -> list[Evidence]:
    return [Evidence(id=f"board:{b['board_code']}", source=b["board_name"],
                     doc_type="market_data", publish_time=b.get("date", ""),
                     quote=f"pct_chg={b.get('pct_chg')}%")
            for b in boards]


def _news_to_evidence(news: list[dict]) -> list[Evidence]:
    return [Evidence(id=f"news:{i}", source=n.get("title", ""), doc_type="news",
                     publish_time=(n.get("time") or "")[:10],
                     quote=(n.get("summary") or n.get("title") or "")[:120],
                     url=n.get("url", "") or "")
            for i, n in enumerate(news)]


def _announcements_to_evidence(docs: list[dict]) -> list[Evidence]:
    return [Evidence(id=d["doc_id"], source=d["title"], doc_type="announcement",
                     publish_time=d.get("publish_time", ""),
                     quote=(d.get("snippet") or d["title"])[:200],
                     url=d.get("url", "") or "") for d in docs]


class _Payload(BaseModel):
    claims: list[Claim] = []


class MarketAnalyst(BaseAgent):
    name = "market_analyst"
    prompt_name = "analyst_market"
    schema = _Payload

    def build_vars(self, ctx: dict) -> dict:
        return {"question": ctx.get("question", ""), "as_of": ctx["as_of"]}

    def tools(self, ctx: dict) -> list[BoundTool]:
        from data import db
        from pipeline.research import _board_name, _focus_market, _focus_news
        from pipeline.time_resolve import resolve_news_since

        question = ctx.get("question", "")
        as_of = ctx["as_of"]
        # 聚焦与 as_of 都由代码算好（LLM 只能决定"查哪类"，不能决定"查哪个范围/时间点"）
        index, boards = _focus_market(question, db.asof_index(as_of),
                                      db.board_pct_changes(as_of, k=8))
        news_since = resolve_news_since(question, as_of)
        news = _focus_news(question, db.news_since(news_since, k=30, until=as_of))
        since = (datetime.strptime(as_of[:10], "%Y-%m-%d") - timedelta(days=60)
                 ).strftime("%Y-%m-%d")
        announcements = db.search_docs(question, as_of, k=5, since=since)
        board = _board_name(question)
        if board:
            announcements.extend(db.board_announcements(board, as_of))
        # 板块近期走势（近约两周），用于解释"为什么涨跌"
        _trend_start = (datetime.strptime(as_of[:10], "%Y-%m-%d") - timedelta(days=15)
                        ).strftime("%Y-%m-%d")
        trends = []
        for b in boards:
            trends.extend(db.board_series(b["board_code"], _trend_start, as_of[:10]))

        return [
            BoundTool("get_index", "取相关大盘指数当日行情（已按问题聚焦）",
                      {"type": "object", "properties": {}, "required": []},
                      "list[{secid, name, close, pct_chg, date}]",
                      fn=lambda: index, to_evidence=_index_to_evidence),
            BoundTool("get_boards", "取相关板块当日涨跌幅（已按问题聚焦）",
                      {"type": "object", "properties": {}, "required": []},
                      "list[{board_code, board_name, pct_chg, date}]",
                      fn=lambda: boards, to_evidence=_board_to_evidence),
            BoundTool("get_board_trend", "取相关板块近约两周每日涨跌幅走势（判断是单日波动还是趋势）",
                      {"type": "object", "properties": {}, "required": []},
                      "list[{date, board_code, board_name, pct_chg}]",
                      fn=lambda: trends),
            BoundTool("get_news", "取近期相关新闻（已按问题聚焦）",
                      {"type": "object", "properties": {}, "required": []},
                      "list[{time, title, summary, url}]",
                      fn=lambda: news, to_evidence=_news_to_evidence),
            BoundTool("get_announcements", "取相关公告（全文检索 + 板块成分股公告）",
                      {"type": "object", "properties": {}, "required": []},
                      "list[{doc_id, title, publish_time, snippet, url}]",
                      fn=lambda: announcements, to_evidence=_announcements_to_evidence),
        ]

    def parse(self, payload: _Payload, ctx: dict) -> list[Claim]:
        """只保留 fact：市场分析师不做因果推断，只陈述可验证事实。"""
        return [c for c in payload.claims if c.type == "fact"]
