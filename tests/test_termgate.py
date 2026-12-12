"""D-08 术语门控：词表规模 / 检测准确性 / 改写循环 / 术语卡组装。

设计取舍见 adapt/termgate.py 顶部：默认**只标注不改写**，改写靠显式传入 rewriter。
"""
from __future__ import annotations

import pytest

from adapt import glossary as glossary_mod
from adapt.termgate import clear_cache, detect, enforce, load_terms
from guardrails.escalation import check as escalation_check


# ── 词表 ────────────────────────────────────────────
def test_jargon_table_has_enough_terms() -> None:
    assert len(load_terms()) >= 20, "D-08 要求 ≥20 个行话"


def test_every_term_is_detectable() -> None:
    for entry in load_terms():
        text = f"我们来聊聊{entry['term']}这件事"
        hits = detect(text)
        assert any(h["term"] == entry["term"] for h in hits), f"漏检：{entry['term']}"


def test_glossary_cards_contain_no_advice() -> None:
    """解释卡也是输出，一样受越界约束（R-07）。"""
    for entry in load_terms():
        assert escalation_check(entry.get("plain", "")) == []
        assert escalation_check(entry.get("analogy", "")) == []


# ── 检测 ────────────────────────────────────────────
def test_alias_maps_to_canonical_term() -> None:
    hits = detect("按 PE 22 倍算，不便宜")
    assert [h["term"] for h in hits] == ["市盈率"]
    assert hits[0]["matched"] == "PE"


def test_ascii_alias_needs_word_boundary() -> None:
    """OPEN 里的 PE 不是市盈率 —— ASCII 别名必须卡边界。"""
    assert detect("OPEN 是一个英文单词") == []


def test_positions_are_exact() -> None:
    text = "它的回撤到了 28%"
    hit = detect(text)[0]
    assert text[hit["start"]:hit["end"]] == hit["matched"] == "回撤"


def test_longest_match_wins() -> None:
    hits = detect("总市值 2 万亿")
    assert [h["term"] for h in hits] == ["总市值"], "短词不该重复上报"


def test_plain_text_has_no_hits() -> None:
    assert detect("这家公司去年卖得更多，最近慢了下来。") == []


def test_empty_text() -> None:
    assert detect("") == []


def test_custom_terms_override_table() -> None:
    custom = [{"term": "夏普比率", "plain": "每担一份风险换多少收益", "analogy": ""}]
    assert [h["term"] for h in detect("看夏普比率", terms=custom)] == ["夏普比率"]
    assert detect("看市盈率", terms=custom) == []


# ── 改写循环 ────────────────────────────────────────
def test_enforce_default_keeps_text() -> None:
    text = "市盈率偏高"
    assert enforce(text) == (text, 0)


def test_enforce_rewrites_until_clean() -> None:
    def rewriter(_text: str, _hits: list[dict]) -> str:
        return "价格不便宜"

    assert enforce("市盈率 22 倍，偏高", rewriter=rewriter) == ("价格不便宜", 1)


def test_enforce_stops_when_rewriter_makes_no_progress() -> None:
    """改不动就停，不许无限循环。"""
    def stuck(text: str, _hits: list[dict]) -> str:
        return text

    out, rounds = enforce("市盈率偏高", max_rounds=3, rewriter=stuck)
    assert out == "市盈率偏高" and rounds == 1


def test_enforce_respects_max_rounds() -> None:
    """两句话互相换，永远不干净 → 必须停在 3 轮。"""
    def flip(text: str, _hits: list[dict]) -> str:
        return "市盈率偏高" if "同比" in text else "同比下滑"

    out, rounds = enforce("同比下滑", max_rounds=3, rewriter=flip)
    assert rounds == 3 and out in ("同比下滑", "市盈率偏高")


def test_enforce_zero_rounds_does_not_call_rewriter() -> None:
    called: list[str] = []

    def rewriter(text: str, _hits: list[dict]) -> str:
        called.append(text)
        return "x"

    assert enforce("市盈率", max_rounds=0, rewriter=rewriter) == ("市盈率", 0)
    assert called == []


def test_enforce_clean_text_is_not_rewritten() -> None:
    called: list[str] = []
    out, rounds = enforce("天气不错", rewriter=lambda t, h: called.append(t) or "x")
    assert (out, rounds) == ("天气不错", 0) and called == []


# ── 术语卡组装 ──────────────────────────────────────
def test_build_glossary_dedups_and_numbers_in_order() -> None:
    cards, first_ids = glossary_mod.build(["市盈率 22 倍", "同比下滑，但市盈率仍高"])
    assert [c.term for c in cards] == ["市盈率", "同比"]
    assert [c.id for c in cards] == ["g1", "g2"]
    # first_ids 是"这句里首个术语"，第二句开头是同比 → g2
    assert first_ids == ["g1", "g2"]


def test_build_glossary_uses_surface_form() -> None:
    """文本里写的是 PE，卡片就标 PE —— 前端按字面匹配。"""
    cards, _ = glossary_mod.build(["PE 22 倍"])
    assert cards[0].term == "PE" and cards[0].plain


def test_build_glossary_empty_when_no_jargon() -> None:
    cards, first_ids = glossary_mod.build(["今天天气不错", "明天可能下雨"])
    assert cards == [] and first_ids == [None, None]


def test_build_glossary_cards_have_plain_and_analogy() -> None:
    cards, _ = glossary_mod.build(["回撤 28%"])
    assert cards[0].plain and cards[0].analogy


def test_clear_cache_allows_reload() -> None:
    clear_cache()
    assert len(load_terms()) >= 20


@pytest.mark.parametrize("text", ["市盈率", "PE", "回撤", "换手率", "同比", "估值"])
def test_d08_required_terms(text: str) -> None:
    """D-08 验收点名的几个行话必须检出。"""
    assert detect(text), f"未检出：{text}"


# ── enrich：补齐「失效条件」与短路分支 ────────────────
def _plain_brief(**kw):
    from contracts.brief import PlainBrief

    base = {"task": "stock_outlook", "one_liner": "生意还行", "stance_plain": "",
            "confidence_plain": {"value": "", "anchor": ""}}
    base.update(kw)
    return PlainBrief(**base)


def test_enrich_covers_invalidation_conditions() -> None:
    """「什么情况下我们会错」里的术语以前完全漏标，现在必须覆盖。"""
    b = _plain_brief(why=[{"point": "营收增速回落到 5%"}],
                     what_would_change_our_mind=["下季度营收增速掉到 5% 以下"])
    out = glossary_mod.enrich(b)
    assert {"营收", "增速"} <= {c.term for c in out.glossary}
    assert out.why[0].glossary_id


def test_enrich_scans_terms_only_in_invalidation() -> None:
    """只在失效条件里出现的术语，也必须建卡（证明扫描范围真的扩大了）。"""
    b = _plain_brief(one_liner="生意还行", why=[{"point": "没什么特别的"}],
                     what_would_change_our_mind=["换手率突然放大一倍"])
    out = glossary_mod.enrich(b)
    assert [c.term for c in out.glossary] == ["换手率"]


def test_enrich_noop_without_jargon() -> None:
    out = glossary_mod.enrich(_plain_brief(one_liner="今天天气不错"))
    assert out.glossary == []


def test_enrich_keeps_existing_glossary_id() -> None:
    b = _plain_brief(why=[{"point": "回撤 28%", "glossary_id": "manual"}])
    assert glossary_mod.enrich(b).why[0].glossary_id == "manual"


def test_enrich_scans_chart_caption() -> None:
    """图表说明也是可见文字，里面的术语同样要能点开（第二轮评审指出）。"""
    b = _plain_brief(charts=[{"spec": {"decision": "emit", "need_type": "risk",
                                      "caption": "近一年回撤曲线（从历史高点算起）"}}])
    out = glossary_mod.enrich(b)
    assert [c.term for c in out.glossary] == ["回撤"]
