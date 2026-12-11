"""扭曲率 = distorted / 总判定数。没有判定时由成绩单写空，函数对空列表返回 0。"""
from __future__ import annotations


def distortion_rate(judgements: list[str]) -> float:
    if not judgements:
        return 0.0
    return sum(item == "distorted" for item in judgements) / len(judgements)
