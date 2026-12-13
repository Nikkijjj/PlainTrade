"""术语卡组装：把一段段文本里的行话，汇总成 PlainBrief.glossary。

为什么要单独一层
----------------
`detect()` 回答"这句话哪里是行话"，`build()` 回答"整篇回答要给用户几张卡"：

* 同一术语在同一篇回答里只出现一次（按首次出现顺序编号 g1、g2…，保证可复现）；
* 返回 `first_ids`，让调用方把 `why[].glossary_id` 指到该条的第一个术语；
* 不改动原文一个字 —— 改写会丢精确性，属于失真（R-07）。

纯函数：只吃文本，产出 contracts 对象。不读库、不读模型。
"""
from __future__ import annotations

from typing import Sequence

from adapt.termgate import detect
from contracts.brief import GlossaryTerm, PlainBrief


def build(texts: Sequence[str],
          terms: Sequence[dict] | None = None) -> tuple[list[GlossaryTerm], list[str | None]]:
    """返回 `(glossary, first_ids)`，`first_ids[i]` 对应 `texts[i]` 的首个术语 id。

    前端按 `term` 在文本里匹配加下划线，所以 `term` 存的是**实际出现的写法**
    （"PE" 就写 "PE"），`plain/analogy` 来自词表正名。
    """
    glossary: list[GlossaryTerm] = []
    id_by_surface: dict[str, str] = {}
    first_ids: list[str | None] = []

    for text in texts:
        first: str | None = None
        for hit in detect(text or "", terms):
            surface = hit["matched"]
            gid = id_by_surface.get(surface)
            if gid is None:
                gid = f"g{len(glossary) + 1}"
                id_by_surface[surface] = gid
                glossary.append(GlossaryTerm(id=gid, term=surface,
                                             plain=hit["plain"], analogy=hit["analogy"]))
            if first is None:
                first = gid
        first_ids.append(first)

    return glossary, first_ids


def enrich(brief: PlainBrief, terms: Sequence[dict] | None = None) -> PlainBrief:
    """给已有 PlainBrief 补术语卡：**结论 + 理由 + 失效条件 + 图表说明**都扫。

    为什么要有这一层：之前只有 run.py 对「结论 + 理由」建卡，
    「什么情况下我们会错」「图表 caption」里的术语、以及寒暄/配置科普两个短路分支全漏标。
    统一走这里，所有出口口径一致；已带 glossary_id 的 why 点不覆盖。
    """
    texts = ([brief.one_liner]
             + [w.point for w in brief.why]
             + list(brief.what_would_change_our_mind)
             + [c.spec.caption for c in brief.charts if c.spec.caption])
    cards, first_ids = build(texts, terms)
    if not cards:
        return brief
    why = [w.model_copy(update={"glossary_id": w.glossary_id or first_ids[1 + i]})
           for i, w in enumerate(brief.why)]
    return brief.model_copy(update={"glossary": cards, "why": why})
