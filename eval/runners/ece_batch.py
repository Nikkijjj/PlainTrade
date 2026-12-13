"""单独跑 30 道 ECE 题，把回答和事后 20 日对照记下来。不并进 100 题成绩单。"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from config.settings import settings
from data import db
from eval.forward import eligible, forward_match
from eval.metrics.calibration import ece
from eval.scorecard import load_cases

_ROOT = Path(__file__).resolve().parents[2]
_CASES = Path(__file__).resolve().parents[1] / "cases" / "ece.yaml"


def run_ece(out_path: Path | None = None, run=None) -> dict:
    assert settings.mode == "replay", "评估必须停在 replay"
    if run is None:
        from pipeline.run import run as pipeline_run
        run = pipeline_run
    cases = load_cases(_CASES)
    dest = out_path or (_ROOT / "results" / "ece_run.jsonl")
    dest.parent.mkdir(parents=True, exist_ok=True)
    done = {}
    if dest.exists():
        for line in dest.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                done[row["id"]] = row
    with dest.open("a", encoding="utf-8") as handle:
        for case in cases:
            if case["id"] in done:
                print("skip", case["id"], flush=True)
                continue
            print(case["id"], flush=True)
            brief = run(case["input"], case["as_of"])
            row = _row(case, brief)
            done[case["id"]] = row
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
    rows = [done[case["id"]] for case in cases]
    return {"rows": rows, "ece": _summarize(rows), "path": str(dest)}


def _row(case, brief) -> dict:
    audit = brief.audit or {}
    stance = audit.get("stance") or ""
    code = audit.get("code") or case.get("code")
    confidence = audit.get("confidence")
    matched = forward_match(code, case["as_of"], stance)
    window = _window(code, case["as_of"])
    return {
        "id": case["id"],
        "input": case["input"],
        "as_of": case["as_of"],
        "code": code or "",
        "task": brief.task,
        "stance": stance,
        "confidence": confidence,
        "explanation": audit.get("explanation_status") or "",
        "one_liner": brief.one_liner or "",
        "why": [point.point for point in brief.why],
        "eligible": bool(eligible(brief.task, stance) and matched is not None),
        "forward_match": matched,
        "forward_return": window.get("ret"),
        "forward_start": window.get("start"),
        "forward_end": window.get("end"),
    }


def _window(code: str | None, as_of: str) -> dict:
    if not code:
        return {}
    start = as_of[:10]
    end = (date.fromisoformat(start) + timedelta(days=45)).isoformat()
    frame = db.series(code, start, end, adj="qfq")
    if frame is None or frame.empty or len(frame) < 21:
        return {}
    first = float(frame["close"].iloc[0])
    last = float(frame["close"].iloc[20])
    if first == 0:
        return {}
    return {
        "start": str(frame["date"].iloc[0]),
        "end": str(frame["date"].iloc[20]),
        "ret": round(last / first - 1, 4),
    }


def _summarize(rows: list[dict]) -> dict:
    used = [row for row in rows if row["eligible"] and row["confidence"] is not None]
    if not used:
        return {"value": None, "n": 0}
    value = ece([float(row["confidence"]) for row in used],
                [int(row["forward_match"]) for row in used])
    return {"value": round(value, 4), "n": len(used)}


if __name__ == "__main__":
    result = run_ece()
    print("ece", result["ece"], flush=True)
    print("ece done", flush=True)
