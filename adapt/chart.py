"""ChartPlanner：决定要不要出图、出哪种、为什么。不产出任何数值。

规则读 config/chart_contracts.yaml。不调用 LLM，不读数据库。
序列长度和板块条数只看 argdoc.audit 里由 pipeline 写入的信号。
"""
from __future__ import annotations

from functools import lru_cache

import yaml

from config.paths import resource_dir
from contracts.argdoc import ExplanationStatus, Stance
from contracts.chart import ChartDecision, ChartSpec, NeedType

_MIN_POINTS = 20
# 过宽的词（价格、大盘）故意不收，避免「价格里已含预期」被当成走势图。
_COMPARE = ("对比", "相比", "跑赢", "跑输", "相对收益", "同业", "超额", "相对大盘")
_RISK = ("风险", "回撤", "亏损", "波动", "下跌", "跌幅", "回吐")
_TREND = ("走势", "趋势", "K线", "k线", "均线")


@lru_cache(maxsize=1)
def _contracts() -> dict:
    path = resource_dir() / "config" / "chart_contracts.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _skip(reason: str) -> ChartSpec:
    return ChartSpec(decision=ChartDecision.SKIP, need_type=NeedType.NO_ATTRIBUTION,
                     reason=reason)


def _emit(need: NeedType, data_ref: str, caption: str) -> ChartSpec:
    row = _contracts().get(need.value) or {}
    return ChartSpec(
        decision=ChartDecision.EMIT,
        need_type=need,
        chart_type=row.get("chart_type"),
        data_ref=data_ref,
        annotations=list(row.get("required") or []),
        caption=caption,
    )


def _text(argdoc) -> str:
    parts = [str(argdoc.audit.get("question") or "")]
    parts += [c.text for c in argdoc.claims]
    parts += list(argdoc.invalidation_conditions or [])
    return "\n".join(parts)


def _intent(text: str) -> str | None:
    """同时命中时：对比 > 风险 > 走势。"""
    if any(k in text for k in _COMPARE):
        return "compare"
    if any(k in text for k in _RISK):
        return "risk"
    if any(k in text for k in _TREND):
        return "trend"
    return None


def _short(argdoc) -> bool:
    n = argdoc.audit.get("series_len")
    return isinstance(n, int) and n < _MIN_POINTS


def plan(argdoc) -> ChartSpec:
    """归因不明优先于一切。个股只在结论依赖价格图时出图。"""
    if argdoc.explanation_status is ExplanationStatus.UNKNOWN:
        return _skip("归因状态为 unknown，出图会造成确定性错觉")
    if argdoc.task == "allocation_literacy":
        return _emit(NeedType.ALLOCATION, "allocation_example",
                     "示例非建议：这只是分配示意，不是让你照着买")
    if argdoc.task == "market_event":
        return _market(argdoc)
    if argdoc.task == "stock_outlook":
        return _stock(argdoc)
    return _skip("规则类问题，无市场数据可画")


def _market(argdoc) -> ChartSpec:
    focus = argdoc.audit.get("market_focus") or {}
    if focus.get("type") == "index" and focus.get("secid"):
        name = focus.get("name") or "指数"
        return _emit(NeedType.TREND, f"index_series:{focus['secid']}",
                     f"{name}近半年走势，只说明过去怎么走")
    if argdoc.audit.get("board_count") == 0:
        return _skip("板块数据不可用")
    if argdoc.explanation_status is ExplanationStatus.MULTIPLE_CANDIDATES:
        caption = "当日各板块涨跌幅，用来看跌在哪里，不是认定单一原因"
    else:
        caption = "当日各板块涨跌幅，按幅度排列"
    return _emit(NeedType.ATTRIBUTION, "board_pct_changes", caption)


def _stock(argdoc) -> ChartSpec:
    if not argdoc.code:
        return _skip("没有股票代码，不出图")
    if argdoc.stance is Stance.NO_VIEW:
        return _skip("无明确结论，不出图（避免视觉暗示方向）")
    intent = _intent(_text(argdoc))
    if intent is None:
        return _skip("当前结论不依赖价格图，出图会让人以为判断来自走势")
    if _short(argdoc):
        return _skip("序列不足 20 个交易日")
    code = argdoc.code
    if intent == "compare":
        return _emit(NeedType.COMPARE, f"relative:{code}",
                     "股价与基准都从 100 起算，看相对强弱，不是收益承诺")
    if intent == "risk":
        return _emit(NeedType.RISK, f"series:{code}",
                     "近一年从高点回撤的过程，用来看风险，不是买卖建议")
    return _emit(NeedType.TREND, f"series:{code}",
                 "近一年价格走势，只说明过去怎么走，不代表以后")


def confirm(spec: ChartSpec, data: dict) -> ChartSpec:
    """取数之后再看一遍：点数不够或板块为空就改成 skip，不画空图。"""
    if spec.decision is ChartDecision.SKIP:
        return spec
    close = data.get("close") or []
    if spec.need_type in (NeedType.TREND, NeedType.RISK) and len(close) < _MIN_POINTS:
        return _skip("序列不足 20 个交易日")
    if spec.need_type is NeedType.COMPARE:
        if len(data.get("benchmark") or []) < _MIN_POINTS:
            return _skip("缺少基准，无法对比")
        if len(close) < _MIN_POINTS:
            return _skip("序列不足 20 个交易日")
    if spec.need_type is NeedType.ATTRIBUTION and not data.get("names"):
        return _skip("板块数据不可用")
    return spec
