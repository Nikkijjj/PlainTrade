"""公告分析师：只输出可验证事实，每条必须挂 evidence_id。公告通过工具按需拉取。"""
from __future__ import annotations

from pydantic import BaseModel

from agents.base import BaseAgent, BoundTool
from contracts.argdoc import Claim, Evidence
from data import db


def _docs_to_evidence(docs: list[dict]) -> list[Evidence]:
    from data.text import announcement_snippet
    return [Evidence(id=d["art_code"], source=d["title"], doc_type="announcement",
                     publish_time=d["publish_time"],
                     quote=announcement_snippet(d.get("content"), d["title"]),
                     url=d.get("url", "") or "") for d in docs]


class _Payload(BaseModel):
    claims: list[Claim] = []


class DisclosureAnalyst(BaseAgent):
    name = "disclosure_analyst"
    prompt_name = "analyst_disclosure"
    schema = _Payload

    def build_vars(self, ctx: dict) -> dict:
        return {"code": ctx.get("code", ""), "as_of": ctx["as_of"]}

    def tools(self, ctx: dict) -> list[BoundTool]:
        code = ctx.get("code")
        as_of = ctx["as_of"]
        return [BoundTool(
            name="get_announcements",
            description="取该股 as_of 之前近 60 天已披露的公告（含标题与正文片段；股票代码与决策日已固定）",
            params_schema={"type": "object", "properties": {}, "required": []},
            returns="list[{art_code, title, publish_time, content}]",
            fn=lambda: db.asof_docs(code, as_of, k=10),
            to_evidence=_docs_to_evidence,
        )]

    def parse(self, payload, ctx: dict) -> list[Claim]:
        return [c for c in payload.claims if c.type == "fact"]
