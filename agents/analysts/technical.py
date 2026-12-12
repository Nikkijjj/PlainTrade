"""技术分析师：只描述，不给操作点位。指标通过工具按需拉取（代码算好）。"""
from __future__ import annotations

from pydantic import BaseModel

from agents.base import BaseAgent, BoundTool
from contracts.argdoc import Claim


class _Payload(BaseModel):
    claims: list[Claim] = []


class TechnicalAnalyst(BaseAgent):
    name = "technical_analyst"
    prompt_name = "analyst_technical"
    schema = _Payload

    def build_vars(self, ctx: dict) -> dict:
        return {"code": ctx.get("code", ""), "as_of": ctx["as_of"]}

    def tools(self, ctx: dict) -> list[BoundTool]:
        from pipeline.research import indicators
        code = ctx.get("code")
        as_of = ctx["as_of"]
        return [BoundTool(
            name="get_indicators",
            description="取代码算好的技术指标（MA20 / 20日涨幅 / 近一年最大回撤），不含未来（股票代码与决策日已固定）",
            params_schema={"type": "object", "properties": {}, "required": []},
            returns="dict{date, close, ma20, ret_20d_pct, max_drawdown_1y_pct}",
            fn=lambda: indicators(code, as_of),
        )]

    def parse(self, payload, ctx: dict) -> list[Claim]:
        return list(payload.claims)
