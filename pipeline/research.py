"""研究层：三分析师 → 辩论 → 经理，以及取数辅助、图表数据、寒暄短路。

从 pipeline/run.py 拆出来，保持 run.py 只做编排（≤200 行）。
"""
from __future__ import annotations

from contracts.argdoc import ArgDoc, Evidence
from contracts.brief import ConfidencePlain, PlainBrief, WhyPoint
from data import db
from observability.trace import current_run_id

_ANALYST_CN = {"fundamental_analyst": "基本面", "disclosure_analyst": "公告",
               "technical_analyst": "技术", "market_analyst": "市场"}


# 指数关键词 → 指数名（用于识别用户问的是哪个指数）
_INDEX_KW = (
    ("上证", "上证指数"), ("沪指", "上证指数"), ("沪市", "上证指数"), ("沪综指", "上证指数"),
    ("深成指", "深证成指"), ("深证", "深证成指"), ("深市", "深证成指"),
    ("创业板", "创业板指"), ("创业", "创业板指"),
    ("沪深300", "沪深300"), ("沪深", "沪深300"),
    ("科创50", "科创50"), ("科创", "科创50"),
    ("中证500", "中证500"),
    ("恒生", "恒生指数"), ("恒指", "恒生指数"),
)


def _index_name(question: str) -> str | None:
    """识别用户问的是哪个指数（按关键词精确匹配指数名）。"""
    q = question or ""
    for kw, name in _INDEX_KW:
        if kw in q:
            return name
    return None


def _board_name(question: str) -> str | None:
    """识别用户问的是哪个板块（返回 boards 表里的 board_name）。"""
    q = question or ""
    _kw = (("银行", "银行"), ("白酒", "白酒Ⅲ"), ("医药", "医疗服务"),
           ("医疗", "医疗服务"), ("家电", "白色家电"), ("保险", "保险Ⅲ"),
           ("计算机", "计算机设备"), ("半导体", "计算机设备"), ("芯片", "计算机设备"),
           ("蓄电池", "蓄电池及其他电池"), ("电池", "电池"), ("锂电", "电池"),
           ("新能源", "电池"), ("储能", "电池"))
    for kw, name in _kw:
        if kw in q:
            return name
    return None


# 科技/成长关键词（板块和新闻过滤共用）
_TECH_KW = ("科技", "AI", "人工智能", "计算机", "芯片", "半导体", "软件", "算力",
            "机器人", "成长", "新质", "GPU", "国产", "量子")

# 板块 → 新闻关键词（用于新闻相关性过滤）
_BOARD_NEWS_KW = {
    "银行": ("银行",),
    "白酒": ("白酒", "茅台", "酒"),
    "医药": ("医药", "医疗", "创新药", "药明"),
    "家电": ("家电", "白色家电"),
    "保险": ("保险",),
    "电池": ("电池", "锂电", "新能源", "储能"),
}


def _focus_market(question: str, index: list, boards: list):
    """按问题关键词聚焦市场数据：只保留用户问的对象相关的指数/板块。

    - "上证/深证/创业板/沪深300/科创50/恒生…" → 只看对应指数，不要板块
    - "科技/AI/机器人/成长…" → 只留科创50 + 科技板块（计算机设备/电池/蓄电池）
    - "银行/白酒/医药/家电/保险…" → 只看对应板块，不列指数
    - 其他（"大盘/市场/今天"）→ 全给
    """
    q = question or ""
    iname = _index_name(q)
    if iname:
        return [x for x in index if x.get("name", "") == iname], []

    # 科技成长：只留科创50（科技指数）+ 科技板块
    if any(k in q for k in _TECH_KW):
        idx = [x for x in index if x.get("name", "") == "科创50"]
        return idx, [b for b in boards if b.get("board_name", "")
                     in ("计算机设备", "电池", "蓄电池及其他电池")]

    # 具体行业板块：只留该板块，不列指数
    _board_kw = (("银行", "银行"), ("白酒", "白酒"), ("医药", "医疗服务"),
                 ("医疗", "医疗服务"), ("家电", "白色家电"), ("保险", "保险"),
                 ("电池", "电池"), ("锂电", "电池"), ("新能源", "电池"), ("储能", "电池"))
    for kw, name in _board_kw:
        if kw in q:
            return [], [b for b in boards if name in b.get("board_name", "")]

    return index, boards


def _focus_news(question: str, news: list) -> list:
    """按问题关键词过滤新闻：只保留与用户问的板块/方向相关的新闻。"""
    q = question or ""
    if any(k in q for k in _TECH_KW):
        return [n for n in news if any(k in (n.get("title", "") + n.get("summary", ""))
                                       for k in _TECH_KW)]
    for kw, kws in _BOARD_NEWS_KW.items():
        if kw in q:
            return [n for n in news if any(k in (n.get("title", "") + n.get("summary", ""))
                                           for k in kws)]
    return news


def _market_focus(question: str, market_index: list) -> dict | None:
    """判断市场问题是否聚焦某个指数（用于决定画指数走势线还是板块柱状图）。"""
    iname = _index_name(question or "")
    if iname:
        hit = [x for x in market_index if x.get("name", "") == iname]
        if hit:
            return {"type": "index", "secid": hit[0]["secid"], "name": hit[0]["name"]}
    return None


def research(ctx: dict) -> ArgDoc:
    """按任务选分析师 -> 辩论（仅个股）-> 经理。每个分析师失败都单独 skip。"""
    from agents.analysts.disclosure import DisclosureAnalyst
    from agents.analysts.fundamental import FundamentalAnalyst
    from agents.analysts.market import MarketAnalyst
    from agents.analysts.technical import TechnicalAnalyst
    from agents.debate import debate
    from agents.manager import decide
    from config.settings import settings

    emit = ctx.get("on_event")
    task = ctx["task"]

    # market_event：按问题关键词聚焦市场数据，只保留用户问的对象
    if task == "market_event":
        ctx["market_index"], ctx["market_boards"] = _focus_market(
            ctx.get("question", ""), ctx.get("market_index", []), ctx.get("market_boards", []))
        ctx["market_news"] = _focus_news(
            ctx.get("question", ""), ctx.get("market_news", []))

    # market_event 走市场分析师（不依赖股票代码）；个股走三分析师
    analyst_classes = ((MarketAnalyst,) if task == "market_event"
                       else (FundamentalAnalyst, DisclosureAnalyst, TechnicalAnalyst))

    messages = []
    for cls in analyst_classes:
        a = cls()
        if emit:
            emit("analyst", f"分析师「{_ANALYST_CN.get(a.name, a.name)}」分析中…")
        try:
            messages.append(a.run(ctx))
        except Exception:                           # noqa: BLE001  skip on fail
            pass

    evidence: list[Evidence] = []
    if task == "market_event":
        # 指数 / 板块 / 新闻 / 公告 → 市场证据。publish_time 用真实数据日。
        for idx in ctx.get("market_index", []):
            evidence.append(Evidence(
                id=f"index:{idx['secid']}", source=idx['name'], doc_type="market_data",
                publish_time=idx.get("date", ctx["as_of"][:10]),
                quote=f"close={idx.get('close')}, pct_chg={idx.get('pct_chg')}%"))
        for b in ctx.get("market_boards", []):
            evidence.append(Evidence(
                id=f"board:{b['board_code']}", source=b['board_name'],
                doc_type="market_data",
                publish_time=b.get("date", ctx["as_of"][:10]),
                quote=f"pct_chg={b.get('pct_chg')}%"))
        for i, n in enumerate(ctx.get("market_news", [])):
            evidence.append(Evidence(
                id=f"news:{i}", source=n.get("title", ""), doc_type="news",
                publish_time=(n.get("time") or ctx["as_of"])[:10],
                quote=(n.get("summary") or n.get("title") or "")[:120],
                url=n.get("url", "") or ""))
        for d in ctx.get("market_announcements", []):
            evidence.append(Evidence(
                id=d["doc_id"], source=d["title"], doc_type="announcement",
                publish_time=d.get("publish_time", ctx["as_of"][:10]),
                quote=(d.get("snippet") or d["title"])[:200],
                url=d.get("url", "") or ""))
    else:
        for d in ctx.get("docs", []):
            evidence.append(Evidence(
                id=d["art_code"], source=d["title"], doc_type="announcement",
                publish_time=d["publish_time"],
                quote=(d.get("content") or d["title"])[:200],
                url=d.get("url", "") or ""))
        val = ctx.get("valuation") or {}
        if val:
            evidence.append(Evidence(
                id="valuation", source="自算估值", doc_type="market_data",
                publish_time=val.get("date", ctx["as_of"][:10]),
                quote=f"PE={val.get('pe')}, PB={val.get('pb')}, 报告期={val.get('report_period')}"))

    claims = [c for m in messages for c in m.claims]
    evidence_ids = [e.id for e in evidence]
    dbres = None
    # 多空辩论只对个股有意义，市场事件直接交给经理
    if settings.debate_enabled and task != "market_event":
        if emit:
            emit("debate", "多空正在辩论…")
        try:
            dbres = debate(claims, evidence_ids)
        except Exception:                           # noqa: BLE001  skip on fail
            dbres = None

    if emit:
        emit("manager", "经理正在汇总结论…")
    argdoc = decide(task=ctx["task"], code=ctx["code"], as_of=ctx["as_of"],
                    messages=messages, debate_result=dbres, evidence=evidence)
    # 市场问题聚焦到某个指数时，把聚焦点写进 audit，供图表决策画指数走势线
    if task == "market_event":
        focus = _market_focus(ctx.get("question", ""), ctx.get("market_index", []))
        if focus:
            argdoc.audit["market_focus"] = focus
    return argdoc


def indicators(code: str, as_of: str) -> dict:
    """技术指标：代码算好喂给分析师，LLM 不算数。"""
    df = db.series(code, "2023-01-01", as_of[:10], adj="hfq")
    if df.empty:
        return {}
    closes = df["close"].tolist()
    dates = df["date"].tolist()
    last = closes[-1]
    ma20 = round(sum(closes[-20:]) / min(20, len(closes)), 2) if closes else None
    ret_20d = round((last / closes[-21] - 1) * 100, 2) if len(closes) > 20 else None
    peak, mdd = -float("inf"), 0.0
    for c in closes:
        peak = max(peak, c)
        if peak:
            mdd = min(mdd, (c - peak) / peak * 100)
    return {"date": dates[-1], "close": last, "ma20": ma20,
            "ret_20d_pct": ret_20d, "max_drawdown_1y_pct": round(mdd, 2)}


def chart_data(spec, code: str | None, as_of: str) -> dict:
    """按 spec.data_ref 取数（渲染层不碰 DB）。走势只取近期，不放全历史。"""
    from datetime import date, timedelta
    as_of_day = date.fromisoformat(as_of[:10])
    if spec.data_ref.startswith("series:") and code:
        # 个股回撤：近一年
        start = (as_of_day - timedelta(days=365)).isoformat()
        df = db.series(code, start, as_of[:10], adj="qfq")
        return {"dates": df["date"].tolist(), "close": df["close"].tolist()}
    if spec.data_ref.startswith("index_series:"):
        # 指数走势：近半年
        secid = spec.data_ref.split(":", 1)[1]
        start = (as_of_day - timedelta(days=180)).isoformat()
        df = db.index_series(secid, start, as_of[:10])
        return {"dates": df["date"].tolist(), "close": df["close"].tolist()}
    if spec.data_ref == "board_pct_changes":
        rows = db.board_pct_changes(as_of, k=8)
        return {"names": [x["board_name"] for x in rows],
                "values": [x["pct_chg"] for x in rows]}
    return {}


def chit_chat_brief(user_text: str, as_of: str) -> PlainBrief:
    """寒暄/常识走轻量分支：一次 LLM 按内容回一句，失败落兜底话术。"""
    from pydantic import BaseModel
    from llm.structured import complete_json

    class _Chat(BaseModel):
        one_liner: str = ""

    default = "我是 PlainTrade，帮你把市场、个股、怎么分配钱讲明白；我不荐股、不给买卖建议。"
    try:
        chat = complete_json("chit_chat", _Chat, user_text=user_text)
        one_liner = chat.one_liner or default
    except Exception:                               # noqa: BLE001
        one_liner = default
    return PlainBrief(
        task="chit_chat",
        one_liner=one_liner,
        stance_plain="",
        confidence_plain=ConfidencePlain(value="", anchor=""),
        what_you_should_not_do=[],
        audit={"run_id": current_run_id(), "mode": "chit_chat", "as_of": as_of},
    )


def allocation_brief(user_text: str, as_of: str) -> PlainBrief:
    """钱怎么放：配置科普，不取数、不跑分析师，一次 LLM 给要点，失败落兜底。"""
    from pydantic import BaseModel
    from llm.structured import complete_json

    class _Alloc(BaseModel):
        one_liner: str = ""
        points: list[str] = []

    default = "钱的安排先看你的目标和期限；我不替你做决定，但几个基本道理可以讲清楚。"
    try:
        r = complete_json("allocation_literacy", _Alloc, user_text=user_text)
    except Exception:                                   # noqa: BLE001
        r = _Alloc()
    return PlainBrief(
        task="allocation_literacy",
        one_liner=r.one_liner or default,
        stance_plain="",
        confidence_plain=ConfidencePlain(value="", anchor=""),
        why=[WhyPoint(point=p, evidence=[]) for p in (r.points or [])],
        what_you_should_not_do=["这不是让你买或卖；我也不会给具体仓位比例。"],
        audit={"run_id": current_run_id(), "mode": "allocation_literacy", "as_of": as_of},
    )
