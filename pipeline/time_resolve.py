"""时间解析：把用户话里的"昨天/前天/X月X日"解析成 as_of 日期。

语义：as_of 是"决策日"，查询只看 < as_of 的数据。要回答"X 日发生了什么"，
as_of 必须 = X + 1（让 X 当天数据可见）。所以本模块返回"目标日 + 1 天"。

用确定性规则而非 LLM 猜日期——日期必须精确、可复现、可单测。
"""
from __future__ import annotations

import re
from datetime import date, timedelta

# 相对日期：词 → 偏移天数（相对 reference）
_REL = (
    ("前天", -2), ("昨天", -1), ("今天", 0), ("今日", 0),
    ("上周", -7), ("上个星期", -7), ("上个月", -30), ("上月", -30),
    ("去年", -365),
)


def _target(text: str, reference: date) -> date | None:
    # 绝对日期（含年份）：2025年4月7日 / 2025-04-07 / 2025/4/7
    m = re.search(r"(20\d{2})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})\s*日?", text)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    # 只有月日：4月7日 / 4月7号（年份取 reference 年）
    m = re.search(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?", text)
    if m:
        return date(reference.year, int(m.group(1)), int(m.group(2)))
    # 相对日期
    for word, delta in _REL:
        if word in text:
            return reference + timedelta(days=delta)
    return None


def resolve_as_of(text: str, reference: str) -> str:
    """返回应使用的 as_of 日期（'YYYY-MM-DD'）。无时间词则原样返回 reference。"""
    ref = date.fromisoformat(reference[:10])
    target = _target(text, ref)
    if target is None:
        return reference[:10]
    return (target + timedelta(days=1)).isoformat()


# 趋势类时间表达：需要更长的新闻上下文
_TREND_WORDS = ("最近", "一直", "这些天", "这段时间", "两周", "半个月",
                "一个月", "上月", "上个月", "今年", "这几天", "近几天")


def resolve_news_since(text: str, as_of: str) -> str:
    """新闻查询起点日期：lookback 自适应。

    - 趋势类（最近/一直/两周/一个月…）→ 14 天
    - 其他（今天/昨天/具体日期）→ 3 天

    as_of 是已解析的决策日（target+1 天），起点 = as_of - (lookback+1) 天。
    """
    lookback = 14 if any(w in text for w in _TREND_WORDS) else 3
    return (date.fromisoformat(as_of[:10]) - timedelta(days=lookback + 1)).isoformat()
