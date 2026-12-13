"""原因追问：不重跑涨跌检索和辩论，只补尚未查过的公告或新闻。"""
from __future__ import annotations

from contracts.argdoc import Claim, Evidence
from contracts.message import AgentMessage
from pipeline.chart_signals import focus_from_question

_NOTE = "只回答原因。不要复述收盘价、涨跌幅和回撤。这些摘录是库里的原文，不是上一轮结论。"


def subject_of(task: str, code: str | None, question: str) -> dict | None:
    """本轮要记下来的标的。个股优先；否则指数、板块、科技主题。"""
    if code:
        return {"kind": "stock", "code": code}
    if task == "market_event":
        focus = focus_from_question(question)
        if focus:
            return {"kind": "index", "name": focus["name"], "secid": focus["secid"]}
        from pipeline.research import _TECH_KW, _board_name
        board = _board_name(question)
        if board:
            return {"kind": "board", "name": board}
        if any(word in (question or "") for word in _TECH_KW):
            return {"kind": "theme", "name": "科技"}
    return None


def pack_of(evidence) -> list[dict]:
    """工具摘录。不包含模型写成的结论。"""
    rows = []
    for item in evidence or []:
        rows.append({"id": item.id, "source": item.source, "doc_type": item.doc_type,
                     "publish_time": item.publish_time, "quote": (item.quote or "")[:200]})
    return rows


def selected(task: str, pack: list) -> list[str]:
    """原因追问要补的材料。技术分析和基本面不在其中。"""
    kinds = {row.get("doc_type") for row in pack or []}
    if task == "market_event":
        return [] if "news" in kinds else ["news"]
    return [] if "announcement" in kinds else ["disclosure"]


def research(ctx: dict, pack: list):
    """短链路：已有摘录直接交给经理；缺的公告或新闻才补一次。"""
    from agents.analysts.disclosure import DisclosureAnalyst
    from agents.manager import decide

    evidence = [_evidence(row) for row in pack or []]
    messages = []
    need = selected(ctx.get("task") or "", pack or [])
    if "disclosure" in need:
        msg = DisclosureAnalyst().run(ctx)
        messages.append(msg)
        evidence.extend(msg.evidence)
    elif "news" in need:
        fresh = _news(ctx)
        evidence.extend(fresh)
        messages.append(_facts(fresh, ctx))
    else:
        messages.append(_facts(evidence, ctx))
    return decide(task=ctx["task"], code=ctx.get("code"), as_of=ctx["as_of"],
                  messages=messages, debate_result=None, evidence=evidence, note=_NOTE)


def _evidence(row: dict) -> Evidence:
    return Evidence(id=row["id"], source=row.get("source") or "",
                    doc_type=row.get("doc_type") or "market_data",
                    publish_time=row.get("publish_time") or "",
                    quote=row.get("quote") or "")


def _facts(evidence: list[Evidence], ctx: dict) -> AgentMessage:
    """用摘录原文做 fact，不改写成结论。"""
    picked = [e for e in evidence if e.doc_type in ("announcement", "news")] or list(evidence)
    claims = [Claim(id=f"f{i}", type="fact", text=(e.quote or e.source)[:120],
                    evidence=[e.id]) for i, e in enumerate(picked[:6])]
    return AgentMessage(sender="followup", role="analyst", task=ctx["task"],
                        code=ctx.get("code"), as_of=ctx["as_of"], claims=claims,
                        evidence_used=[e.id for e in picked], evidence=picked)


def _news(ctx: dict) -> list[Evidence]:
    from data import db
    from pipeline.time_resolve import resolve_news_since

    since = resolve_news_since(ctx.get("question") or "", ctx["as_of"])
    rows = db.news_since(since, k=8, until=ctx["as_of"])
    out = []
    for i, row in enumerate(rows):
        out.append(Evidence(
            id=f"news:{i}", source=row.get("title") or "", doc_type="news",
            publish_time=(row.get("time") or "")[:10],
            quote=(row.get("summary") or row.get("title") or "")[:200],
            url=row.get("url") or ""))
    return out
