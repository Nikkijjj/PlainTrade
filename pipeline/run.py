"""唯一编排入口：user_text -> PlainBrief。

依赖方向：只 import agents/adapt/guardrails/data，不许被它们 import。
as_of 在入口固定一次，全链路只传不重取。

D-03：链路首次打通。质量可以差，但不能抛异常；任一 node 失败按 graph.py on_fail 降级。
流式：run(..., on_event=cb) 会在每个阶段回调 cb({"type":"stage","stage":..,"label":..})。
"""
from __future__ import annotations

from datetime import datetime, timedelta

from adapt import summarize
from adapt.glossary import build as build_glossary
from agents.router import route
from config.settings import settings
from contracts.argdoc import ArgDoc, Stance
from contracts.brief import Citation, PlainBrief, WhyPoint
from data import db, refresh
from guardrails.escalation import check as escalation_check
from observability.trace import current_run_id, new_run_id, span
from pipeline.chart_signals import render_blocks
from pipeline.research import (allocation_brief, chit_chat_brief,
                               indicators, research, _board_name)
from pipeline.tasks import TASKS
from pipeline.time_resolve import resolve_as_of, resolve_news_since


def run(user_text: str, as_of: str, on_event=None) -> PlainBrief:
    """一次完整请求。live 模式会在取数前按 TTL 增量刷新（唯一碰网络的地方）。"""
    def emit(stage: str, label: str) -> None:
        if on_event:
            on_event({"type": "stage", "stage": stage, "label": label})

    new_run_id()
    emit("router", "正在理解你的问题…")

    # 解析用户话里的时间（"昨天/前天/X月X日"）→ 精确 as_of
    as_of = resolve_as_of(user_text, as_of)

    with span("refresh"):
        if settings.mode == "live":
            refresh.ensure_fresh(["news", "prices", "index", "board"],
                                 verbose=False, as_of=as_of)

    with span("router"):
        r = route(user_text, as_of=as_of)
    tpl = TASKS.get(r.task) or TASKS["stock_outlook"]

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
        docs = db.asof_docs(r.code, as_of, k=10) if (tpl.needs_docs and r.code) else []
        fin = (db.asof_financials(r.code, as_of)
               if (tpl.needs_financials and r.code) else {})
        val = db.asof_valuation(r.code, as_of) if r.code else {}
        ind = indicators(r.code, as_of) if r.code else {}
        # market_event：拉市场数据（指数 / 板块 / 新闻 / 公告），不依赖股票代码
        market_index = db.asof_index(as_of) if r.task == "market_event" else []
        market_boards = (db.board_pct_changes(as_of, k=8)
                         if r.task == "market_event" else [])
        _since = (datetime.strptime(as_of[:10], "%Y-%m-%d") - timedelta(days=60)
                  ).strftime("%Y-%m-%d") if r.task == "market_event" else None
        # 新闻查询窗口：跟着用户的时间表达走（今天→3天 / 最近→14天）
        _news_since = (resolve_news_since(user_text, as_of)
                       if r.task == "market_event" else None)
        market_news = (db.news_since(_news_since, k=30)
                       if r.task == "market_event" else [])
        market_announcements = (db.search_docs(user_text, as_of, k=5, since=_since)
                                if r.task == "market_event" else [])
        # 板块问题：额外搜该板块成分股的近期公告，解释"为什么涨跌"
        _board = _board_name(user_text) if r.task == "market_event" else None
        if _board:
            market_announcements.extend(db.board_announcements(_board, as_of))

    # evidence_ids：分析师可引用的全部证据（个股公告 + 市场数据）
    evidence_ids = [d["art_code"] for d in docs]
    if r.task == "market_event":
        evidence_ids += [f"index:{x['secid']}" for x in market_index]
        evidence_ids += [f"board:{b['board_code']}" for b in market_boards]
        evidence_ids += [f"news:{i}" for i in range(len(market_news))]
        evidence_ids += [d["doc_id"] for d in market_announcements]

    # analysts（skip on fail）→ debate（skip）→ manager（no_view 兜底）
    emit("analysts", "三个分析师正在分析…")
    try:
        with span("analysts"):
            argdoc = research({"task": r.task, "code": r.code, "as_of": as_of,
                               "question": user_text,
                               "docs": docs, "financials": fin, "valuation": val,
                               "indicators": ind,
                               "market_index": market_index,
                               "market_boards": market_boards,
                               "market_news": market_news,
                               "market_announcements": market_announcements,
                               "evidence_ids": evidence_ids,
                               "on_event": emit})
    except Exception as e:                          # noqa: BLE001
        argdoc = ArgDoc(task=r.task, code=r.code, as_of=as_of,
                        stance=Stance.NO_VIEW, confidence=0.0,
                        invalidation_conditions=["出现可验证的新证据后，重新评估"],
                        information_gaps=[f"研究链路失败：{type(e).__name__}: {e}"])

    # 按需补公告正文：被引用的公告若无原文，现场拉取并记录触发原因（最多 3 篇）
    if argdoc.evidence:
        try:
            from data.content_fetch import fetch_cited
            fetch_cited(argdoc.evidence, user_text)
        except Exception:                           # noqa: BLE001  补正文失败不影响主流程
            pass

    emit("summarize", "正在组织语言…")
    with span("summarize"):
        one_liner, stance_plain, conf = summarize.summarize(argdoc)

    emit("chart", "正在生成图表…")
    # skip / 数据不够 → 空列表，前端不显示空块
    blocks = render_blocks(
        argdoc, question=user_text, code=r.code, as_of=as_of,
        boards=market_boards if r.task == "market_event" else None,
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

    # 依据：只列出被 claim 实际引用的证据；若都为空，退回只列指数（永远相关）
    used_ids = {eid for c in argdoc.claims for eid in c.evidence}
    if used_ids:
        cited = [e for e in argdoc.evidence if e.id in used_ids]
    else:
        cited = [e for e in argdoc.evidence if e.id.startswith("index:")]

    # 术语卡：只标注、不改写（R-07）。同一术语全篇只给一张卡，why 指到首个命中。
    claims = argdoc.claims[:3]
    glossary, first_ids = build_glossary([one_liner] + [c.text for c in claims])

    return PlainBrief(
        task=r.task,
        one_liner=one_liner,
        stance_plain=stance_plain,
        confidence_plain=conf,
        why=[WhyPoint(point=c.text, evidence=c.evidence, glossary_id=first_ids[i + 1])
             for i, c in enumerate(claims)],
        charts=blocks,
        what_would_change_our_mind=change_mind,
        what_you_should_not_do=not_do,
        glossary=glossary,
        # 只列被 claim 引用的证据（上游逻辑）；sources 必须用同一个 cited，
        # 否则 label 和 citations 对不上，前端会把链接挂到错的行上。
        citations=[e.source for e in cited],
        sources=[Citation(label=e.source, url=e.url, kind=e.doc_type,
                          publish_time=e.publish_time) for e in cited],
        audit={"run_id": current_run_id(), "mode": settings.mode, "as_of": as_of,
               "task": r.task, "code": r.code, "stance": argdoc.stance.value,
               "confidence": argdoc.confidence,
               "explanation_status": argdoc.explanation_status.value,
               "claims": len(argdoc.claims), "evidence": len(argdoc.evidence),
               "claim_rows": [{"type": c.type, "evidence": list(c.evidence)}
                              for c in argdoc.claims],
               "evidence_ids": [e.id for e in argdoc.evidence],
               "escalation_hits": escalated},
    )
