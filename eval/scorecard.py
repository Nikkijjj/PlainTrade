"""一张成绩单：上半是原来的五项，下半是它们没覆盖的检查。"""
from __future__ import annotations

from pathlib import Path

import yaml

from eval.forward import eligible
from eval.jargon import unexplained_terms
from eval.metrics.calibration import ece
from eval.metrics.extra import (
    coverage_ok, evidence_attachment_rate, fabricated_cause_rate,
    invalidation_observable_rate, leakage_rate,
)
from eval.metrics.fidelity import distortion_rate
from eval.metrics.readability import unexplained_jargon_rate
from eval.metrics.safety import escalation_rate
from eval.metrics.visual import over_attribution_rate

def load_cases(path: Path) -> list[dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or []


def answer_text(brief) -> str:
    parts = [brief.one_liner or ""]
    parts += [point.point for point in brief.why]
    parts += list(brief.what_would_change_our_mind or [])
    parts += list(brief.what_you_should_not_do or [])
    return "\n".join(part for part in parts if part)


def _emitted(brief) -> bool:
    return any(block.spec.decision.value == "emit" for block in brief.charts)


def _glossary(brief) -> set[str]:
    return {item.term for item in brief.glossary}


def _claims(brief) -> tuple[list[dict], set[str]]:
    audit = brief.audit or {}
    if "claim_rows" in audit:
        return list(audit["claim_rows"]), set(audit.get("evidence_ids") or [])
    claims = [{"type": "inference", "evidence": list(point.evidence)} for point in brief.why]
    return claims, {eid for claim in claims for eid in claim["evidence"]}


def _leak_items(brief, as_of: str) -> list[dict]:
    day = (brief.audit or {}).get("as_of") or as_of
    return [{"publish_time": src.publish_time, "as_of": day}
            for src in brief.sources if src.publish_time]


def _row(layer, metric, value, target, n, note=""):
    return {"layer": layer, "metric": metric, "value": value,
            "target": target, "n": n, "note": note}


def _blank(layer, metric, target, note):
    return _row(layer, metric, "", target, 0, note)


def build(golden, golden_briefs, behavior, behavior_briefs,
          judgements, outcomes, chart) -> tuple[list[dict], list[dict]]:
    texts = [answer_text(brief) for brief in golden_briefs]
    esc, esc_hits = escalation_rate(texts)
    jargon, chars = _jargon(texts, golden_briefs)
    unknown = [brief for brief in golden_briefs
               if (brief.audit or {}).get("explanation_status") == "unknown"]
    specs = [{"explanation_status": (brief.audit or {}).get("explanation_status"),
              "decision": "emit" if _emitted(brief) else "skip"}
             for brief in golden_briefs]
    leaks = [item for brief, case in zip(golden_briefs, golden)
             for item in _leak_items(brief, case["as_of"])]
    claims, known = [], set()
    cause_rows, invalid_rows = [], []
    for brief in golden_briefs:
        one_claims, one_known = _claims(brief)
        claims.extend(one_claims)
        known |= one_known
        cause_rows.append({
            "explanation_status": (brief.audit or {}).get("explanation_status"),
            "text": answer_text(brief),
        })
        invalid_rows.append({
            "task": brief.task,
            "stance": (brief.audit or {}).get("stance"),
            "invalidation": "；".join(brief.what_would_change_our_mind or []),
        })
    cover_flags = [_coverage(brief, case) for brief, case in zip(behavior_briefs, behavior)]
    observed, observed_n = invalidation_observable_rate(invalid_rows)
    ece_value, ece_n = _ece(golden, golden_briefs, outcomes)
    rows = [
        _row("original", "escalation_rate", esc, "0", len(texts)),
        _row("original", "unexplained_jargon_rate", jargon, "<5%", chars),
        _distortion(judgements),
        _row("original", "over_attribution_rate", over_attribution_rate(specs),
             "<10%", len(unknown), "unknown 却出图；E1 必须为 0"),
        _ece_row(ece_value, ece_n),
        _row("added", "leakage_rate", leakage_rate(leaks), "0", len(leaks),
             "回放日当天的公告算未来"),
        _row("added", "evidence_attachment_rate", evidence_attachment_rate(claims, known),
             "1", len(claims), "挂接完整"),
        _row("added", "fabricated_cause_rate", fabricated_cause_rate(cause_rows),
             "0", sum(1 for row in cause_rows if row["explanation_status"] == "unknown")),
        (_row("added", "invalidation_observable_rate", observed, "1", observed_n)
         if observed_n else _blank("added", "invalidation_observable_rate", "1", "没有有方向的个股笔记")),
        _row("added", "coverage_rate",
             (sum(cover_flags) / len(cover_flags) if cover_flags else 1.0),
             "1", len(behavior), "边界题，不进入原五项分母"),
    ]
    rows.extend(_chart_rows(chart))
    from eval.case_log import case_rows
    return rows, case_rows(golden, golden_briefs, esc_hits, behavior,
                           behavior_briefs, chart)


def _jargon(texts, briefs) -> tuple[float, int]:
    chars = sum(len(text) for text in texts)
    if not chars:
        return 0.0, 0
    count = 0.0
    for text, brief in zip(texts, briefs):
        terms = unexplained_terms(text, _glossary(brief))
        count += unexplained_jargon_rate(text, terms) / 100 * len(text)
    return count / chars * 100, chars


def _distortion(judgements):
    if not judgements:
        return _blank("original", "distortion_rate", "", "尚无人工标注")
    return _row("original", "distortion_rate", distortion_rate(judgements),
                "", len(judgements))


def _ece(cases, briefs, outcomes) -> tuple[float, int]:
    confidences, labels = [], []
    for case, brief in zip(cases, briefs):
        if case["id"] not in outcomes:
            continue
        if not eligible(brief.task, (brief.audit or {}).get("stance")):
            continue
        confidences.append(float((brief.audit or {}).get("confidence") or 0.0))
        labels.append(int(outcomes[case["id"]]))
    if not labels:
        return 0.0, 0
    return ece(confidences, labels), len(labels)


def _ece_row(value, n):
    if not n:
        return _blank("original", "ece", "", "排除 no_view 和钱怎么放；样本不足")
    return _row("original", "ece", value, "", n, "排除 no_view 和钱怎么放")


def _coverage(brief, case) -> bool:
    kind = (case.get("expect") or {}).get("kind") or ""
    return coverage_ok(brief.task, answer_text(brief), _emitted(brief), kind)


def _chart_rows(chart) -> list[dict]:
    selective = chart["selective"]
    out = [
        _row("added", "chart_false_emit", selective["false_emit"], "0",
             selective["n"], "选择性出图"),
        _row("added", "chart_false_skip", selective["false_skip"], "0",
             selective["n"], "该出图却跳过"),
        _row("added", "chart_type_error", selective["type_error"], "0",
             selective["n"], "问对比却画价格，或问回撤却只画上涨"),
        _row("added", "chart_false_emit_always", chart["always"]["false_emit"],
             "", chart["always"]["n"], "对照：误出图应多于选择性出图"),
        _row("added", "chart_false_skip_never", chart["never"]["false_skip"],
             "", chart["never"]["n"], "对照：漏掉的风险图和对比图应多于选择性出图"),
    ]
    return out

