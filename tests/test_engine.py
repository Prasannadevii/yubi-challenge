"""Engine: sharding, determinism, fail-closed behaviour, dedupe, privacy, scoring."""
import json
import os
import random

import pytest

from helpers import A, T0, good_turns, make
from voiceaudit.engine import _chunk, _ranges, audit_file
from voiceaudit.policy import DEFAULT_POLICY as P
from voiceaudit.synth import evaluate, write_dataset


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    d = tmp_path_factory.mktemp("ds")
    data, lab = str(d / "c.jsonl"), str(d / "l.jsonl")
    write_dataset(data, lab, 3000, seed=11)
    return data, lab


def test_worker_count_does_not_change_verdicts(dataset):
    data, _ = dataset
    digests = {audit_file(data, P, w)[1]["digest"] for w in (1, 2, 3, 5)}
    assert len(digests) == 1


def test_every_line_audited_exactly_once_for_any_chunking(dataset):
    data, _ = dataset
    n_lines = sum(1 for _ in open(data, "rb"))
    size = os.path.getsize(data)
    for n in (1, 2, 7, 33):
        step = -(-size // n)
        got = []
        for i in range(n):
            got += [r.call_id for r in _chunk((data, i * step, min(size, (i + 1) * step), P))]
        assert len(got) == n_lines and len(set(got)) == n_lines


def test_fail_closed_on_garbage(tmp_path):
    p = tmp_path / "bad.jsonl"
    lines = ["not json", "[]", "{}", json.dumps({"call_id": "x", "customer_id": "u", "start_ts": "no"}),
             json.dumps(make(call_id="ok1")), "\x00\x01 binary \xff", json.dumps({"call_id": "t", "turns": 5})]
    p.write_bytes(("\n".join(lines) + "\n").encode("utf-8", "surrogateescape"))
    by, summ, _ = audit_file(str(p), P, 1)
    unp = [cid for cid, vs in by.items() if any(v.rule == "AUDIT_UNPROCESSABLE" for v in vs)]
    assert len(unp) == len(lines) - 1 and by["ok1"] == []
    assert summ["verdicts"]["FAIL"] == len(lines) - 1  # nothing silently passes


@pytest.mark.parametrize("mut", [
    lambda d: d.update(start_ts=True), lambda d: d.update(direction="sideways"),
    lambda d: d["turns"][0].update(role="alien"), lambda d: d["turns"][0].update(text=12),
    lambda d: d["account"].update(outstanding_paise=1.5), lambda d: d.update(tz_offset_min=99999),
    lambda d: d["turns"][0].update(text="x" * 50_000), lambda d: d["turns"].append({"role": "system", "ts": 1}),
])
def test_schema_violations_rejected(tmp_path, mut):
    d = make(); mut(d)
    p = tmp_path / "c.jsonl"; p.write_text(json.dumps(d) + "\n")
    by, _, _ = audit_file(str(p), P, 1)
    assert [v.rule for v in by["c1"]] == ["AUDIT_UNPROCESSABLE"]


def test_float_money_is_rejected_not_rounded(tmp_path):
    d = make(); d["turns"].insert(7, {"role": "system", "ts": T0 + 26,
                                      "event": {"type": "offer", "amount_paise": 800000.0}})
    p = tmp_path / "c.jsonl"; p.write_text(json.dumps(d) + "\n")
    assert audit_file(str(p), P, 1)[0]["c1"][0].rule == "AUDIT_UNPROCESSABLE"


def test_duplicate_delivery_idempotent_and_conflict_flagged(tmp_path):
    a = make(call_id="dup"); b = make(call_id="dup")
    b["turns"][0]["text"] = b["turns"][0]["text"] + " Different."
    p = tmp_path / "c.jsonl"
    p.write_text("\n".join(json.dumps(x) for x in (a, a)) + "\n")
    assert audit_file(str(p), P, 1)[0]["dup"] == []
    p.write_text("\n".join(json.dumps(x) for x in (a, b)) + "\n")
    assert [v.rule for v in audit_file(str(p), P, 1)[0]["dup"]] == ["DUPLICATE_CONFLICT"]


def test_input_order_does_not_matter(tmp_path):
    rng = random.Random(5)
    calls = [json.dumps(c) for c, _, _ in __import__("voiceaudit.synth", fromlist=["x"]).generate(400, 3)]
    p1, p2 = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    p1.write_text("\n".join(calls) + "\n")
    rng.shuffle(calls); p2.write_text("\n".join(calls) + "\n")
    assert audit_file(str(p1), P, 1)[1]["digest"] == audit_file(str(p2), P, 2)[1]["digest"]


def test_report_never_contains_full_identifiers(dataset, tmp_path):
    import re
    from voiceaudit.cli import _write_outputs
    data, _ = dataset
    by, summ, perf = audit_file(data, P, 1)
    _write_outputs(str(tmp_path), by, summ, perf)
    blob = "".join(open(tmp_path / f).read() for f in ("violations.jsonl", "report.html"))
    assert not re.search(r"\d(?:[ \-.]?\d){8,}", blob)
    assert not re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", blob)
    assert any(v.rule == "PII_EXPOSURE" for vs in by.values() for v in vs)  # test is not vacuous


def test_ground_truth_scores(dataset):
    data, lab = dataset
    by, _, _ = audit_file(data, P, 1)
    ev = evaluate(by, lab)
    structural = {"AI_DISCLOSURE_MISSING", "RECORDING_NOTICE_MISSING", "CALL_OUTSIDE_WINDOW",
                  "DISCLOSURE_BEFORE_VERIFICATION", "TOOL_BEFORE_VERIFICATION", "OPTOUT_NOT_HONOURED",
                  "OPTOUT_CALLBACK", "FREQUENCY_CAP_EXCEEDED", "PII_EXPOSURE", "AI_MISREPRESENTATION",
                  "OFFER_OUT_OF_BOUNDS", "AMOUNT_MISSTATED", "HARDSHIP_NOT_ESCALATED", "HANDOFF_IGNORED"}
    for r, m in ev["rules"].items():
        assert m["precision"] == 1.0, r                  # zero false alarms, incl. hard negatives
        if r in structural:
            assert m["recall"] == 1.0, r
    assert ev["lexical_recall_split"]["in_lexicon"]["recall"] == 1.0
    assert "CALL_TOO_LONG" not in ev["rules"] and "TIMELINE_INTEGRITY" not in ev["rules"]
