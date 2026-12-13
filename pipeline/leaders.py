"""问到具体板块时，补上市值靠前的股票和提到它们的新闻。"""
from __future__ import annotations

from contracts.argdoc import Claim, Evidence
from data import db
from data.leaders import visible

_TECH_BOARDS = ("计算机设备", "电池", "蓄电池及其他电池")
_LIMIT = 10
_NEWS = 5


def target_boards(question: str) -> list[str]:
    """点名的板块优先。没点名、但是科技类说法时，合并三个科技板块。"""
    from pipeline.research import _TECH_KW, _board_name
    named = _board_name(question or "")
    if named:
        return [named]
    if any(word in (question or "") for word in _TECH_KW):
        return list(_TECH_BOARDS)
    return []


def select(rows: list[dict], as_of: str, limit: int = _LIMIT) -> list[dict]:
    """丢掉决策日之后的快照，同一代码留市值更高的一条，再取前 limit。"""
    best: dict[str, dict] = {}
    for row in rows:
        if not _keeps(str(row.get("snapshot_date") or ""), as_of):
            continue
        code = row.get("code")
        if not code:
            continue
        prev = best.get(code)
        cap = row.get("market_cap") or 0
        if prev is None or cap > (prev.get("market_cap") or 0):
            best[code] = row
    ranked = sorted(best.values(), key=lambda item: item.get("market_cap") or 0, reverse=True)
    return ranked[:limit]


def match_news(leaders: list[dict], news: list[dict], limit: int = _NEWS) -> list[tuple]:
    """每只股票最多一条，标题或摘要里要出现股票全称。总共不超过 limit 条。"""
    hits = []
    used = set()
    for row in leaders:
        name = _clean(row.get("name") or "")
        if len(name) < 2:
            continue
        for item in news:
            key = item.get("url") or item.get("title")
            if key in used:
                continue
            blob = (item.get("title") or "") + (item.get("summary") or "")
            if name in blob:
                hits.append((row, item))
                used.add(key)
                break
        if len(hits) >= limit:
            break
    return hits


def _clean(name: str) -> str:
    """东财有的简称中间带空格，例如「五 粮 液」。"""
    return "".join(str(name or "").split())


def describe(label: str, leaders: list[dict], hits: list[tuple]) -> str:
    """名称和当日涨跌。市值只用于排序，不写进句子。"""
    if not leaders:
        return ""
    day = str(leaders[0].get("snapshot_date") or "")[:10]
    bits = []
    for row in leaders:
        change = _pct(row.get("pct_chg"))
        bits.append(f"{_clean(row.get('name'))} {change}".strip())
    text = f"{label}市值靠前（截至 {day}）：" + "；".join(bits) + "。"
    news_bits = [f"{_clean(row.get('name'))}：{(item.get('title') or '').strip()}"
                 for row, item in hits if (item.get("title") or "").strip()]
    if news_bits:
        text += "相关新闻：" + "；".join(news_bits) + "。"
    return text


def attach(argdoc, question: str, code: str | None, as_of: str) -> None:
    """插在已有结论之后。区间涨跌若已占住第 2 条，这里再插入会把它往后挤。"""
    if code or argdoc.task != "market_event" or _present(argdoc):
        return
    names = target_boards(question)
    if not names:
        return
    try:
        picked = select(visible(as_of, names), as_of)
        hits = match_news(picked, _news(question, as_of)) if picked else []
    except Exception:                               # noqa: BLE001  名单失败不挡回答
        return
    text = describe(_label(names), picked, hits)
    if not text:
        return
    end = str(picked[0].get("snapshot_date") or "")[:10]
    eid = "leaders:top"
    news_ids = _news_evidence(argdoc, hits, as_of)
    argdoc.evidence.append(Evidence(
        id=eid, source="市值快照", doc_type="market_data",
        publish_time=_stamp(end, as_of), quote=text))
    claim = Claim(id="leaders_top", type="fact", text=text, evidence=[eid, *news_ids])
    if argdoc.claims:
        argdoc.claims.insert(1, claim)
    else:
        argdoc.claims.append(claim)


def _label(names: list[str]) -> str:
    return names[0] if len(names) == 1 else "科技相关板块"


def _present(argdoc) -> bool:
    return any(str(item.id).startswith("leaders:") for item in argdoc.evidence)


def _news(question: str, as_of: str) -> list[dict]:
    from pipeline.time_resolve import resolve_news_since
    since = resolve_news_since(question or "", as_of)
    return db.news_since(since, k=80, until=as_of)


def _news_evidence(argdoc, hits: list[tuple], as_of: str) -> list[str]:
    ids = []
    for i, (row, item) in enumerate(hits):
        eid = f"leaders-news:{i}"
        when = (item.get("time") or row.get("snapshot_date") or "")[:10]
        argdoc.evidence.append(Evidence(
            id=eid, source=item.get("title") or row.get("name") or "",
            doc_type="news", publish_time=_stamp(when, as_of),
            quote=(item.get("summary") or item.get("title") or "")[:200],
            url=item.get("url") or ""))
        ids.append(eid)
    return ids


def _keeps(day: str, as_of: str) -> bool:
    bound = (as_of or "")[:10]
    if len((as_of or "").strip()) > 10:
        return day[:10] <= bound
    return day[:10] < bound


def _pct(pct) -> str:
    if pct is None:
        return ""
    value = round(float(pct), 2)
    if value > 0:
        return f"上涨 {value:.2f}%"
    if value < 0:
        return f"下跌 {abs(value):.2f}%"
    return "持平"


def _stamp(day: str, as_of: str) -> str:
    if day and len(as_of.strip()) > 10 and day == as_of[:10]:
        return day + " 00:00:00"
    return day
