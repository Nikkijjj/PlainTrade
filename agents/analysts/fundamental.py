"""基本面分析师：只做推断（type=inference）。财务数据通过工具按需拉取。"""
from __future__ import annotations

from pydantic import BaseModel

from agents.base import BaseAgent, BoundTool
from contracts.argdoc import Claim
from data import db


class _Payload(BaseModel):
    claims: list[Claim] = []


class FundamentalAnalyst(BaseAgent):
    name = "fundamental_analyst"
    prompt_name = "analyst_fundamental"
    schema = _Payload

    def build_vars(self, ctx: dict) -> dict:
        return {"code": ctx.get("code", ""), "as_of": ctx["as_of"]}

    def tools(self, ctx: dict) -> list[BoundTool]:
        code = ctx.get("code")
        as_of = ctx["as_of"]
        return [BoundTool(
            name="get_financials",
            description="取该股 as_of 之前已披露的最新一期财务指标（股票代码与决策日已固定）",
            params_schema={"type": "object", "properties": {}, "required": []},
            returns="dict[指标名, 值]，可能不全",
            fn=lambda: db.asof_financials(code, as_of),
        )]

    def parse(self, payload, ctx: dict) -> list[Claim]:
        return list(payload.claims)
