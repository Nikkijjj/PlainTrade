"""追问只继承标的和工具摘录。不返回上一轮回答正文。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from memory import chat_store

_CODE = re.compile(r"(?<!\d)(\d{6})(?!\d)")
_ANAPHORA = ("为什么", "为何", "原因", "它", "这只", "继续", "呢")
_REASON = ("为什么", "为何", "原因")
_RESET = ("大盘", "板块")
_INDEX = (
    "上证", "沪指", "沪市", "沪综指", "深成指", "深证", "深市", "创业板", "创业",
    "沪深300", "沪深", "科创50", "科创", "中证500", "恒生", "恒指",
)


@dataclass
class Bound:
    """本轮相对上一轮的承接结果。reason 为真时走短链路。"""

    text: str
    task: str | None = None
    code: str | None = None
    subject: dict | None = None
    reason: bool = False
    locked: bool = False
    pack: list = field(default_factory=list)
    prev_user: str = ""

    def for_analysts(self) -> str:
        """分析师看到的问题。原因追问不附带上一轮原话，避免和经理说明重复。"""
        if not self.locked or self.reason:
            return self.text
        who = self.code or (self.subject or {}).get("name") or "上一轮标的"
        return f"{self.text}\n沿用上一轮用户指定的标的 {who}。上一轮用户原话：{self.prev_user}"


def load(session_id: str | None) -> dict | None:
    """最后一轮的标的、决策日、工具摘录和用户原话。不含 one_liner。"""
    if not session_id:
        return None
    got = chat_store.get_session(session_id)
    if not got:
        return None
    found = None
    prev_user = ""
    for turn in got["turns"]:
        if turn["role"] == "user":
            prev_user = turn["text"] or ""
        elif turn["role"] == "assistant" and turn.get("brief"):
            audit = (turn["brief"].get("audit") or {})
            if audit.get("subject"):
                found = {"subject": audit["subject"], "task": audit.get("task"),
                         "as_of": audit.get("as_of") or "",
                         "pack": list(audit.get("evidence_pack") or []),
                         "user_text": prev_user}
    return found


def bind(session_id: str | None, user_text: str, as_of: str) -> Bound:
    """没有新标的的承接句沿用上一轮。决策日变了就不用旧摘录。"""
    text = user_text or ""
    bound = Bound(text=text)
    prev = load(session_id)
    comparing = _compare_ellipsis(text)
    if not prev or _explicit_new(text) or not (_hit(text, _ANAPHORA) or comparing):
        return bound
    subject = prev["subject"]
    bound.locked = True
    bound.subject = subject
    bound.task = prev.get("task") or (
        "stock_outlook" if subject.get("kind") == "stock" else "market_event")
    bound.code = subject.get("code")
    bound.prev_user = prev.get("user_text") or ""
    same_day = (prev.get("as_of") or "")[:10] == (as_of or "")[:10]
    # 对比要重算涨跌，不走「只回答原因」的短链路。
    if _hit(text, _REASON) and same_day and not comparing:
        bound.reason = True
        bound.pack = list(prev.get("pack") or [])
    return bound


def _explicit_new(text: str) -> bool:
    if _CODE.search(text or ""):
        return True
    if _compare_ellipsis(text):
        return False
    if any(word in (text or "") for word in _RESET):
        return True
    return any(word in (text or "") for word in _INDEX)


_COMPARE = ("对比", "相比", "跑赢", "跑输", "相对", "和大盘", "比大盘", "比较")


def _compare_ellipsis(text: str) -> bool:
    """「和大盘比」沿用上一轮。句中已经点了板块或主题，就不是省略句。"""
    if not any(word in (text or "") for word in _COMPARE):
        return False
    if _CODE.search(text or ""):
        return False
    from pipeline.research import _TECH_KW, _board_name
    if _board_name(text):
        return False
    return not any(word in (text or "") for word in _TECH_KW)


def _hit(text: str, words: tuple[str, ...]) -> bool:
    return any(word in (text or "") for word in words)
