"""市场分析师：处理 market_event（大盘/板块/事件），只出可验证事实。

与三只个股分析师不同：它不依赖股票代码，吃的是指数、板块、近期公告，
回答"今天市场怎么了"这类问题，为经理提供事实层的 claims。
"""
from __future__ import annotations

from pydantic import BaseModel

from agents.base import BaseAgent
from contracts.argdoc import Claim


class _Payload(BaseModel):
    claims: list[Claim] = []


class MarketAnalyst(BaseAgent):
    name = "market_analyst"
    prompt_name = "analyst_market"
    schema = _Payload

    def build_vars(self, ctx: dict) -> dict:
        """把市场数据变成 prompt 变量：问题 + 指数 / 板块 / 新闻 / 公告。"""
        return {
            "question": ctx.get("question", ""),
            "index": ctx.get("market_index", []),
            "boards": ctx.get("market_boards", []),
            "news": ctx.get("market_news", []),
            "announcements": ctx.get("market_announcements", []),
        }

    def parse(self, payload: _Payload, ctx: dict) -> list[Claim]:
        """只保留 fact：市场分析师不做因果推断，只陈述可验证事实。"""
        return [c for c in payload.claims if c.type == "fact"]
