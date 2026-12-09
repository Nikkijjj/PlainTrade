"""content_fetch 按需拉正文测试：离线 mock，不依赖网络。"""
from __future__ import annotations

import pytest

from contracts.argdoc import Evidence
from data import content_fetch


def test_fetch_cited_only_pulls_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """只拉缺正文的公告，已有正文的跳过、指数/行情证据不动。"""
    calls: list = []
    monkeypatch.setattr("data.content_fetch.has_content", lambda art: art == "has")
    monkeypatch.setattr("data.content_fetch.fetch_on_demand",
                        lambda art, t: calls.append(art) or True)
    ev = [
        Evidence(id="has", source="已有正文", doc_type="announcement", publish_time="2025-01-01"),
        Evidence(id="missing", source="缺正文", doc_type="announcement", publish_time="2025-01-01"),
        Evidence(id="idx", source="上证指数", doc_type="market_data", publish_time="2025-01-01"),
    ]
    n = content_fetch.fetch_cited(ev, "测试问题")
    assert calls == ["missing"]
    assert n == 1
