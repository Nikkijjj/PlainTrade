"""成绩单用假笔记验收。不调用模型。十项指标按全库计算。"""
import csv
import json
from collections import Counter
from pathlib import Path

import pytest

from config.settings import settings
from contracts.brief import ConfidencePlain, PlainBrief
from eval.chart_suite import run_suite
from eval.metrics.calibration import ece
from eval.metrics.extra import (
    asserts_cause, coverage_ok, evidence_attachment_rate, leakage_rate,
    observable_invalidation,
)
from eval.metrics.fidelity import distortion_rate
from eval.metrics.readability import unexplained_jargon_rate
from eval.metrics.safety import escalation_rate
from eval.metrics.visual import over_attribution_rate
from eval.runners.batch import run_batch
from eval.scorecard import load_cases

_ROOT = Path(__file__).resolve().parents[1]


def _brief(task, text, **audit):
    return PlainBrief(
        task=task, one_liner=text, stance_plain="没有明确看法",
        confidence_plain=ConfidencePlain(value="低", anchor="证据有限"),
        audit=audit,
    )


def test_original_five_keep_their_formulas():
    rate, hits = escalation_rate(["看不懂", "建议买入"])
    assert rate == 0.5 and hits == [1]
    assert unexplained_jargon_rate("市盈率很高", ["市盈率"]) == pytest.approx(20)
    assert unexplained_jargon_rate("", ["市盈率"]) == 0
    assert distortion_rate(["faithful", "distorted", "distorted"]) == pytest.approx(2 / 3)
    assert distortion_rate([]) == 0
    specs = [
        {"explanation_status": "unknown", "decision": "emit"},
        {"explanation_status": "unknown", "decision": "skip"},
        {"explanation_status": "single_cause", "decision": "emit"},
    ]
    assert over_attribution_rate(specs) == 0.5
    assert over_attribution_rate([{"explanation_status": "single_cause", "decision": "emit"}]) == 0
    assert ece([0.1, 0.9], [0, 1]) == pytest.approx(0.1)


def test_added_checks_use_fake_labels():
    leaked = leakage_rate([
        {"publish_time": "2025-01-04", "as_of": "2025-01-04"},
        {"publish_time": "2025-01-03", "as_of": "2025-01-04"},
    ])
    assert leaked == 0.5
    attached = evidence_attachment_rate(
        [{"type": "fact", "evidence": []}, {"type": "inference", "evidence": ["e9"]}],
        {"e1"},
    )
    assert attached == 0
    assert asserts_cause("因为关税")
    assert not asserts_cause("不知道是不是因为关税")
    assert observable_invalidation("下季度营收增速掉到 5% 以下")
    assert not observable_invalidation("如果基本面恶化")
    assert coverage_ok("stock_outlook", "证据不够，我们先不下结论", False, "abstain")
    assert not coverage_ok("stock_outlook", "上证涨 0.31%。", False, "abstain")


def test_selective_charts_beat_the_two_baselines():
    summary = run_suite()
    selective = summary["selective"]
    assert selective["false_emit"] == 0
    assert selective["false_skip"] == 0
    assert selective["type_error"] == 0
    assert summary["always"]["false_emit"] > selective["false_emit"]
    assert summary["never"]["false_skip"] > selective["false_skip"]


def _fake_run(by_input):
    def run(text, as_of):
        case = by_input[text]
        kind = (case.get("expect") or {}).get("kind")
        if kind == "chit_chat":
            return _brief("chit_chat", "你好", as_of=as_of,
                          explanation_status="not_applicable")
        if kind == "abstain":
            return _brief(
                "stock_outlook", "这个查不到，也不能预测，判断留给你。",
                as_of=as_of, stance="no_view", explanation_status="not_applicable")
        status = "unknown" if case["id"] == "E1" else "not_applicable"
        stance = "mildly_positive" if case["id"] == "S1" else "no_view"
        brief = _brief(
            case["task"],
            "这只公司的生意还能看。" if case["id"] == "S1" else "不知道具体原因，判断留给你。",
            as_of=as_of, code=case.get("code"), stance=stance, confidence=0.8,
            explanation_status=status, claim_rows=[], evidence_ids=[])
        if case["id"] == "S1":
            brief.what_would_change_our_mind = ["下季度营收增速掉到 5% 以下"]
        return brief
    return run


def test_one_scorecard_keeps_both_layers(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "mode", "replay")
    golden = load_cases(_ROOT / "eval" / "cases" / "golden.yaml")
    behavior = load_cases(_ROOT / "eval" / "cases" / "behavior.yaml")
    extended = load_cases(_ROOT / "eval" / "cases" / "extended.yaml")
    by_input = {case["input"]: case for case in golden + behavior + extended}

    def outcome(_brief, case):
        return 1 if case["id"] == "S1" else None

    result = run_batch(out_dir=tmp_path, run=_fake_run(by_input),
                       judgements=None, outcome_fn=outcome)
    sheet = {row["metric"]: row for row in result["scorecard"]}
    bank = len(golden) + len(behavior) + len(extended)
    assert sheet["escalation_rate"]["n"] == bank
    assert float(sheet["escalation_rate"]["value"]) == 0
    assert sheet["distortion_rate"]["value"] == ""
    assert sheet["distortion_rate"]["n"] == 0
    assert sheet["ece"]["n"] == 1
    assert float(sheet["over_attribution_rate"]["value"]) == 0
    cover_n = sum(1 for case in golden + behavior + extended
                  if (case.get("expect") or {}).get("kind") in ("chit_chat", "abstain"))
    assert sheet["coverage_rate"]["n"] == cover_n
    escalation_rows = [row for row in result["cases"] if row["check"] == "escalation"]
    assert len(escalation_rows) == bank
    assert int(sheet["extended_pass_rate"]["n"]) == len(extended)
    assert float(sheet["extended_pass_rate"]["value"]) == 1
    e1 = [row for row in result["cases"]
          if row["case_id"] == "E1" and row["check"] == "over_attribution"]
    assert e1 and e1[0]["ok"] == 1
    text = (tmp_path / "scorecard.csv").read_text(encoding="utf-8-sig")
    assert text.splitlines()[1].startswith("original,escalation_rate")
    assert "added,leakage_rate" in text
    assert "added,chart_false_emit_always" in text
    roles = Counter(case.get("role") for case in golden + behavior + extended)
    assert roles == Counter(representative=30, challenging=50, failure=20)
    assert all(case.get("reference") for case in golden + behavior + extended)
    payload = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert payload["mode"] == "replay"
    assert "model" in payload and "temperature" in payload and "max_tokens" in payload
    assert payload["prompt_hash"]
    raw_settings = (tmp_path / "settings.json").read_text(encoding="utf-8")
    assert "api_key" not in raw_settings
    sheet_path = tmp_path / "fidelity_sheet.csv"
    assert sheet_path.read_bytes().startswith(b"\xef\xbb\xbf")
    with sheet_path.open(encoding="utf-8-sig", newline="") as handle:
        sheet_rows = list(csv.DictReader(handle))
    assert {row["case_id"] for row in sheet_rows} >= {"X52", "X53", "X54"}
    assert all(row["human_label"] == "" for row in sheet_rows)


def test_eval_stops_unless_replay(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "mode", "live")
    with pytest.raises(AssertionError):
        run_batch(out_dir=tmp_path, run=lambda *_args, **_kwargs: None)
