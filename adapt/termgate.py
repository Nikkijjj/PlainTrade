"""术语门控：检测行话 -> 挂解释卡 -> 复检 -> （可选）改写。

设计边界（R-07 / D-08）
----------------------
* **检测与标注是必须的**：改写不掉的术语要保留并挂解释卡，不许为了"通俗"把词删掉。
* **改写是可选增强**：`enforce(..., rewriter=None)` 默认原样返回。每请求多一次
  LLM 调用会同时推高延迟、成本与失败面，而术语卡本身已经满足"小白能看懂"。
  要开启时把 rewriter 传进来（签名 `(text, hits) -> str`），仍然是纯函数。

纯函数约束：不查库、不发网络、不读别的模块状态；词表来自 config/jargon.json。
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Callable, Iterable, Sequence

from config.paths import resource_dir

TERMS_FILE = "config/jargon.json"

Rewriter = Callable[[str, list[dict]], str]


@lru_cache(maxsize=1)
def load_terms() -> tuple[dict, ...]:
    """读词表，返回不可变元组（缓存住，避免每次 detect 都读盘 / 被调用方改坏）。"""
    path = resource_dir() / TERMS_FILE
    raw = json.loads(path.read_text(encoding="utf-8"))
    return tuple(raw.get("terms", ()))


def clear_cache() -> None:
    """改了 jargon.json 之后调用（测试里用）。"""
    load_terms.cache_clear()


def _surfaces(terms: Iterable[dict]) -> list[tuple[str, dict]]:
    """展开 term + aliases，去重并按长度降序 —— 保证「总市值」优先于「市值」。"""
    out: list[tuple[str, dict]] = []
    seen: set[str] = set()
    for entry in terms:
        for surface in (entry.get("term", ""), *entry.get("aliases", ())):
            surface = (surface or "").strip()
            if surface and surface not in seen:
                seen.add(surface)
                out.append((surface, entry))
    out.sort(key=lambda item: len(item[0]), reverse=True)
    return out


def _pattern(surface: str) -> str:
    """中文直接匹配；英文/带符号的缩写要求两侧不是字母数字（避免 PE 命中 OPEN）。"""
    if surface.isascii():
        return rf"(?<![A-Za-z0-9]){re.escape(surface)}(?![A-Za-z0-9])"
    return re.escape(surface)


def detect(text: str, terms: Sequence[dict] | None = None) -> list[dict]:
    """返回命中的术语，按出现位置升序。

    每项：`{id, term, matched, start, end, plain, analogy}`
    * `term`    正名（词表里的 term），用于归类
    * `matched` 文本里真实出现的写法（可能是别名），前端按它加下划线
    * `start/end` 用 `text[start:end] == matched`，方便前端/测试定位
    重叠时**长词优先**（总市值 > 市值），被覆盖的短词不再单独上报。
    """
    if not text:
        return []
    table = list(load_terms() if terms is None else terms)
    taken = [False] * len(text)
    hits: list[dict] = []
    for surface, entry in _surfaces(table):
        for m in re.finditer(_pattern(surface), text):
            start, end = m.span()
            if start >= end or any(taken[start:end]):
                continue
            for i in range(start, end):
                taken[i] = True
            hits.append({
                "id": entry.get("term", surface),
                "term": entry.get("term", surface),
                "matched": surface,
                "start": start,
                "end": end,
                "plain": entry.get("plain", ""),
                "analogy": entry.get("analogy", ""),
            })
    hits.sort(key=lambda h: h["start"])
    return hits


def unexplained(text: str, terms: Sequence[dict] | None = None) -> int:
    """未解释术语个数 —— eval 的 `unexplained_jargon_rate` 直接用这个计数。"""
    return len(detect(text, terms))


def enforce(text: str, max_rounds: int = 3,
            rewriter: Rewriter | None = None) -> tuple[str, int]:
    """检测→改写→复检，最多 `max_rounds` 轮。

    返回 `(改后文本, 实际轮数)`。`rewriter=None` 时不改写（返回原文, 0 轮）——
    调用方负责把 `detect()` 的结果挂成 glossary，这也是默认交付形态。
    改写结果为空或与上一轮相同即停止，避免死循环。
    """
    if rewriter is None or max_rounds <= 0 or not text:
        return text, 0
    rounds = 0
    while rounds < max_rounds:
        hits = detect(text)
        if not hits:
            break
        candidate = rewriter(text, hits)
        rounds += 1
        if not isinstance(candidate, str) or not candidate.strip() or candidate == text:
            break
        text = candidate
    return text, rounds
