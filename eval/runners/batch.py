"""Replay 下写出成绩单。边界题不进入原来五项的分母，也不跑朴素 prompt。"""
from __future__ import annotations

import csv
from pathlib import Path

from config.settings import settings
from eval.chart_suite import run_suite
from eval.forward import eligible, forward_match
from eval.scorecard import build, load_cases

_ROOT = Path(__file__).resolve().parents[2]
_CASES = Path(__file__).resolve().parents[1] / "cases"


def run_batch(conditions=None, codes=None, dates=None, *,
              out_dir: Path | None = None, run=None, judgements=None,
              outcome_fn=None) -> dict:
    """conditions/codes/dates 保留给旧接口，这张成绩单不按它们重跑模型。"""
    assert settings.mode == "replay", "评估必须停在 replay"
    if run is None:
        from pipeline.run import run as pipeline_run
        run = pipeline_run
    golden = load_cases(_CASES / "golden.yaml")
    behavior = load_cases(_CASES / "behavior.yaml")
    if len(golden) != 15:
        raise AssertionError("原五项只在 golden 15 题上计算")
    golden_briefs = [run(case["input"], case["as_of"]) for case in golden]
    behavior_briefs = [run(case["input"], case["as_of"]) for case in behavior]
    outcomes = _outcomes(golden, golden_briefs, outcome_fn)
    score_rows, case_rows = build(
        golden, golden_briefs, behavior, behavior_briefs,
        judgements, outcomes, run_suite())
    dest = Path(out_dir) if out_dir else _ROOT / "results"
    dest.mkdir(parents=True, exist_ok=True)
    _write(dest / "scorecard.csv", score_rows)
    _write(dest / "cases.csv", case_rows)
    return {"scorecard": score_rows, "cases": case_rows, "dir": str(dest)}


def _outcomes(cases, briefs, outcome_fn) -> dict[str, int]:
    found = {}
    for case, brief in zip(cases, briefs):
        stance = (brief.audit or {}).get("stance")
        if not eligible(brief.task, stance):
            continue
        code = (brief.audit or {}).get("code") or case.get("code")
        got = (outcome_fn(brief, case) if outcome_fn is not None
               else forward_match(code, case["as_of"], stance))
        if got is not None:
            found[case["id"]] = int(got)
    return found


def _write(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields = list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: _cell(row[key]) for key in fields})


def _cell(value):
    if value is None or value == "":
        return ""
    if isinstance(value, float):
        return f"{value:.4f}"
    return value
