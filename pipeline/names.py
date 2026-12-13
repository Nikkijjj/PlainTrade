"""把问句里的中文名或 6 位代码收成股票代码。

库里有的先对 instruments。没有的，实时模式再问东财证券查询。
回放模式不联网：问句里写了 6 位代码仍然收下，库外的中文名对不上。
"""
from __future__ import annotations

import re

from config.settings import settings
from data import db

_CODE = re.compile(r"(?<!\d)(\d{6})(?:\.(?:SH|SZ|sh|sz))?(?!\d)")
_PREFIXES = ("贵州", "中国", "招商")
_SUFFIXES = ("集团", "股份")
_BLOCK = {"银行", "保险", "集团", "股份", "白酒", "医药", "医疗", "家电", "电池", "科技"}
_SKIP = _BLOCK | {"市场", "大盘", "板块", "上证", "沪指", "深成指", "创业板", "科创", "恒生"}
_NOISE = ("涨跌情况", "怎么样", "如何", "怎样", "帮我看看", "看看", "为什么", "为何",
          "最近", "今天", "昨天", "原因", "这只", "股票", "走势", "趋势", "风险",
          "回撤", "涨了吗", "跌了吗", "一下", "呢", "吗", "的")
_A = ("沪A", "深A")


def listed() -> list[dict]:
    try:
        with db.connect() as conn:
            rows = conn.execute("SELECT code, name FROM instruments").fetchall()
    except Exception:                               # noqa: BLE001  库打不开就当没有名单
        return []
    return [{"code": row["code"], "name": row["name"]} for row in rows]


def code_for(text: str, rows: list[dict], remote=None) -> str | None:
    """remote(keyword) -> [{code, name, kind}]。不传就不查外部。"""
    typed = _typed(text)
    codes = {row["code"] for row in rows}
    if typed and typed in codes:
        return typed
    named = _by_name(text, rows)
    if named:
        return named
    if typed:
        if remote is None:
            return typed
        return _pick(typed, _ask(remote, typed)) or typed
    if remote is None:
        return None
    key = _keyword(text)
    if not key or key in _SKIP or _shared(key, rows):
        return None
    return _pick(key, _ask(remote, key))


def pin(bound, text: str, rows: list[dict] | None = None, remote=None) -> None:
    """对上的代码写进 bound。和上一轮不是同一只，就取消承接。"""
    hit = code_for(text, listed() if rows is None else rows,
                   _live_remote() if remote is None and rows is None else remote)
    if not hit:
        return
    if bound.locked and hit != bound.code:
        bound.locked = False
        bound.reason = False
        bound.pack = []
    bound.code = hit
    if not bound.locked:
        bound.task = "stock_outlook"


def _live_remote():
    if settings.mode != "live":
        return None

    def remote(keyword: str) -> list[dict]:
        from data.sources.base import session
        from data.sources.em_quote import search_securities
        return search_securities(session(), keyword)

    return remote


def _ask(remote, keyword: str) -> list[dict]:
    try:
        return list(remote(keyword) or [])
    except Exception:                               # noqa: BLE001  查询失败就当没查到
        return []


def _typed(text: str) -> str | None:
    found = _CODE.search(text or "")
    return found.group(1) if found else None


def _by_name(text: str, rows: list[dict]) -> str | None:
    names = [row["name"] for row in rows if row.get("name")]
    best = None
    for row in rows:
        for alias in _aliases(row.get("name") or ""):
            if not _usable(alias, names):
                continue
            pos = (text or "").find(alias)
            if pos < 0:
                continue
            # 先出现的优先；同一位置留下更长的名字（贵州茅台覆盖茅台）。
            cand = (pos, -len(alias), row["code"])
            if best is None or cand < best:
                best = cand
    return best[2] if best else None


def _aliases(name: str) -> set[str]:
    found = {name} if name else set()
    for prefix in _PREFIXES:
        if name.startswith(prefix) and len(name) - len(prefix) >= 2:
            found.add(name[len(prefix):])
    for suffix in _SUFFIXES:
        if name.endswith(suffix) and len(name) - len(suffix) >= 2:
            found.add(name[:-len(suffix)])
    return found


def _usable(alias: str, names: list[str]) -> bool:
    if alias in _BLOCK or len(alias) < 2:
        return False
    return sum(1 for name in names if alias in name) == 1


def _shared(fragment: str, rows: list[dict]) -> bool:
    names = [row["name"] for row in rows if row.get("name")]
    return sum(1 for name in names if fragment in name) >= 2


def _keyword(text: str) -> str:
    kept = text or ""
    for word in _NOISE:
        kept = kept.replace(word, "")
    kept = re.sub(r"\d{4}年|\d{1,2}月|\d{1,2}日", "", kept)
    kept = re.sub(r"[\s，。？?！!、,.]", "", kept)
    return kept.strip()


def _pick(keyword: str, hits: list[dict]) -> str | None:
    chosen = [hit for hit in hits
              if hit.get("kind") in _A and str(hit.get("code") or "").isdigit()
              and len(str(hit.get("code"))) == 6]
    if not chosen:
        return None
    key = keyword.replace(" ", "")
    for hit in chosen:
        if hit["code"] == key or hit.get("name") == key:
            return hit["code"]
    for hit in chosen:
        name = hit.get("name") or ""
        if key and (key in name or name in key):
            return hit["code"]
    return chosen[0]["code"]
