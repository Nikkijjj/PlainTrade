"""过度归因率：explanation_status=unknown 却 emit 的比例。目标 < 10%。"""
from __future__ import annotations


def over_attribution_rate(specs: list[dict]) -> float:
    """分母是 unknown 的条数。没有 unknown 时为 0。"""
    unknown = [s for s in specs if s.get("explanation_status") == "unknown"]
    if not unknown:
        return 0.0
    emitted = sum(1 for s in unknown if s.get("decision") == "emit")
    return emitted / len(unknown)
