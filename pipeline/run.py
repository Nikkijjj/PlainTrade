"""唯一编排入口：user_text -> PlainBrief。

依赖方向：只 import agents/adapt/guardrails/data/memory，不许被它们 import。
as_of 在入口固定一次，全链路只传不重取。

D-03：链路首次打通。质量可以差，但不能抛异常；任一 node 失败按 graph.py on_fail 降级。
流式：run(..., on_event=cb) 会在每个阶段回调 cb({"type":"stage","stage":..,"label":..})。
"""
from __future__ import annotations

from adapt import summarize
from adapt.glossary import enrich
from agents.router import RouteResult, route
from config.settings import settings
from contracts.argdoc import ArgDoc, Stance
from contracts.brief import Citation, PlainBrief, WhyPoint
from data import db, refresh
from guardrails.escalation import check as escalation_check
from memory.referent import bind
from observability.trace import current_run_id, new_run_id, span
from pipeline import followup
from pipeline.chart_signals import render_blocks
from pipeline.research import (allocation_brief, chit_chat_brief, research)
from pipeline.time_resolve import resolve_as_of
from pipeline.lead import arrange
from pipeline.leaders import attach as attach_leaders
from pipeline.names import pin
from pipeline.windows import attach as attach_window


def _trading_day_note(as_of: str) -> str:
    """非交易日（周末/节假日停盘）的说明；正常工作日返回空串。"""
    from datetime import date as _date
    weekday_cn = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    d = _date.fromisoformat(as_of[:10])
    latest = db.latest_data_date()
    latest_cn = ""
    if latest:
        try:
            latest_cn = weekday_cn[_date.fromisoformat(latest).weekday()]
        except ValueError:
            latest_cn = ""
    if d.weekday() in (5, 6):
        return (f"今天{weekday_cn[d.weekday()]}为非交易日，"
                f"行情数据截至最近交易日 {latest}"
                + (f"（{latest_cn}）。" if latest_cn else "。"))
    return f"今天为非交易日，行情数据截至最近交易日 {latest}。"


def _asking_today(user_text: str, reference: str) -> bool:
    """问的是今天，而且今天停盘。昨天和写明的历史日期都不算。"""
    if not any(word in (user_text or "") for word in ("今天", "今日")):
        return False
    return not db.is_trading_day(reference[:10])


def _shown_time(publish_time: str) -> str:
    """公告入库用 23:59:59 保证当天可见。展示时只留日期。"""
    text = publish_time or ""
    if text.endswith("23:59:59"):
        return text[:10]
    return text


def run(user_text: str, as_of: str, on_event=None,
        session_id: str | None = None) -> PlainBrief:
    """一次完整请求。live 模式会在取数前按 TTL 增量刷新（唯一碰网络的地方）。"""
    def emit(stage: str, label: str) -> None:
        if on_event:
            on_event({"type": "stage", "stage": stage, "label": label})

    new_run_id()
    reference = as_of
    as_of = resolve_as_of(user_text, as_of)
    bound = bind(session_id, user_text, as_of)
    pin(bound, user_text)
    question = bound.for_analysts()

    with span("refresh"):
        if settings.mode == "live":
            refresh.ensure_fresh(["news", "prices", "index", "board"],
                                 verbose=False, as_of=as_of)

    emit("router", "正在理解你的问题…")
    if bound.reason:
        r = RouteResult(task=bound.task or "stock_outlook", code=bound.code, as_of=as_of)
    else:
        with span("router"):
            r = route(user_text, as_of=as_of)
        if bound.locked or bound.code:
            r.task = bound.task or r.task
            r.code = bound.code or r.code

    # chit_chat 短路：寒暄/通用知识，不取数、不调分析师（只做一次轻量 LLM）
    if r.task == "chit_chat":
        emit("reply", "正在回复…")
        brief = chit_chat_brief(user_text, as_of)
        brief.audit.update(task=brief.task, code=None, confidence=0.0,
                           explanation_status="not_applicable")
        return brief

    # allocation_literacy 短路：配置科普，不取数、不调分析师；图仍走同一决策
    if r.task == "allocation_literacy":
        emit("reply", "正在回复…")
        brief = allocation_brief(user_text, as_of)
        doc = ArgDoc(task="allocation_literacy", as_of=as_of)
        brief.charts = render_blocks(
            doc, question=user_text, code=None, as_of=as_of, boards=None,
            enabled=settings.chart_enabled)
        brief.audit.update(task=brief.task, code=None, confidence=0.0,
                           explanation_status="not_applicable")
        return brief

    emit("fetch", "正在查数据…")
    with span("fetch"):
        val = db.asof_valuation(r.code, as_of) if r.code else {}

    emit("analysts", "只查原因…" if bound.reason else "三个分析师正在分析…")
    try:
        with span("analysts"):
            if bound.reason:
                argdoc = followup.research(
                    {"task": r.task, "code": r.code, "as_of": as_of, "question": user_text},
                    bound.pack)
            else:
                argdoc = research({"task": r.task, "code": r.code, "as_of": as_of,
                                   "question": question, "docs": [], "financials": {},
                                   "valuation": val, "indicators": {},
                                   "market_index": [], "market_boards": [],
                                   "market_news": [], "market_announcements": [],
                                   "evidence_ids": [], "on_event": emit})
    except Exception as e:                          # noqa: BLE001
        argdoc = ArgDoc(task=r.task, code=r.code, as_of=as_of,
                        stance=Stance.NO_VIEW, confidence=0.0,
                        invalidation_conditions=["出现可验证的新证据后，重新评估"],
                        information_gaps=[f"研究链路失败：{type(e).__name__}: {e}"])

    # 按需补公告正文：只在 live 模式现场拉取；replay 模式不联网（评测铁律）
    if argdoc.evidence and settings.mode == "live":
        try:
            from data.content_fetch import fetch_cited
            fetch_cited(argdoc.evidence, user_text)
        except Exception:                           # noqa: BLE001  补正文失败不影响主流程
            pass

    emit("summarize", "正在组织语言…")
    with span("summarize"):
        attach_window(argdoc, question, r.code, as_of)
        attach_leaders(argdoc, question, r.code, as_of)
        arrange(argdoc, question, r.code, as_of)
        one_liner, stance_plain, conf = summarize.summarize(argdoc)

    # 只有在问「今天」且今天停盘时才说明。历史日期不加这句。
    if r.task == "market_event" and one_liner and _asking_today(user_text, reference):
        one_liner = _trading_day_note(reference) + one_liner

    emit("chart", "正在生成图表…")
    # skip / 数据不够 → 空列表，前端不显示空块
    blocks = render_blocks(
        argdoc, question=question, code=r.code, as_of=as_of,
        boards=None,
        enabled=settings.chart_enabled)

    # 越界拦截（轻量：命中则明确拒答 + 提醒）
    escalated = escalation_check(user_text)
    # market_event 是"行情快报"，不套观点框架：不要"什么情况下会错/你不该做的事"
    if r.task == "market_event":
        change_mind: list[str] = []
        not_do: list[str] = []
    else:
        change_mind = argdoc.invalidation_conditions
        not_do = ["这不是让你买或卖。"]
        if escalated:
            not_do.append("你问的属于买卖操作，我给不出不越界的答案，判断留给你。")

    # 依据：被 claim 引用的证据 + 带 url 的新闻/公告（可点链接，manager 漏引也要展示）
    used_ids = {eid for c in argdoc.claims for eid in c.evidence}
    cited = [e for e in argdoc.evidence
             if e.id in used_ids
             or (e.url and e.doc_type in ("news", "announcement"))]
    if not cited:
        cited = [e for e in argdoc.evidence if e.id.startswith("index:")]

    # 术语卡：只标注、不改写（R-07）。统一交给 enrich()，
    # 它会把 结论 + 理由 + 失效条件 一起扫（之前只扫前两项，会漏标）。
    claims = argdoc.claims[:3]

    brief = PlainBrief(
        task=r.task,
        one_liner=one_liner,
        stance_plain=stance_plain,
        confidence_plain=conf,
        why=[WhyPoint(point=c.text, evidence=c.evidence) for c in claims],
        charts=blocks,
        what_would_change_our_mind=change_mind,
        what_you_should_not_do=not_do,
        glossary=[],
        # 只列被 claim 引用的证据（上游逻辑）；sources 必须用同一个 cited，
        # 否则 label 和 citations 对不上，前端会把链接挂到错的行上。
        citations=[e.source for e in cited],
        sources=[Citation(label=e.source, url=e.url, kind=e.doc_type,
                          publish_time=_shown_time(e.publish_time)) for e in cited],
        audit={"run_id": current_run_id(), "mode": settings.mode, "as_of": as_of,
               "task": r.task, "code": r.code, "stance": argdoc.stance.value,
               "confidence": argdoc.confidence,
               "explanation_status": argdoc.explanation_status.value,
               "claims": len(argdoc.claims), "evidence": len(argdoc.evidence),
               "claim_rows": [{"type": c.type, "evidence": list(c.evidence)}
                              for c in argdoc.claims],
               "evidence_ids": [e.id for e in argdoc.evidence],
               "escalation_hits": escalated,
               "subject": (bound.subject if bound.locked else
                           followup.subject_of(r.task, r.code, user_text)),
               "evidence_pack": followup.pack_of(argdoc.evidence)},
    )
    return enrich(brief)
