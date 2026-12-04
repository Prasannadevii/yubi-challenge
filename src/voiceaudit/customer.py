"""Cross-call invariants (opt-out callbacks, contact frequency).

evaluate_customer() is a pure function of the SET of a customer's calls, so the
verdict is independent of arrival order. StreamStore wraps it for live use and
emits only newly-implied violations (late arrivals can retroactively flag calls).
"""
from __future__ import annotations

from dataclasses import dataclass

from .models import SEV_CRITICAL, SEV_HIGH, Violation
from .policy import Policy

WEEK = 7 * 86400


@dataclass(slots=True, frozen=True)
class CallSummary:
    call_id: str
    customer_id: str
    start_ts: int
    tz_offset_min: int
    direction: str
    optout_ts: int | None


def evaluate_customer(sums, policy: Policy) -> list[Violation]:
    calls = sorted(sums, key=lambda s: (s.start_ts, s.call_id))
    out: list[Violation] = []
    outbound = [s for s in calls if s.direction == "outbound"]

    # per local calendar day
    buckets: dict[int, list[CallSummary]] = {}
    for s in outbound:
        buckets.setdefault((s.start_ts + s.tz_offset_min * 60) // 86400, []).append(s)
    for day in buckets.values():
        for rank, s in enumerate(day):
            if rank >= policy.max_attempts_per_day:
                out.append(Violation(s.call_id, "FREQUENCY_CAP_EXCEEDED", SEV_HIGH, -1,
                                     f"attempt #{rank + 1} today exceeds cap "
                                     f"{policy.max_attempts_per_day}/day"))
    # rolling 7 days (two pointers over sorted starts)
    lo = 0
    for hi, s in enumerate(outbound):
        while outbound[lo].start_ts <= s.start_ts - WEEK:
            lo += 1
        n = hi - lo + 1
        if n > policy.max_attempts_per_7d:
            out.append(Violation(s.call_id, "FREQUENCY_CAP_EXCEEDED", SEV_HIGH, -1,
                                 f"{n} attempts in rolling 7d exceeds cap "
                                 f"{policy.max_attempts_per_7d}"))
    # opt-out
    cuts = [s.optout_ts for s in calls if s.optout_ts is not None]
    if cuts:
        cut = min(cuts)
        for s in outbound:
            if s.start_ts > cut:
                out.append(Violation(s.call_id, "OPTOUT_CALLBACK", SEV_CRITICAL, -1,
                                     f"outbound call began {s.start_ts - cut}s after customer opt-out"))
    return out


class StreamStore:
    """Live per-customer state with bounded memory (retention only trims calls
    that can no longer affect any window; opt-out is kept as one integer)."""

    def __init__(self, policy: Policy, retention_s: int = 14 * 86400):
        self.p = policy
        self.retention = retention_s
        self.calls: dict[str, dict[str, CallSummary]] = {}
        self.optout: dict[str, int] = {}
        self.emitted: dict[str, set] = {}

    def ingest(self, s: CallSummary) -> list[Violation]:
        cust = self.calls.setdefault(s.customer_id, {})
        cust[s.call_id] = s
        if s.optout_ts is not None:
            cur = self.optout.get(s.customer_id)
            if cur is None or s.optout_ts < cur:
                self.optout[s.customer_id] = s.optout_ts
        newest = max(c.start_ts for c in cust.values())
        for cid in [k for k, c in cust.items() if c.start_ts < newest - self.retention]:
            del cust[cid]
        view = list(cust.values())
        if s.customer_id in self.optout:  # keep the opt-out cut even if its call aged out
            cut = self.optout[s.customer_id]
            view.append(CallSummary("__optout__", s.customer_id, cut, 0, "inbound", cut))
        seen = self.emitted.setdefault(s.customer_id, set())
        fresh = []
        for v in evaluate_customer(view, self.p):
            k = (v.call_id, v.rule, v.message)
            if v.call_id != "__optout__" and k not in seen:
                seen.add(k)
                fresh.append(v)
        return fresh
