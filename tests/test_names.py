"""中文名和代码对照。库外名称用假的查询结果，不联网。"""
from __future__ import annotations

from memory.referent import Bound
from pipeline.names import code_for, pin

ROWS = [
    {"code": "000001", "name": "平安银行"},
    {"code": "600519", "name": "贵州茅台"},
    {"code": "600036", "name": "招商银行"},
    {"code": "000333", "name": "美的集团"},
    {"code": "002415", "name": "海康威视"},
    {"code": "300750", "name": "宁德时代"},
    {"code": "601318", "name": "中国平安"},
    {"code": "603259", "name": "药明康德"},
]


def _no_remote(keyword: str):
    raise AssertionError(keyword)


def test_local_name_alias_and_code() -> None:
    assert code_for("贵州茅台怎么样", ROWS, _no_remote) == "600519"
    assert code_for("茅台怎么样", ROWS, _no_remote) == "600519"
    assert code_for("美的最近走势", ROWS, _no_remote) == "000333"
    assert code_for("600519.SH 怎么样", ROWS, _no_remote) == "600519"
    assert code_for("平安银行怎么样", ROWS, _no_remote) == "000001"
    assert code_for("中国平安怎么样", ROWS, _no_remote) == "601318"


def test_two_names_use_the_earlier_one() -> None:
    assert code_for("茅台和宁德时代怎么样", ROWS, _no_remote) == "600519"
    assert code_for("宁德时代和茅台怎么样", ROWS, _no_remote) == "300750"


def test_ambiguous_names_do_not_guess() -> None:
    assert code_for("平安怎么样", ROWS, _no_remote) is None
    assert code_for("银行怎么样", ROWS, _no_remote) is None


def test_unknown_name_uses_remote() -> None:
    def remote(keyword: str) -> list[dict]:
        assert keyword == "五粮液"
        return [{"code": "000858", "name": "五粮液", "kind": "深A"},
                {"code": "01211", "name": "比亚迪股份", "kind": "港股"}]
    assert code_for("五粮液最近怎么样", ROWS, remote) == "000858"


def test_unknown_code_keeps_the_a_share() -> None:
    def remote(keyword: str) -> list[dict]:
        assert keyword == "000858"
        return [{"code": "000858", "name": "500信息", "kind": "指数"},
                {"code": "000858", "name": "五粮液", "kind": "深A"}]
    assert code_for("000858怎么样", ROWS, remote) == "000858"
    assert code_for("000858怎么样", ROWS) == "000858"


def test_new_name_drops_the_previous_stock() -> None:
    bound = Bound("贵州茅台呢", locked=True, reason=True, code="000001",
                  task="stock_outlook", pack=[{"id": "old"}])
    pin(bound, "贵州茅台呢", ROWS, _no_remote)
    assert bound.code == "600519"
    assert not bound.locked and not bound.reason and bound.pack == []
    assert bound.task == "stock_outlook"


def test_same_stock_follow_up_keeps_the_short_path() -> None:
    bound = Bound("为什么", locked=True, reason=True, code="600519", task="stock_outlook")
    pin(bound, "为什么", ROWS, _no_remote)
    assert bound.reason and bound.code == "600519"
