"""图表样本直接调用 plan 和 confirm，并与永远出图、永远不出图对照。"""
from __future__ import annotations

import json
from pathlib import Path

from adapt.chart import confirm, plan
from contracts.argdoc import ArgDoc

CASES = Path(__file__).resolve().parent / "cases" / "chart_cases.json"


def load_cases(path: Path | None = None) -> list[dict]:
    return json.loads((path or CASES).read_text(encoding="utf-8"))


def _series(raw: dict | None) -> dict | None:
    if raw is None:
        return None
    data = dict(raw)
    if "close_n" in data:
        data["close"] = list(range(int(data.pop("close_n"))))
    if "benchmark_n" in data:
        data["benchmark"] = list(range(int(data.pop("benchmark_n"))))
    return data


def decide(case: dict, policy: str) -> dict:
    spec = plan(ArgDoc.model_validate(case["argdoc"]))
    if policy == "never":
        return {"decision": "skip", "need_type": "no_attribution", "caption": ""}
    if policy == "always" and spec.decision.value == "skip":
        return {"decision": "emit", "need_type": "trend", "caption": "强制出图"}
    data = _series(case.get("data"))
    if policy == "selective" and data is not None and spec.decision.value == "emit":
        spec = confirm(spec, data)
    return {
        "decision": spec.decision.value,
        "need_type": spec.need_type.value,
        "caption": spec.caption or "",
    }


def _faults(case: dict, got: dict) -> dict[str, int]:
    expect = case["expect_decision"]
    emitted = got["decision"] == "emit"
    false_emit = int(emitted and expect == "skip")
    false_skip = int((not emitted) and expect == "emit")
    type_error = 0
    if emitted and expect == "emit":
        need = case.get("expect_need")
        caption = case.get("caption_contains") or ""
        if (need and got["need_type"] != need) or (caption and caption not in got["caption"]):
            type_error = 1
    return {"false_emit": false_emit, "false_skip": false_skip, "type_error": type_error}


def run_suite(cases: list[dict] | None = None) -> dict:
    rows = list(cases if cases is not None else load_cases())
    summary: dict = {}
    details = []
    for policy in ("selective", "always", "never"):
        totals = {"false_emit": 0, "false_skip": 0, "type_error": 0, "n": len(rows)}
        for case in rows:
            got = decide(case, policy)
            faults = _faults(case, got)
            for key in ("false_emit", "false_skip", "type_error"):
                totals[key] += faults[key]
            if policy == "selective":
                details.append({
                    "id": case["id"],
                    "ok": not any(faults.values()),
                    "detail": f"{got['decision']}/{got['need_type']}",
                })
        summary[policy] = totals
    summary["details"] = details
    return summary
