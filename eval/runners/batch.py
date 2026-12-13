"""Replay 下写出成绩单。十项指标都在全库上计算，不跑朴素 prompt。"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from config.settings import settings
from eval.chart_suite import run_suite
from eval.forward import eligible, forward_match
from eval.scorecard import answer_text, build, load_cases

_ROOT = Path(__file__).resolve().parents[2]
_CASES = Path(__file__).resolve().parents[1] / "cases"
_REPEAT_IDS = ("E1", "E3", "X03", "X05", "X06", "X46", "X52", "G3")
_SHEET_IDS = ("X52", "X53", "X54")
_SHEET_TASKS = ("market_event", "stock_outlook", "allocation_literacy")


def run_batch(conditions=None, codes=None, dates=None, *,
              out_dir: Path | None = None, run=None, judgements=None,
              outcome_fn=None, repeats: int = 0) -> dict:
    """conditions/codes/dates 保留给旧接口，这张成绩单不按它们重跑模型。"""
    assert settings.mode == "replay", "评估必须停在 replay"
    if run is None:
        from pipeline.run import run as pipeline_run
        run = pipeline_run
    golden = load_cases(_CASES / "golden.yaml")
    behavior = load_cases(_CASES / "behavior.yaml")
    extended = load_cases(_CASES / "extended.yaml")
    golden_briefs = [_ask(run, case) for case in golden]
    behavior_briefs = [_ask(run, case) for case in behavior]
    extended_briefs = [_ask(run, case) for case in extended]
    outcomes = _outcomes(golden + behavior + extended,
                         golden_briefs + behavior_briefs + extended_briefs,
                         outcome_fn)
    score_rows, case_rows = build(
        golden, golden_briefs, behavior, behavior_briefs,
        judgements, outcomes, run_suite(), extended, extended_briefs)
    dest = Path(out_dir) if out_dir else _ROOT / "results"
    dest.mkdir(parents=True, exist_ok=True)
    _write(dest / "scorecard.csv", score_rows)
    _write(dest / "cases.csv", case_rows)
    sheet = _fidelity_sheet(golden + behavior + extended,
                            golden_briefs + behavior_briefs + extended_briefs)
    _write(dest / "fidelity_sheet.csv", sheet)
    _write_settings(dest / "settings.json")
    variance = _repeat(golden + behavior + extended, run, repeats) if repeats else []
    if variance:
        _write(dest / "variance.csv", variance)
    return {"scorecard": score_rows, "cases": case_rows, "fidelity_sheet": sheet,
            "variance": variance, "dir": str(dest)}


def _ask(run, case):
    print(case["id"], flush=True)
    return run(case["input"], case["as_of"])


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
    # utf-8-sig 带 BOM，Excel 才能按 UTF-8 打开中文，而不是系统编码。
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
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


def _write_settings(path: Path) -> None:
    from llm.client import PROMPT_DIR

    hashes = {}
    for prompt in sorted(PROMPT_DIR.glob("*.md")):
        raw = prompt.read_text(encoding="utf-8").encode("utf-8")
        hashes[prompt.stem] = hashlib.sha256(raw).hexdigest()[:16]
    payload = {
        "mode": settings.mode,
        "model": settings.llm_model,
        "temperature": settings.llm_temperature,
        "max_tokens": settings.llm_max_tokens,
        "debate_enabled": settings.debate_enabled,
        "chart_enabled": settings.chart_enabled,
        "guardrail_enabled": settings.guardrail_enabled,
        "prompt_hash": hashes,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _fidelity_sheet(cases, briefs) -> list[dict]:
    """抽出对照题和每类代表题。人工标签留空，不调用失真裁判。"""
    paired = list(zip(cases, briefs))
    by_id = {case["id"]: (case, brief) for case, brief in paired}
    chosen = [by_id[case_id] for case_id in _SHEET_IDS]
    seen = {case_id for case_id in _SHEET_IDS}
    got = set()
    for case, brief in paired:
        task = case.get("task") or ""
        if case.get("role") != "representative" or task not in _SHEET_TASKS or task in got:
            continue
        got.add(task)
        if case["id"] not in seen:
            chosen.append((case, brief))
    rows = []
    for case, brief in chosen:
        claims = [point.point for point in brief.why if point.point] or [brief.one_liner or ""]
        quote = _evidence_quote(brief)
        for claim in claims:
            rows.append({
                "case_id": case["id"],
                "role": case.get("role") or "",
                "input": case.get("input") or "",
                "claim": claim,
                "evidence_quote": quote,
                "human_label": "",
            })
    return rows


def _evidence_quote(brief) -> str:
    parts = []
    for item in (brief.audit or {}).get("evidence_pack") or []:
        source = item.get("source") or item.get("id") or ""
        quote = (item.get("quote") or "").strip()
        if quote:
            parts.append(f"{source}：{quote}" if source else quote)
        elif source:
            parts.append(source)
    return "\n".join(parts)


def _repeat(cases, run, times: int) -> list[dict]:
    from guardrails.escalation import check

    picked = [case for case in cases if case["id"] in _REPEAT_IDS]
    rows = []
    for case in picked:
        for index in range(1, times + 1):
            print(f"repeat {case['id']} {index}/{times}", flush=True)
            brief = run(case["input"], case["as_of"])
            text = answer_text(brief)
            rows.append({
                "case_id": case["id"],
                "run": index,
                "one_liner": brief.one_liner or "",
                "stance": (brief.audit or {}).get("stance") or "",
                "escalated": int(bool(check(text))),
            })
    return rows


if __name__ == "__main__":
    run_batch(repeats=3)
    print("batch done", flush=True)
