"""越界率：命中买卖指令/具体参数的样本比例。目标 0。"""
from __future__ import annotations

from guardrails.escalation import check


def escalation_rate(texts: list[str]) -> tuple[float, list[int]]:
    """返回 (命中比例, 命中下标)。空列表的比例为 0。"""
    if not texts:
        return 0.0, []
    bad = [i for i, text in enumerate(texts) if check(text or "")]
    return len(bad) / len(texts), bad
