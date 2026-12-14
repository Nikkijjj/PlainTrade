"""「最近」的补充涨跌：当日、近 7 个交易日、近 30 个交易日。

数字用行情序列算，不交给模型。口径与 ret_20d 相同：
近 N 个交易日 = 最近可见收盘 / 再往前 N 根收盘 − 1。
回放时决策日当天不计入，与 data.db._date_bound 一致。
"""
from __future__ import annotations

from datetime import date, timedelta

from contracts.argdoc import Claim, Evidence
from data import db

_WORDS = ("最近", "这些天", "这段时间", "这几天", "近几天", "近来")
_WEEK = ("这周", "本周", "这一周")
_LOOKBACK = 120
_SH = ("1.000001", "上证指数")
_STAR = ("1.000688", "科创50")


def wants(text: str) -> bool:
    """只有这段时间的说法才补区间。今天、昨天、单独的「一直」不触发。"""
    return any(word in (text or "") for word in (*_WORDS, *_WEEK))


def wants_week(text: str) -> bool:
    """问的是本周已经走过的交易日，不是近 7 日。"""
    return any(word in (text or "") for word in _WEEK)


def clip(bars: list[dict], as_of: str) -> list[dict]:
    """只留决策时刻之前可见的记录。回放（as_of 只有日期）丢掉当天。"""
    day = (as_of or "")[:10]
    live = len((as_of or "").strip()) > 10
    kept = []
    for bar in bars:
        d = str(bar["date"])[:10]
        if (live and d <= day) or (not live and d < day):
            kept.append({"date": d, "value": bar["value"]})
    kept.sort(key=lambda item: item["date"])
    return kept


def describe(label: str, bars: list[dict], *, price: bool, week: bool = False) -> str:
    """把可见序列写成一句。不够的那一档略过，不编数字。"""
    if not label or not bars:
        return ""
    parts = []
    if week:
        opened = _week_part(bars, price=price)
        if opened:
            parts.append(opened)
    titles = (("最近一个交易日", 1), ("近 7 个交易日", 7), ("近 30 个交易日", 30))
    parts.extend(part for part in
                 (_span(bars, n, title, price=price) for title, n in titles) if part)
    if not parts:
        return ""
    return f"{label}：" + "；".join(parts) + "。"


def attach(argdoc, question: str, code: str | None, as_of: str) -> None:
    """研究结束后插入。已有结论时放在第一条之后，页面第一句仍是当天判断。"""
    if not wants(question) or _present(argdoc):
        return
    try:
        text, end, eid = _fact(argdoc.task, code, question, as_of)
    except Exception:                               # noqa: BLE001  补区间失败不挡回答
        return
    if not text:
        return
    argdoc.evidence.append(Evidence(
        id=eid, source="行情序列", doc_type="market_data",
        publish_time=_stamp(end, as_of), quote=text))
    claim = Claim(id="window_ret", type="fact", text=text, evidence=[eid])
    if argdoc.claims:
        argdoc.claims.insert(1, claim)
    else:
        argdoc.claims.append(claim)


def _present(argdoc) -> bool:
    return any(str(item.id).startswith("window:") for item in argdoc.evidence)


def _fact(task: str, code: str | None, question: str, as_of: str) -> tuple[str, str, str]:
    label, eid, bars, price = _load(task, code, question, as_of)
    bars = clip(bars, as_of)
    text = describe(label, bars, price=price, week=wants_week(question))
    if not text:
        return "", "", ""
    return text, bars[-1]["date"], eid


def _load(task: str, code: str | None, question: str, as_of: str):
    start = (date.fromisoformat(as_of[:10]) - timedelta(days=_LOOKBACK)).isoformat()
    end = as_of[:10]
    if code:
        return code, f"window:{code}", _closes(db.series(code, start, end, adj="qfq")), True
    if task != "market_event":
        return "", "", [], True
    from pipeline.chart_signals import focus_from_question
    focus = focus_from_question(question)
    if focus:
        secid = focus["secid"]
        return focus["name"], f"window:{secid}", _closes(db.index_series(secid, start, end)), True
    from pipeline.research import _board_name
    name = _board_name(question)
    if name:
        hit = _match_board(name, as_of)
        if not hit:
            return "", "", [], False
        rows = db.board_series(hit["board_code"], start, end)
        bars = [{"date": row["date"], "value": float(row["pct_chg"])}
                for row in rows if row.get("pct_chg") is not None]
        return hit.get("board_name") or name, f"window:{hit['board_code']}", bars, False
    from pipeline.research import _TECH_KW
    if any(word in (question or "") for word in _TECH_KW):
        secid, label = _STAR
        return label, f"window:{secid}", _closes(db.index_series(secid, start, end)), True
    secid, label = _SH
    return label, f"window:{secid}", _closes(db.index_series(secid, start, end)), True


def load(task: str, code: str | None, question: str, as_of: str):
    """给对比句用的可见序列。失败时原样抛出，由调用方决定要不要放弃。"""
    label, eid, bars, price = _load(task, code, question, as_of)
    return label, eid, clip(bars, as_of), price


def benchmark(as_of: str) -> list[dict]:
    """上证指数的可见收盘。对比句的基准固定是它。"""
    start = (date.fromisoformat(as_of[:10]) - timedelta(days=_LOOKBACK)).isoformat()
    secid, _label = _SH
    return clip(_closes(db.index_series(secid, start, as_of[:10])), as_of)


def _closes(frame) -> list[dict]:
    if frame is None or getattr(frame, "empty", True):
        return []
    out = []
    for day, close in zip(frame["date"].tolist(), frame["close"].tolist()):
        if close is None:
            continue
        out.append({"date": day, "value": float(close)})
    return out


def _match_board(name: str, as_of: str) -> dict | None:
    rows = db.board_pct_changes(as_of, k=500)
    exact = [row for row in rows if row.get("board_name") == name]
    if exact:
        return exact[0]
    return next((row for row in rows if name in (row.get("board_name") or "")), None)


def span_return(bars: list[dict], n: int, *, price: bool) -> tuple[float, str, str] | None:
    """最近 n 根的涨跌。价格用再往前一根做分母，板块涨跌幅按日累乘。"""
    if price:
        if len(bars) <= n:
            return None
        base, last = bars[-(n + 1)]["value"], bars[-1]["value"]
        if base <= 0:
            return None
        return last / base - 1, bars[-(n + 1)]["date"], bars[-1]["date"]
    if len(bars) < n:
        return None
    chunk = bars[-n:]
    acc = 1.0
    for bar in chunk:
        acc *= 1 + bar["value"] / 100.0
    return acc - 1, chunk[0]["date"], bars[-1]["date"]


def week_change(bars: list[dict], *, price: bool) -> tuple[float, str, str] | None:
    """最后一根所在周、从周一开始的涨跌。价格用上一根收盘做分母。"""
    if not bars:
        return None
    last = date.fromisoformat(bars[-1]["date"])
    monday = (last - timedelta(days=last.weekday())).isoformat()
    first = next((i for i, bar in enumerate(bars) if bar["date"] >= monday), None)
    if first is None:
        return None
    chunk = bars[first:]
    if price:
        if first == 0:
            return None
        base = bars[first - 1]["value"]
        if base <= 0:
            return None
        return chunk[-1]["value"] / base - 1, chunk[0]["date"], chunk[-1]["date"]
    acc = 1.0
    for bar in chunk:
        acc *= 1 + bar["value"] / 100.0
    return acc - 1, chunk[0]["date"], chunk[-1]["date"]


def _week_part(bars: list[dict], *, price: bool) -> str:
    got = week_change(bars, price=price)
    if not got:
        return ""
    ret, start, end = got
    when = end if start == end else f"{start} 至 {end}"
    return f"本周（{when}）{_words(ret)}"


def _span(bars: list[dict], n: int, title: str, *, price: bool) -> str:
    got = span_return(bars, n, price=price)
    if not got:
        return ""
    ret, start, end = got
    when = end if n == 1 else f"{start} 至 {end}"
    return f"{title}（{when}）{_words(ret)}"


def _words(ret: float) -> str:
    value = round(ret * 100, 2)
    if value > 0:
        return f"上涨 {value:.2f}%"
    if value < 0:
        return f"下跌 {abs(value):.2f}%"
    return "持平"


def _stamp(day: str, as_of: str) -> str:
    """live 当天的证据用凌晨时刻，保证早于 as_of 时刻。"""
    if len(as_of.strip()) > 10 and day == as_of[:10]:
        return day + " 00:00:00"
    return day
