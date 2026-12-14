"""把问句要对的事实放到第一条。数字来自行情序列，不改写经理的其他结论。"""
from __future__ import annotations

import re

from contracts.argdoc import Claim, Evidence
from data import db
from pipeline import windows

_COMPARE = ("对比", "相比", "跑赢", "跑输", "相对", "和大盘", "比大盘", "比较")
_RANK = ("涨得最好", "涨得好", "涨幅最大", "谁最强", "板块涨跌")
_TREND = ("走势", "行情", "涨跌", "涨势", "最近", "这些天", "这段时间",
          "这几天", "近几天", "近来", "这周", "本周", "这一周")
_CLOSE = re.compile(r"close=([0-9.]+),\s*pct_chg=(-?[0-9.]+)")
_PCT = re.compile(r"pct_chg=(-?[0-9.]+)")


def kind(question: str) -> str | None:
    """对比优先于排名，排名优先于走势。对不上就不动第一条。"""
    text = question or ""
    if any(word in text for word in _COMPARE):
        return "compare"
    if any(word in text for word in _RANK):
        return "rank"
    if any(word in text for word in _TREND):
        return "trend"
    return None


def arrange(argdoc, question: str, code: str | None, as_of: str) -> None:
    """补上缺的事实，再把对上问句的那条挪到 claims[0]。"""
    picked = kind(question)
    if picked == "compare":
        _ensure_compare(argdoc, question, code, as_of)
    elif picked == "rank":
        _ensure_rank(argdoc, as_of)
    if not argdoc.claims:
        _from_evidence(argdoc, question)
    _promote(argdoc, picked)


def compare_sentence(label: str, subject: list[dict], price: bool,
                     bench: list[dict], question: str) -> str:
    """同一窗口的标的涨跌减去上证涨跌。对不上或基准就是自己时返回空串。"""
    if not label or label == "上证指数" or not subject or not bench:
        return ""
    horizon = _horizon(question)
    if horizon == "week":
        left = windows.week_change(subject, price=price)
        right = windows.week_change(bench, price=True)
        title = "本周"
    elif horizon == "7":
        left = windows.span_return(subject, 7, price=price)
        right = windows.span_return(bench, 7, price=True)
        title = "近 7 个交易日"
    else:
        left = windows.span_return(subject, 1, price=price)
        right = windows.span_return(bench, 1, price=True)
        title = "最近一个交易日"
    if not left or not right:
        return ""
    subject_ret, start, end = left
    bench_ret, _b_start, _b_end = right
    when = end if horizon == "1" else f"{start} 至 {end}"
    gap = round(round(subject_ret * 100, 2) - round(bench_ret * 100, 2), 2)
    if gap > 0:
        relative = f"相对跑赢 {gap:.2f} 个百分点"
    elif gap < 0:
        relative = f"相对跑输 {abs(gap):.2f} 个百分点"
    else:
        relative = "相对持平"
    return (f"{label}{title}（{when}）{windows._words(subject_ret)}，"
            f"上证指数同期{windows._words(bench_ret)}，{relative}。")


def rank_sentence(rows: list[dict]) -> str:
    """按当日涨幅从高到低取前三。没有涨跌的行略过。"""
    picked = [row for row in rows if row.get("pct_chg") is not None]
    picked.sort(key=lambda row: float(row["pct_chg"]), reverse=True)
    picked = picked[:3]
    if not picked:
        return ""
    day = str(picked[0].get("date") or "")[:10]
    bits = [f"{row.get('board_name')} {_signed(row['pct_chg'])}" for row in picked]
    return f"截至 {day}，涨幅靠前：" + "；".join(bits) + "。"


def _horizon(question: str) -> str:
    if windows.wants_week(question):
        return "week"
    if any(word in (question or "") for word in ("最近", "这些天", "这段时间",
                                                 "这几天", "近几天", "近来")):
        return "7"
    return "1"


def _ensure_compare(argdoc, question: str, code: str | None, as_of: str) -> None:
    if _has(argdoc, lambda claim: _is_compare(claim.text)):
        return
    try:
        label, eid, bars, price = windows.load(argdoc.task, code, question, as_of)
        bench = windows.benchmark(as_of)
    except Exception:                               # noqa: BLE001  对比失败不挡已有结论
        return
    text = compare_sentence(label, bars, price, bench, question)
    if not text or not eid or not bars or not bench:
        return
    _add(argdoc, eid, bars[-1]["date"], as_of, text, "行情序列")
    bench_id = "window:1.000001"
    _add(argdoc, bench_id, bench[-1]["date"], as_of, "上证指数", "上证指数")
    argdoc.claims.append(Claim(id="compare_ret", type="fact", text=text,
                               evidence=[eid, bench_id]))


def _ensure_rank(argdoc, as_of: str) -> None:
    if _has(argdoc, lambda claim: claim.id == "board_rank" or "涨幅靠前" in claim.text):
        return
    try:
        rows = db.board_pct_changes(as_of, k=30, order="gainers")
    except Exception:                               # noqa: BLE001  排名失败不挡已有结论
        return
    text = rank_sentence(rows)
    if not text:
        return
    day = str(rows[0].get("date") or "")[:10]
    ids = []
    for row in sorted((r for r in rows if r.get("pct_chg") is not None),
                      key=lambda item: float(item["pct_chg"]), reverse=True)[:3]:
        eid = f"board:{row.get('board_code')}"
        ids.append(eid)
        _add(argdoc, eid, day, as_of, text, row.get("board_name") or "板块")
    if ids:
        argdoc.claims.append(Claim(id="board_rank", type="fact", text=text, evidence=ids))


def _from_evidence(argdoc, question: str) -> None:
    """经理没写出 claim 时，把已有的指数或板块摘录翻成人话。"""
    indexes = [item for item in argdoc.evidence if str(item.id).startswith("index:")]
    parts, ids = _lines(question, indexes, _index_line)
    if not parts:
        boards = [item for item in argdoc.evidence if str(item.id).startswith("board:")]
        parts, ids = _lines(question, boards, _board_line)
    if not parts:
        return
    argdoc.claims.append(Claim(id="mkt_quote", type="fact", text="".join(parts),
                               evidence=ids))


def _lines(question: str, rows: list, render) -> tuple[list[str], list[str]]:
    chosen = _named(question, rows) or rows[:3]
    parts, ids = [], []
    for item in chosen:
        sentence = render(item)
        if not sentence:
            continue
        parts.append(sentence)
        ids.append(item.id)
    return parts, ids


def _named(question: str, rows: list) -> list:
    hit = []
    for item in rows:
        source = item.source or ""
        short = source.replace("指数", "")
        if source and (source in (question or "") or (len(short) >= 2 and short in (question or ""))):
            hit.append(item)
    return hit


def _index_line(item) -> str:
    found = _CLOSE.search(item.quote or "")
    if not found:
        return ""
    close, pct = float(found.group(1)), float(found.group(2))
    return f"{item.source}收报 {close:.2f} 点，当日{_signed(pct)}。"


def _board_line(item) -> str:
    found = _PCT.search(item.quote or "")
    if not found:
        return ""
    return f"{item.source}当日{_signed(found.group(1))}。"


def _promote(argdoc, picked: str | None) -> None:
    if picked == "compare":
        pred = lambda claim: claim.id == "compare_ret" or _is_compare(claim.text)
    elif picked == "rank":
        pred = lambda claim: claim.id == "board_rank" or "涨幅靠前" in claim.text
    elif picked == "trend":
        pred = lambda claim: (claim.id == "window_ret"
                              or any(str(eid).startswith("window:") for eid in claim.evidence))
    else:
        return
    for index, claim in enumerate(argdoc.claims):
        if pred(claim) and index:
            argdoc.claims.insert(0, argdoc.claims.pop(index))
        if pred(claim):
            return


def _is_compare(text: str) -> bool:
    return any(word in (text or "") for word in ("相对跑赢", "相对跑输", "相对持平"))


def _has(argdoc, pred) -> bool:
    return any(pred(claim) for claim in argdoc.claims)


def _add(argdoc, eid: str, day: str, as_of: str, quote: str, source: str) -> None:
    if not eid or not day or any(item.id == eid for item in argdoc.evidence):
        return
    argdoc.evidence.append(Evidence(
        id=eid, source=source, doc_type="market_data",
        publish_time=windows._stamp(day, as_of), quote=(quote or "")[:200]))


def _signed(pct) -> str:
    value = round(float(pct), 2)
    if value > 0:
        return f"上涨 {value:.2f}%"
    if value < 0:
        return f"下跌 {abs(value):.2f}%"
    return "持平"
