"""refresh 按需取数测试：锁死「只拉缺口、历史日期不联网」的行为。"""
from __future__ import annotations

import pytest

from data import refresh


def test_historical_date_is_fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    """问的日期已在库里 → fresh，不联网。"""
    monkeypatch.setattr("data.refresh._daily_latest", lambda ds: "2026-11-30")
    monkeypatch.setattr("data.refresh.session", lambda: object())
    status = refresh.ensure_fresh(["index"], as_of="2025-04-08", verbose=False)
    assert status["index"] == "fresh"


def test_fetches_only_missing_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    """只拉「DB 最新 → 目标日期」的缺口，不是固定窗口。"""
    calls: list = []
    monkeypatch.setattr("data.refresh._daily_latest", lambda ds: "2026-11-28")
    monkeypatch.setattr("data.refresh.session", lambda: object())

    def fake_run(ds, sess, codes, start=None, end=None):
        calls.append((ds, start, end))
        return [], "", ""

    monkeypatch.setattr("data.refresh._run_one", fake_run)
    status = refresh.ensure_fresh(["index"], as_of="2026-11-30", verbose=False)
    assert status["index"] == "updated"
    assert calls == [("index", "20261129", "20261130")]   # 只拉 29→30 两天缺口
