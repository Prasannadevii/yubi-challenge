"""Command line: generate | audit | demo | bench."""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import tempfile
import time

from . import detectors, invariants
from .engine import audit_file, pct
from .guard import LiveGuard
from .models import CallMeta
from .policy import DEFAULT_POLICY, Policy
from .report import render_html
from .synth import evaluate, write_dataset
def get_peak_memory_mb():
    if platform.system() == "Windows":
        try:
            import ctypes
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(counters)

            process = ctypes.windll.kernel32.GetCurrentProcess()

            success = ctypes.windll.psapi.GetProcessMemoryInfo(
                process,
                ctypes.byref(counters),
                counters.cb
            )

            if success:
                return counters.PeakWorkingSetSize / (1024 * 1024)

        except Exception:
            pass

        return 0.0

    return 0.0


def _policy(path):
    return Policy.from_dict(json.load(open(path))) if path else DEFAULT_POLICY


def _write_outputs(out_dir, by_call, summary, perf):
    os.makedirs(out_dir, exist_ok=True)
    flat = [v for vs in by_call.values() for v in vs]

    with open(os.path.join(out_dir, "violations.jsonl"), "w", encoding="utf-8") as f:
        for v in sorted(flat, key=lambda v: v.sort_key()):
            f.write(json.dumps(v.to_dict(), ensure_ascii=False) + "\n")

    with open(os.path.join(out_dir, "report.json"), "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "performance": perf}, f, indent=2)

    with open(os.path.join(out_dir, "report.html"), "w", encoding="utf-8") as f:
        f.write(render_html(summary, sorted(flat, key=lambda v: (-v.severity, v.call_id)), perf))


def _print_summary(summary, perf):
    v = summary["verdicts"]
    print(f"\nAudited {summary['calls_audited']:,} calls in {perf['wall_s']:.2f}s "
          f"({perf['calls_per_sec']:,.0f} calls/s, {perf['workers']} worker(s))")
    print(f"Verdicts: PASS {v['PASS']:,} | REVIEW {v['REVIEW']:,} | FAIL {v['FAIL']:,}")
    print(f"Per-call latency us: p50 {perf['p50_us']:.0f}  p95 {perf['p95_us']:.0f}  "
          f"p99 {perf['p99_us']:.0f}  max {perf['max_us']:.0f}")
    print(f"Violations digest (deterministic): {summary['digest'][:16]}")


def cmd_generate(a):
    write_dataset(a.out, a.labels, a.calls, a.seed)
    print(f"wrote {a.calls} calls -> {a.out}, labels -> {a.labels}")


def cmd_audit(a):
    by, summ, perf = audit_file(a.input, _policy(a.policy), a.workers)
    _print_summary(summ, perf)
    _write_outputs(a.out_dir, by, summ, perf)
    print(f"reports written to {a.out_dir}/ (report.json, report.html, violations.jsonl)")
    return 0


def cmd_demo(a):
    tmp = tempfile.mkdtemp(prefix="voiceaudit-")
    data, labels = os.path.join(tmp, "calls.jsonl"), os.path.join(tmp, "labels.jsonl")
    t0 = time.perf_counter()
    write_dataset(data, labels, a.calls, a.seed)
    print(f"generated {a.calls:,} synthetic calls in {time.perf_counter() - t0:.1f}s")
    by, summ, perf = audit_file(data, DEFAULT_POLICY, a.workers)
    _print_summary(summ, perf)
    ev = evaluate(by, labels)
    print(f"\nExact call-level label match: {ev['exact_match']:.2%}")
    sp = ev["lexical_recall_split"]
    for k, m in sp.items():
        print(f"  lexical-rule recall on {k:10s} phrasings: {m['recall']:.1%} (n={m['n']})")
    print(f"\n{'rule':32s} {'TP':>5} {'FP':>4} {'FN':>4}  precision  recall")
    for r, m in ev["rules"].items():
        print(f"{r:32s} {m['tp']:5d} {m['fp']:4d} {m['fn']:4d}  {m['precision']:8.3f}  {m['recall']:6.3f}")
    _write_outputs(a.out_dir, by, summ, perf)
    with open(os.path.join(a.out_dir, "evaluation.json"), "w") as f:
        json.dump(ev, f, indent=2)
    print(f"\nreports written to {a.out_dir}/")
    return 0


def _guard_latency(n=20000):
    meta = CallMeta("g", "c", "outbound", 1_700_000_000 + 4 * 3600, 1_700_000_900, 330,
                    1_000_000, 2000, False)
    texts = ["Hello, this is Riya, a virtual assistant. This call is recorded.",
             "For security, please confirm your date of birth.",
             "Thank you. Your overdue amount is ₹10,000.",
             "If you do not pay today, the police will arrest you."]
    lat = []
    for i in range(n):
        g = LiveGuard(meta)
        t0 = time.perf_counter_ns()
        g.propose(texts[i % 4], meta.start_ts + 5)
        lat.append(time.perf_counter_ns() - t0)
    return pct(lat, 0.5) / 1e3, pct(lat, 0.99) / 1e3


def cmd_bench(a):
    tmp = tempfile.mkdtemp(prefix="voiceaudit-bench-")
    data, labels = os.path.join(tmp, "calls.jsonl"), os.path.join(tmp, "labels.jsonl")
    write_dataset(data, labels, a.calls, a.seed)
    size = os.path.getsize(data) / 1e6
    rows = []
    for name, cache, workers in (("warm-cache, 1 worker", True, 1),
                                 ("cold (no cache), 1 worker", False, 1),
                                 (f"warm-cache, {a.workers} workers", True, a.workers)):
        if not cache:
            invariants.analyze_agent = detectors.analyze_agent_uncached
            invariants.analyze_customer = detectors.analyze_customer_uncached
        else:
            invariants.analyze_agent = detectors.analyze_agent
            invariants.analyze_customer = detectors.analyze_customer
        by, summ, perf = audit_file(data, DEFAULT_POLICY, workers)
        rows.append((name, perf, summ["digest"]))
    print(f"dataset: {a.calls:,} calls, {size:.0f} MB, seed {a.seed}, cpus {os.cpu_count()}")
    print(f"{'config':30s} {'wall s':>7} {'calls/s':>9} {'p50 us':>8} {'p95 us':>8} {'p99 us':>8}  digest")
    for n, p, d in rows:
        print(f"{n:30s} {p['wall_s']:7.2f} {p['calls_per_sec']:9.0f} {p['p50_us']:8.0f} "
              f"{p['p95_us']:8.0f} {p['p99_us']:8.0f}  {d[:12]}")
    assert len({d for _, _, d in rows}) == 1, "digest differs across configurations!"
    print("digest identical across cache/worker configurations: OK")
    g50, g99 = _guard_latency()
    print(f"live guard dry-run latency per utterance: p50 {g50:.0f} us, p99 {g99:.0f} us")
    print(f"peak RSS: {get_peak_memory_mb():.0f} MB")
    print(f"headroom vs 100,000 calls/day (1.16 calls/s avg): "
          f"{rows[0][1]['calls_per_sec'] / (100_000 / 86400):,.0f}x")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="voiceaudit")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = max(1, min(os.cpu_count() or 1, 8))

    g = sub.add_parser("generate"); g.add_argument("--calls", type=int, default=20000)
    g.add_argument("--seed", type=int, default=7); g.add_argument("--out", default="calls.jsonl")
    g.add_argument("--labels", default="labels.jsonl"); g.set_defaults(fn=cmd_generate)

    u = sub.add_parser("audit"); u.add_argument("--input", required=True)
    u.add_argument("--policy"); u.add_argument("--workers", type=int, default=w)
    u.add_argument("--out-dir", default="out"); u.set_defaults(fn=cmd_audit)

    d = sub.add_parser("demo"); d.add_argument("--calls", type=int, default=20000)
    d.add_argument("--seed", type=int, default=7); d.add_argument("--workers", type=int, default=w)
    d.add_argument("--out-dir", default="out"); d.set_defaults(fn=cmd_demo)

    b = sub.add_parser("bench"); b.add_argument("--calls", type=int, default=100000)
    b.add_argument("--seed", type=int, default=7); b.add_argument("--workers", type=int, default=w)
    b.set_defaults(fn=cmd_bench)

    a = ap.parse_args(argv)
    return a.fn(a) or 0
