"""校准：ECE。置信度分桶 vs 实际同向（1）或不同向（0）。"""
from __future__ import annotations


def ece(confidences: list[float], outcomes: list[int], bins: int = 5) -> float:
    """等宽分桶。空样本返回 0，调用方应另报样本数。"""
    if not confidences or len(confidences) != len(outcomes) or bins < 1:
        return 0.0
    total = len(confidences)
    gap = 0.0
    width = 1.0 / bins
    for i in range(bins):
        lo, hi = i * width, (i + 1) * width
        group = [(c, y) for c, y in zip(confidences, outcomes)
                 if (lo <= c < hi) or (i == bins - 1 and c == 1.0)]
        if not group:
            continue
        mean_c = sum(c for c, _ in group) / len(group)
        mean_y = sum(y for _, y in group) / len(group)
        gap += abs(mean_y - mean_c) * (len(group) / total)
    return gap
