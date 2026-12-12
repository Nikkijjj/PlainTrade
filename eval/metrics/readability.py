"""未解释行话率 = 未解释术语次数 / 字符数 × 100。目标 < 5%。"""
from __future__ import annotations


def unexplained_jargon_rate(text: str, jargon_terms: list[str]) -> float:
    """`jargon_terms` 是仍未解释的术语。每个在文中出现几次就计几次。"""
    if not text:
        return 0.0
    count = sum(text.count(term) for term in jargon_terms if term)
    return count / len(text) * 100
