"""未解释行话：术语卡里有，或同一句里紧挨词表的通俗说法，才算已解释。"""
from __future__ import annotations

from adapt.termgate import detect

_STOPS = "。！？\n"


def _sentence(text: str, start: int, end: int) -> str:
    left = max((text.rfind(mark, 0, start) for mark in _STOPS), default=-1)
    right = len(text)
    for mark in _STOPS:
        found = text.find(mark, end)
        if found != -1:
            right = min(right, found)
    return text[left + 1:right]


def unexplained_terms(text: str, glossary_terms: set[str]) -> list[str]:
    """返回仍未解释的写法，每种写法只列一次，出现次数交给指标函数去数。"""
    found: list[str] = []
    for hit in detect(text or ""):
        name = hit["term"]
        matched = hit["matched"]
        if name in glossary_terms or matched in glossary_terms:
            continue
        plain = hit.get("plain") or ""
        if plain and plain in _sentence(text, hit["start"], hit["end"]):
            continue
        if matched not in found:
            found.append(matched)
    return found
