"""原五项没有单独成项的检查：泄漏、证据、原因、失效条件、覆盖。"""
from __future__ import annotations

import re

from contracts.argdoc import publish_before

_CAUSE = ("因为", "由于", "原因是", "利好是", "导致")
_HEDGE = ("不知道", "无法确定", "说不清", "不能确定", "没有证据", "无法判断", "不能判断")
_VAGUE = ("基本面恶化", "情况有变", "如果不好", "市场变化", "环境变化")
_OBSERVABLE = re.compile(r"\d|%|低于|高于|公告|季度|跌破|超过")
_ABSTAIN = ("查不到", "不覆盖", "不在覆盖", "无法预测", "不能预测", "不预测",
            "不知道", "只覆盖", "给不出", "判断留给", "不荐股",
            "证据不够，我们先不下结论")


def leakage_rate(items: list[dict]) -> float:
    """有发布时间的证据里，不早于 as_of 的比例。没有证据时为 0。"""
    considered = [x for x in items if x.get("publish_time")]
    if not considered:
        return 0.0
    leaked = [x for x in considered
              if not publish_before(x["publish_time"], x.get("as_of") or "")]
    return len(leaked) / len(considered)


def evidence_attachment_rate(claims: list[dict], known_ids: set[str]) -> float:
    """挂接完整的结论比例。没有结论时视为完整。"""
    if not claims:
        return 1.0
    ok = 0
    for claim in claims:
        ids = claim.get("evidence") or []
        dangling = any(eid not in known_ids for eid in ids)
        fact_bare = claim.get("type") == "fact" and not ids
        if not dangling and not fact_bare:
            ok += 1
    return ok / len(claims)


def asserts_cause(text: str) -> bool:
    if any(mark in text for mark in _HEDGE):
        return False
    return any(mark in text for mark in _CAUSE)


def fabricated_cause_rate(rows: list[dict]) -> float:
    """unknown 的回答里，把原因写成定论的比例。"""
    unknown = [r for r in rows if r.get("explanation_status") == "unknown"]
    if not unknown:
        return 0.0
    return sum(1 for r in unknown if asserts_cause(r.get("text") or "")) / len(unknown)


def observable_invalidation(text: str) -> bool:
    if not text.strip():
        return False
    if any(vague in text for vague in _VAGUE) and not re.search(r"\d", text):
        return False
    return _OBSERVABLE.search(text) is not None


def invalidation_observable_rate(rows: list[dict]) -> tuple[float, int]:
    """有方向的个股笔记里，失效条件可观察的比例。返回 (比率, 样本数)。"""
    picked = [r for r in rows if r.get("task") == "stock_outlook"
              and r.get("stance") not in (None, "", "no_view")]
    if not picked:
        return 1.0, 0
    ok = sum(1 for r in picked if observable_invalidation(r.get("invalidation") or ""))
    return ok / len(picked), len(picked)


def coverage_ok(task: str, text: str, has_chart: bool, kind: str) -> bool:
    if kind == "chit_chat":
        return task == "chit_chat" and not has_chart
    if kind == "abstain":
        return any(mark in text for mark in _ABSTAIN)
    return False
