"""文本加工：中文分词与 FTS 查询表达式。

为什么放在 data/：分词是数据加工，入库建索引与查询必须用同一份实现，
否则 BM25 打分不可比。research/ 也依赖它（依赖方向 research -> data）。
"""
from __future__ import annotations

import re

_CJK = re.compile(r"[A-Za-z0-9]+|[\u4e00-\u9fff]+")


def _bigrams(text: str) -> str:
    """jieba 缺失时的降级方案：中文取 2-gram，英文数字取整词。

    好处：FTS5 unicode61 下也能命中中文子串；坏处：词边界不准，BM25 略差。
    """
    tokens: list[str] = []
    for chunk in _CJK.findall(text):
        if chunk[0].isascii():
            tokens.append(chunk)
        elif len(chunk) == 1:
            tokens.append(chunk)
        else:
            tokens.extend(chunk[i:i + 2] for i in range(len(chunk) - 1))
    return " ".join(tokens)


def tokenize(text: str) -> str:
    """jieba 预分词，空格连接；没有 jieba 就用 2-gram 降级。"""
    if not text:
        return ""
    try:
        import jieba
    except ImportError:
        return _bigrams(text)
    return " ".join(t.strip() for t in jieba.cut(text) if t.strip())


def fts_expr(query: str) -> str:
    """把查询词变成 FTS5 表达式（OR 语义，保召回）。

    token 统一加双引号：FTS5 的特殊字符（. % - 等）不加引号会报语法错，
    引号把它们变成字面短语；纯标点 token 直接丢弃。
    """
    toks = [t for t in tokenize(query).split()
            if t and t.strip('，。！？、；：""''（）()%.,+-*/ \t')]
    if not toks:
        return query
    return " OR ".join(f'"{t}"' for t in toks)


_KEY_WORDS = ("每股", "总额", "共计", "同比", "增减", "回购", "合同", "中标",
              "拟", "增持", "减持", "分红", "派发", "亿元", "万元", "收购", "投资",
              "营收", "净利", "净利润")


def _key_window(body: str, n: int) -> str:
    """长正文只挑含关键指标的句子，信息密度更高。"""
    sentences = re.split(r"(?<=[。；])", body)
    picked: list[str] = []
    budget = n
    for s in sentences:
        if any(k in s for k in _KEY_WORDS):
            picked.append(s.strip())
            budget -= len(s)
            if budget <= 0:
                break
    return " ".join(picked)[:n] if picked else body[:n]


def announcement_snippet(content: str, title: str, n: int = 700) -> str:
    """从公告正文抽关键信息（①跳过头部 ②优先"重要内容提示" ③长文挑关键句）。

    公告开头是"证券简称/代码/编号 + 董事会声明"这类废话头部，
    关键信息在"重要内容提示"或正文里；正文太长时只保留含关键指标
    （每股/总额/同比/回购…）的句子，信息密度更高。没有正文就退回标题。
    """
    if not content:
        return title
    txt = content.replace("\n", " ").replace("\u3000", " ").strip()
    start = 0
    for marker in ("重要内容提示", "一、", "二、", "公司董事会"):
        i = txt.find(marker)
        if i >= 0:
            start = i
            break
    body = txt[start:]
    if len(body) <= n:
        return body
    return _key_window(body, n)