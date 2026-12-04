"""JSON + self-contained HTML reporting (no external assets)."""
from __future__ import annotations

import hashlib
import html
import json

from .models import SEV_NAMES, Violation
from .rules import RULES


def verdict(vs) -> str:
    sev = max((v.severity for v in vs), default=0)
    return "FAIL" if sev >= 2 else "REVIEW" if sev == 1 else "PASS"


def violations_digest(vs: list[Violation]) -> str:
    h = hashlib.sha256()
    for v in sorted(vs, key=Violation.sort_key):
        h.update(json.dumps(v.to_dict(), sort_keys=True).encode())
        h.update(b"\n")
    return h.hexdigest()


def summarize(total: int, by_call: dict[str, list[Violation]]) -> dict:
    per_rule: dict[str, int] = {}
    verdicts = {"PASS": 0, "REVIEW": 0, "FAIL": 0}
    flat: list[Violation] = []
    for vs in by_call.values():
        flat += vs
        for r in {v.rule for v in vs}:
            per_rule[r] = per_rule.get(r, 0) + 1
    verdicts["FAIL"] = sum(1 for vs in by_call.values() if verdict(vs) == "FAIL")
    verdicts["REVIEW"] = sum(1 for vs in by_call.values() if verdict(vs) == "REVIEW")
    verdicts["PASS"] = total - verdicts["FAIL"] - verdicts["REVIEW"]
    return {"calls_audited": total, "verdicts": verdicts,
            "calls_per_rule": dict(sorted(per_rule.items())),
            "violation_count": len(flat), "digest": violations_digest(flat)}


def render_html(summary: dict, sample: list[Violation], perf: dict) -> str:
    e = html.escape
    rows = "".join(
        f"<tr><td>{e(r)}</td><td>{n}</td><td>{e(RULES.get(r, (0, ''))[1])}</td></tr>"
        for r, n in summary["calls_per_rule"].items())
    ex = "".join(
        f"<tr><td>{e(v.call_id)}</td><td>{e(v.rule)}</td><td>{SEV_NAMES[v.severity]}</td>"
        f"<td>{v.turn}</td><td>{e(v.message)}</td><td><code>{e(v.evidence)}</code></td></tr>"
        for v in sample[:200])
    vd = summary["verdicts"]
    return f"""<!doctype html><meta charset="utf-8"><title>Voice agent audit</title>
<style>body{{font:14px system-ui;margin:2rem;max-width:1100px}}table{{border-collapse:collapse;width:100%;margin:1rem 0}}
td,th{{border:1px solid #ccc;padding:4px 8px;text-align:left}}th{{background:#f3f3f3}}
.FAIL{{color:#b00020}}.REVIEW{{color:#a66b00}}.PASS{{color:#0a7d2c}}</style>
<h1>Voice agent audit</h1>
<p>{summary['calls_audited']:,} calls &mdash; <b class=PASS>{vd['PASS']:,} PASS</b>,
<b class=REVIEW>{vd['REVIEW']:,} REVIEW</b>, <b class=FAIL>{vd['FAIL']:,} FAIL</b>.
Throughput {perf.get('calls_per_sec', 0):,.0f} calls/s. Digest <code>{summary['digest'][:16]}</code></p>
<h2>Calls per rule</h2><table><tr><th>Rule</th><th>Calls</th><th>Invariant</th></tr>{rows}</table>
<h2>Sample findings (PII redacted)</h2>
<table><tr><th>Call</th><th>Rule</th><th>Severity</th><th>Turn</th><th>Message</th><th>Evidence</th></tr>{ex}</table>"""
