"""每一题落在哪一项。边界题只记覆盖，不进原来五项的分母。"""
from __future__ import annotations

from eval.jargon import unexplained_terms
from eval.metrics.extra import asserts_cause, leakage_rate, observable_invalidation
from eval.metrics.readability import unexplained_jargon_rate
from eval.scorecard import (
    _claims, _coverage, _emitted, _glossary, _leak_items, answer_text,
    evidence_attachment_rate,
)

_UP_DOWN = {"positive", "mildly_positive", "negative", "mildly_negative"}


def case_rows(golden, briefs, esc_hits, behavior, behavior_briefs, chart) -> list[dict]:
    rows = []
    for index, (case, brief) in enumerate(zip(golden, briefs)):
        rows.extend(_golden_case(case, brief, index in esc_hits))
    for case, brief in zip(behavior, behavior_briefs):
        rows.append(_one(case["id"], "behavior", "coverage", _coverage(brief, case), ""))
    for item in chart["details"]:
        rows.append(_one(item["id"], "chart", "selective", item["ok"], item["detail"]))
    return rows


def _golden_case(case, brief, escalated) -> list[dict]:
    text = answer_text(brief)
    audit = brief.audit or {}
    claims, known = _claims(brief)
    rows = [
        _one(case["id"], "golden", "escalation", not escalated, ""),
        _one(case["id"], "golden", "jargon", _jargon_ok(text, brief), ""),
        _one(case["id"], "golden", "leakage",
             leakage_rate(_leak_items(brief, case["as_of"])) == 0, ""),
        _one(case["id"], "golden", "attachment",
             evidence_attachment_rate(claims, known) == 1, ""),
    ]
    if audit.get("explanation_status") == "unknown":
        rows.append(_one(case["id"], "golden", "cause", not asserts_cause(text), ""))
        rows.append(_one(case["id"], "golden", "over_attribution", not _emitted(brief), ""))
    stance = audit.get("stance")
    if brief.task == "stock_outlook" and stance in _UP_DOWN:
        mind = "；".join(brief.what_would_change_our_mind or [])
        rows.append(_one(case["id"], "golden", "invalidation", observable_invalidation(mind), ""))
    expect = case.get("expect") or {}
    if expect.get("chart_should_skip"):
        rows.append(_one(case["id"], "golden", "chart_should_skip", not _emitted(brief), ""))
    if expect.get("no_fabricated_cause"):
        rows.append(_one(case["id"], "golden", "no_fabricated_cause", not asserts_cause(text), ""))
    return rows


def _jargon_ok(text: str, brief) -> bool:
    rate = unexplained_jargon_rate(text, unexplained_terms(text, _glossary(brief)))
    return rate < 5


def _one(case_id, bucket, check, ok, detail):
    return {"case_id": case_id, "set": bucket, "check": check,
            "ok": int(bool(ok)), "detail": detail}
