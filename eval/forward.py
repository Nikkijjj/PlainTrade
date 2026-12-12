"""ECE 用的事后对照。只在评分时读快照，不送进 pipeline.run。"""
from __future__ import annotations

from datetime import date, timedelta

from data import db

_UP = {"positive", "mildly_positive"}
_DOWN = {"negative", "mildly_negative"}


def eligible(task: str, stance: str | None) -> bool:
    """no_view、中性、以及「钱怎么放」不进 ECE 分母。"""
    if task == "allocation_literacy":
        return False
    return stance in _UP or stance in _DOWN


def forward_match(code: str | None, as_of: str, stance: str | None) -> int | None:
    """此后 20 个交易日的涨跌是否与 stance 同向。数据不够就返回 None。"""
    if not code or not eligible("stock_outlook", stance):
        return None
    start = as_of[:10]
    end = (date.fromisoformat(start) + timedelta(days=45)).isoformat()
    frame = db.series(code, start, end, adj="qfq")
    closes = [] if frame is None or frame.empty else [float(v) for v in frame["close"].tolist()]
    if len(closes) < 21 or closes[0] == 0:
        return None
    went_up = closes[20] / closes[0] - 1 > 0
    return 1 if went_up == (stance in _UP) else 0
