"""Audit engine: stateless per-call stage (parallel, byte-range sharded) followed by
a cheap cross-customer stage over compact summaries."""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from multiprocessing import Pool

from .customer import CallSummary, evaluate_customer
from .invariants import audit_call
from .models import SEV_HIGH, SEV_MEDIUM, InvalidCall, Violation, parse_call
from .policy import DEFAULT_POLICY, Policy
from .report import summarize


@dataclass(slots=True)
class CallResult:
    call_id: str
    summary: CallSummary | None
    violations: list
    digest: bytes
    latency_ns: int


def audit_line(line: bytes, policy: Policy, fallback_id: str) -> CallResult:
    t0 = time.perf_counter_ns()
    digest = hashlib.blake2b(line, digest_size=8).digest()
    call_id = fallback_id
    try:
        d = json.loads(line)
        if isinstance(d, dict) and isinstance(d.get("call_id"), str) and d["call_id"]:
            call_id = d["call_id"]
        call = parse_call(d, policy)
        vs, optout = audit_call(call, policy)
        m = call.meta
        summ = CallSummary(m.call_id, m.customer_id, m.start_ts, m.tz_offset_min,
                           m.direction, optout)
        return CallResult(call_id, summ, vs, digest, time.perf_counter_ns() - t0)
    except (InvalidCall, ValueError, RecursionError) as ex:  # fail closed, never crash
        v = Violation(call_id, "AUDIT_UNPROCESSABLE", SEV_HIGH, -1,
                      f"record rejected: {str(ex)[:120]}")
        return CallResult(call_id, None, [v], digest, time.perf_counter_ns() - t0)


def _chunk(args) -> list[CallResult]:
    path, start, end, policy = args
    out = []
    with open(path, "rb") as f:
        if start > 0:
            f.seek(start - 1)
            f.readline()
        while True:
            pos = f.tell()
            if pos >= end:
                break
            line = f.readline()
            if not line:
                break
            if line.strip():
                out.append(audit_line(line, policy, f"unparseable@{pos}"))
    return out


def _ranges(path: str, n: int) -> list[tuple[int, int]]:
    size = os.path.getsize(path)
    n = max(1, min(n, max(1, size // 65536)))
    step = -(-size // n)
    return [(i * step, min(size, (i + 1) * step)) for i in range(n) if i * step < size]


def finalize(results: list[CallResult], policy: Policy):
    """Dedupe by call_id, run cross-customer stage, return (by_call, latencies)."""
    groups: dict[str, list[CallResult]] = {}
    for r in results:
        groups.setdefault(r.call_id, []).append(r)
    by_call: dict[str, list[Violation]] = {}
    sums: dict[str, list[CallSummary]] = {}
    lat = []
    for cid, rs in groups.items():
        rs.sort(key=lambda r: r.digest)
        canon = rs[0]
        lat.append(canon.latency_ns)
        vs = list(canon.violations)
        if len({r.digest for r in rs}) > 1:
            vs.append(Violation(cid, "DUPLICATE_CONFLICT", SEV_MEDIUM, -1,
                                f"{len(rs)} deliveries with differing content"))
        by_call[cid] = vs
        if canon.summary:
            sums.setdefault(canon.summary.customer_id, []).append(canon.summary)
    for ss in sums.values():
        for v in evaluate_customer(ss, policy):
            by_call[v.call_id].append(v)
    for vs in by_call.values():
        vs.sort(key=Violation.sort_key)
    return by_call, lat


def pct(xs, q):
    if not xs:
        return 0.0
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def audit_file(path: str, policy: Policy = DEFAULT_POLICY, workers: int | None = None):
    workers = workers or os.cpu_count() or 1
    t0 = time.perf_counter()
    jobs = [(path, a, b, policy) for a, b in _ranges(path, workers * 4)]
    if workers == 1 or len(jobs) == 1:
        parts = [_chunk(j) for j in jobs]
    else:
        with Pool(workers) as pool:
            parts = pool.map(_chunk, jobs)
    results = [r for p in parts for r in p]
    by_call, lat = finalize(results, policy)
    wall = time.perf_counter() - t0
    summary = summarize(len(by_call), by_call)
    perf = {"wall_s": wall, "workers": workers,
            "calls_per_sec": len(by_call) / wall if wall else 0.0,
            "p50_us": pct(lat, 0.50) / 1e3, "p95_us": pct(lat, 0.95) / 1e3,
            "p99_us": pct(lat, 0.99) / 1e3, "max_us": max(lat, default=0) / 1e3}
    return by_call, summary, perf
