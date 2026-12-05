"""D-23 依据可跳转：`sources` 契约 + 老字段 `citations` 向后兼容。

契约演进原则：**加字段，不改老字段**。`citations` 仍是 `list[str]`，
fixtures / api mock / legacy ui/blocks.py 一行都不用动。
"""
from __future__ import annotations

from contracts.brief import Citation, PlainBrief


def _brief(**kw: object) -> PlainBrief:
    base: dict = {"task": "stock_outlook", "one_liner": "x", "stance_plain": "y",
                  "confidence_plain": {"value": "v", "anchor": "a"}}
    base.update(kw)
    return PlainBrief(**base)


def test_sources_defaults_to_empty() -> None:
    """老代码构造 PlainBrief 不传 sources 也必须能过（向后兼容）。"""
    assert _brief().sources == []


def test_citations_is_still_plain_text() -> None:
    b = _brief(citations=["贵州茅台:2024年第三季度报告"])
    assert b.citations == ["贵州茅台:2024年第三季度报告"]


def test_sources_carry_url_and_kind() -> None:
    b = _brief(
        citations=["公告 A"],
        sources=[Citation(label="公告 A", url="https://data.eastmoney.com/x.html",
                          kind="announcement", publish_time="2024-10-26")],
    )
    assert b.sources[0].url.startswith("https://")
    assert b.sources[0].kind == "announcement"


def test_market_data_source_may_have_no_url() -> None:
    """自算估值/行情切片没有原文页 → url 为空，前端渲染成不可点。"""
    c = Citation(label="自算估值 · 2025-01-03", kind="market_data")
    assert c.url == ""


def test_label_aligns_with_citations() -> None:
    b = _brief(
        citations=["公告 A", "估值 B"],
        sources=[Citation(label="公告 A", url="https://a"), Citation(label="估值 B")],
    )
    assert [s.label for s in b.sources] == b.citations
