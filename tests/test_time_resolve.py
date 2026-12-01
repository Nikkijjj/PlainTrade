"""时间解析单元测试：锁死"昨天/前天/今天/X月X日"→ as_of 的映射。"""
from __future__ import annotations

from pipeline.time_resolve import resolve_as_of, resolve_news_since

REF = "2026-11-26"


def test_today() -> None:
    assert resolve_as_of("今天大盘怎么样", REF) == "2026-11-27"


def test_yesterday() -> None:
    assert resolve_as_of("昨天跌了多少", REF) == "2026-11-26"


def test_day_before_yesterday() -> None:
    assert resolve_as_of("前天科技股怎么样", REF) == "2026-11-25"


def test_last_week() -> None:
    assert resolve_as_of("上周大盘怎么样", REF) == "2026-11-20"


def test_absolute_date() -> None:
    assert resolve_as_of("2025年4月7日创业板跌了多少", REF) == "2025-04-08"


def test_absolute_date_dash() -> None:
    assert resolve_as_of("2025-04-07 那天大盘", REF) == "2025-04-08"


def test_month_day_this_year() -> None:
    assert resolve_as_of("4月7日大盘怎么样", REF) == "2026-04-08"


def test_no_time_word() -> None:
    assert resolve_as_of("600519 这只怎么样", REF) == "2026-11-26"


def test_reference_with_time() -> None:
    assert resolve_as_of("昨天", "2026-11-26 15:30:00") == "2026-11-26"


def test_news_since_single_day() -> None:
    """单日问题：新闻只看近 3 天。"""
    as_of = resolve_as_of("今天科技板块为什么跌", REF)   # 今天→2026-11-27
    assert resolve_news_since("今天科技板块为什么跌", as_of) == "2026-11-23"


def test_news_since_trend() -> None:
    """趋势问题：新闻拉长到近 14 天。"""
    as_of = resolve_as_of("最近市场为什么一直跌", REF)   # 无时间词→REF=2026-11-26
    assert resolve_news_since("最近市场为什么一直跌", as_of) == "2026-11-11"
