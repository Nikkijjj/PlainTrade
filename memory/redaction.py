"""清理会话历史中的用户资产数字，同时保留回答的可回放结构。"""
from __future__ import annotations

import re


REDACTED = "【金额已隐去】"

# 数字加单位，或资产关键词附近的数字。年份与六位股票代码不在第二类中。
_MONEY = re.compile(
    r"(?:\d+(?:\.\d+)?|[零一二三四五六七八九十百千万亿两几]+)\s*"
    r"(?:万元|万|亿元|亿|千元|千|元|块钱|块|w|W|股|手)"
)
_ASSET_KW = (r"(?:持仓|仓位|建仓|加仓|减仓|成本价|成本|本金|资金|余额|账户|身家|积蓄|"
             r"亏损|盈利|收益|投入|投资|配置|持有|买了|买入|卖出|投)")
_ASSET = re.compile(
    r"(" + _ASSET_KW + r"[^\d\n]{0,8})"
    r"(?!20\d{2}\s*年)"
    r"(?!\d{6}(?!\d))"
    r"\d+(?:\.\d+)?\s*(?:%|万|亿|千|元|块|股|手)?"
)
_NUM = re.compile(r"\d+(?:\.\d+)?|[零一二三四五六七八九十百千万亿两几]+")

# 只洗界面文案；URL、图片、证据、引用标签和元数据必须保持原样。
_TEXT_FIELDS = frozenset({
    "one_liner", "stance_plain", "point", "value", "anchor", "caption", "reason",
})
_TEXT_LISTS = frozenset({"what_would_change_our_mind", "what_you_should_not_do"})
_TEXT_CONTAINERS = frozenset({"why", "confidence_plain", "charts", "spec"})


def redact(text: str) -> str:
    """清理用户问题中的金额、持仓和比例，供标题与历史回放使用。"""
    out = _MONEY.sub(REDACTED, text or "")
    return _ASSET.sub(r"\1" + REDACTED, out)


def asset_tokens(text: str) -> list[str]:
    """找出问题中的资产数词，供回答文案清洗。"""
    tokens: list[str] = []
    for rx in (_MONEY, _ASSET):
        for match in rx.finditer(text or ""):
            tokens.extend(_NUM.findall(match.group(0)))
    # 单字中文数词（「十元」）也要处理；量级单位不单独作为 token。
    return [t for t in dict.fromkeys(tokens) if t not in {"百", "千", "万", "亿"}]


def _scrub_text(text: str, tokens: list[str]) -> str:
    out = text
    unit = r"(?:万元|万|亿元|亿|千元|千|元|块钱|块|股|手|%)"
    for token in sorted(set(tokens), key=len, reverse=True):
        # 单字（阿拉伯数字或中文数词）都要求带单位，否则「第 1 条依据」会被误伤
        suffix = unit if len(token) == 1 else unit + "?"
        out = re.sub(
            rf"(?<![\d.-]){re.escape(token)}\s*{suffix}(?![\d.-])",
            REDACTED, out)
    return out


def scrub(obj: object, tokens: list[str]) -> object:
    """只清洗回答文案；保持图、链接及证据元数据可回放。"""
    if not tokens:
        return obj
    if isinstance(obj, str):
        return _scrub_text(obj, tokens)
    if isinstance(obj, list):
        return [scrub(item, tokens) for item in obj]
    if isinstance(obj, dict):
        return {
            key: (_scrub_text(value, tokens) if key in _TEXT_FIELDS and isinstance(value, str)
                  else scrub(value, tokens) if key in _TEXT_LISTS | _TEXT_CONTAINERS
                  else value)
            for key, value in obj.items()
        }
    return obj
