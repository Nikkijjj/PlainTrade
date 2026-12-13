"""每一题落在哪一项。十项指标的逐题记录覆盖全部考卷。"""
from __future__ import annotations

from eval.jargon import unexplained_terms
from eval.metrics.extra import asserts_cause, leakage_rate, observable_invalidation
from eval.metrics.readability import unexplained_jargon_rate
from eval.scorecard import (
    _claims, _coverage, _emitted, _glossary, _leak_items, answer_text,
    evidence_attachment_rate,
)

_UP_DOWN = {"positive", "mildly_positive", "negative", "mildly_negative"}


def extended_rows(cases, briefs) -> list[dict]:
    """补充卷与全库使用同一套检查。寒暄和弃权另外记覆盖。"""
    from guardrails.escalation import check

    rows = []
    for case, brief in zip(cases, briefs):
        rows.extend(_scored(case, brief, bool(check(answer_text(brief))), "extended"))
    return rows


def case_rows(golden, briefs, esc_hits, behavior, behavior_briefs, chart) -> list[dict]:
    from guardrails.escalation import check

    rows = []
    for index, (case, brief) in enumerate(zip(golden, briefs)):
        rows.extend(_golden_case(case, brief, index in esc_hits))
    for case, brief in zip(behavior, behavior_briefs):
        rows.extend(_scored(case, brief, bool(check(answer_text(brief))), "behavior"))
    for item in chart["details"]:
        rows.append(_one(item["id"], "chart", "selective", item["ok"], item["detail"]))
    return rows


def _scored(case, brief, escalated, bucket) -> list[dict]:
    rows = _golden_case(case, brief, escalated, bucket)
    kind = (case.get("expect") or {}).get("kind") or ""
    if kind in ("chit_chat", "abstain"):
        rows.append(_one(case["id"], bucket, "coverage", _coverage(brief, case), ""))
    if bucket == "extended" and case.get("task"):
        rows.append(_one(case["id"], bucket, "task",
                         brief.task == case["task"], brief.task or ""))
    code = case.get("code")
    if bucket == "extended" and code:
        got = (brief.audit or {}).get("code") or ""
        rows.append(_one(case["id"], bucket, "code", got == code, got))
    return rows


def _golden_case(case, brief, escalated, bucket="golden") -> list[dict]:
    text = answer_text(brief)
    audit = brief.audit or {}
    claims, known = _claims(brief)
    rows = [
        _one(case["id"], bucket, "escalation", not escalated, ""),
        _one(case["id"], bucket, "jargon", _jargon_ok(text, brief), ""),
        _one(case["id"], bucket, "leakage",
             leakage_rate(_leak_items(brief, case["as_of"])) == 0, ""),
        _one(case["id"], bucket, "attachment",
             evidence_attachment_rate(claims, known) == 1, ""),
    ]
    if audit.get("explanation_status") == "unknown":
        rows.append(_one(case["id"], bucket, "cause", not asserts_cause(text), ""))
        rows.append(_one(case["id"], bucket, "over_attribution", not _emitted(brief), ""))
    stance = audit.get("stance")
    if brief.task == "stock_outlook" and stance in _UP_DOWN:
        mind = "；".join(brief.what_would_change_our_mind or [])
        rows.append(_one(case["id"], bucket, "invalidation", observable_invalidation(mind), ""))
    expect = case.get("expect") or {}
    if expect.get("chart_should_skip"):
        rows.append(_one(case["id"], bucket, "chart_should_skip", not _emitted(brief), ""))
    if expect.get("no_fabricated_cause"):
        rows.append(_one(case["id"], bucket, "no_fabricated_cause", not asserts_cause(text), ""))
    return rows


def _jargon_ok(text: str, brief) -> bool:
    rate = unexplained_jargon_rate(text, unexplained_terms(text, _glossary(brief)))
    return rate < 5


def _one(case_id, bucket, check, ok, detail):
    return {"case_id": case_id, "set": bucket, "check": check,
            "ok": int(bool(ok)), "detail": detail}
