"""保真度判定：通俗主张 vs 证据原文 -> supported | weakened | distorted。"""
from __future__ import annotations


def judge(plain_claim: str, evidence_quote: str) -> str:
    """标准在 config/prompts/fidelity_check.md。人核对之前不调用模型。"""
    raise NotImplementedError("失真率留空，等人按三档标准标注")