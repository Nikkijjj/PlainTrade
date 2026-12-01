"""研究层产物：一份带证据的论证结构。与任务类型无关，适配层只消费它。"""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class Stance(str, Enum):
    POSITIVE = "positive"
    MILDLY_POSITIVE = "mildly_positive"
    NEUTRAL = "neutral"
    MILDLY_NEGATIVE = "mildly_negative"
    NEGATIVE = "negative"
    NO_VIEW = "no_view"


class ExplanationStatus(str, Enum):
    SINGLE_CAUSE = "single_cause"
    MULTIPLE_CANDIDATES = "multiple_candidates"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


class Evidence(BaseModel):
    id: str
    source: str
    doc_type: Literal["announcement", "report", "news", "market_data"]
    publish_time: str            # ISO 或 'YYYY-MM-DD'，只认它做 as-of 判断
    quote: str = ""
    url: str = ""


class Claim(BaseModel):
    id: str
    type: Literal["fact", "inference"]
    text: str
    evidence: list[str] = Field(default_factory=list)


def publish_before(publish_time: str, as_of: str) -> bool:
    """证据是否早于 as_of。

    live（as_of 是时刻 'YYYY-MM-DD HH:MM:SS'）：比较完整时间戳。
    replay（as_of 是日期 'YYYY-MM-DD'）：同日证据算未来（当天不可见）。
    """
    live = len(as_of.strip()) > 10
    if live:
        pt = (publish_time if len(publish_time) > 10
              else publish_time[:10] + " 23:59:59")
        return pt < as_of
    return publish_time[:10] < as_of[:10]


class ArgDoc(BaseModel):
    task: Literal["market_event", "stock_outlook", "allocation_literacy"]
    code: str | None = None
    as_of: str
    horizon: str = "4w"
    stance: Stance = Stance.NO_VIEW
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    claims: list[Claim] = Field(default_factory=list)
    counter_arguments: list[str] = Field(default_factory=list)
    invalidation_conditions: list[str] = Field(default_factory=list)
    information_gaps: list[str] = Field(default_factory=list)
    explanation_status: ExplanationStatus = ExplanationStatus.NOT_APPLICABLE
    evidence: list[Evidence] = Field(default_factory=list)
    audit: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def _no_leakage(self) -> "ArgDoc":
        """时间规则：证据必须早于 as_of。live 比时间戳，replay 比日期。"""
        for e in self.evidence:
            if not publish_before(e.publish_time, self.as_of):
                raise ValueError(
                    f"证据 {e.id} 的 publish_time={e.publish_time} 不早于 as_of={self.as_of}，属未来信息"
                )
        return self

    def evidence_map(self) -> dict[str, Evidence]:
        return {e.id: e for e in self.evidence}

    def dangling_evidence(self) -> list[str]:
        """引用了不存在的 evidence_id（幻觉），必须为空。"""
        known = set(self.evidence_map())
        return [eid for c in self.claims for eid in c.evidence if eid not in known]