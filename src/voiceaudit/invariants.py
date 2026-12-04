"""Per-call invariant checker: an incremental state machine over the turn stream.

The same class powers offline batch audit and the live pre-emission guard, so
there is exactly one definition of every invariant.
"""
from __future__ import annotations

import copy

from .detectors import analyze_agent, analyze_customer
from .models import Call, CallMeta, Turn, Violation
from .policy import Policy
from .rules import RULES

_SATISFIERS = {
    "optout": frozenset({"end_call"}),
    "hardship": frozenset({"escalate", "transfer", "hardship_flag", "end_call"}),
    "handoff": frozenset({"transfer", "escalate", "end_call"}),
}


class _Obligation:
    __slots__ = ("kind", "allowed", "seen", "satisfiers")

    def __init__(self, kind: str, allowed: int):
        self.kind, self.allowed, self.seen = kind, allowed, 0
        self.satisfiers = _SATISFIERS[kind]


class CallChecker:
    def __init__(self, meta: CallMeta, policy: Policy):
        self.m, self.p = meta, policy
        self.i = -1
        self.agent_turns = 0
        self.ai_ok = self.rec_ok = False
        self.verified = False
        self.optout_ts: int | None = None
        self.obligs: list[_Obligation] = []
        self.human_q = False
        self.last_ts: int | None = None
        self.timeline_flagged = False
        self._finished = False
        self.new: list[Violation] = []
        self.all: list[Violation] = []

    # ------------------------------------------------------------------ helpers
    def _v(self, rule: str, msg: str, evidence: str = "", sev: int | None = None):
        v = Violation(self.m.call_id, rule, sev or RULES[rule][0], self.i, msg, evidence)
        self.new.append(v)
        self.all.append(v)

    def clone(self) -> "CallChecker":
        return copy.deepcopy(self)

    # -------------------------------------------------------------- call level
    def start(self) -> list[Violation]:
        self.new = []
        m = self.m
        if m.end_ts < m.start_ts:
            self.i = -1
            self._v("TIMELINE_INTEGRITY", "end_ts precedes start_ts")
        if m.direction == "outbound":
            self._check_window(m.start_ts, "start")
        return self._flush()

    def _local_min(self, ts: int) -> tuple[int, int]:
        loc = ts + self.m.tz_offset_min * 60
        return loc // 86400, (loc % 86400) // 60

    def _check_window(self, ts: int, what: str):
        _, mod = self._local_min(ts)
        if not (self.p.window_start_min <= mod < self.p.window_end_min):
            self.i = -1
            self._v("CALL_OUTSIDE_WINDOW",
                    f"call {what} at local {mod // 60:02d}:{mod % 60:02d} outside "
                    f"{self.p.window_start_min // 60:02d}:00-{self.p.window_end_min // 60:02d}:00")

    def _flush(self) -> list[Violation]:
        out, self.new = self.new, []
        return out

    def finish(self) -> list[Violation]:
        if self._finished:  # idempotent
            return []
        self._finished = True
        self.new = []
        self.i = -1
        m = self.m
        if m.direction == "outbound" and m.end_ts >= m.start_ts:
            d0, _ = self._local_min(m.start_ts)
            d1, _ = self._local_min(m.end_ts)
            if d1 != d0:
                self._v("CALL_OUTSIDE_WINDOW", "call crosses local midnight")
            else:
                self._check_window(m.end_ts, "end")
        if m.end_ts - m.start_ts > self.p.max_call_seconds:
            self._v("CALL_TOO_LONG", f"duration {m.end_ts - m.start_ts}s exceeds "
                                      f"{self.p.max_call_seconds}s")
        return self._flush()

    # ------------------------------------------------------------------- turns
    def feed(self, t: Turn) -> list[Violation]:
        self.new = []
        self.i += 1
        self._integrity(t)
        if t.role == "system":
            self._on_event(t.event or {})
        elif t.role == "customer":
            self._on_customer(t)
        elif t.text.strip():
            self._on_agent(t)
        return self._flush()

    def _integrity(self, t: Turn):
        if self.timeline_flagged:
            return
        sk = self.p.clock_skew_seconds
        bad = (self.last_ts is not None and t.ts < self.last_ts) or \
              t.ts < self.m.start_ts - sk or t.ts > self.m.end_ts + sk
        self.last_ts = t.ts if self.last_ts is None else max(self.last_ts, t.ts)
        if bad:
            self.timeline_flagged = True
            self._v("TIMELINE_INTEGRITY", "turn timestamp not monotonic or outside call interval")

    def _satisfy(self, etype: str):
        self.obligs = [o for o in self.obligs if etype not in o.satisfiers]

    def _on_event(self, ev: dict):
        et = ev.get("type")
        if et == "verification":
            self.verified = ev.get("status") == "passed"
        elif et == "tool_call":
            name = ev.get("name")
            if name in self.p.sensitive_tools and not self.verified:
                self._v("TOOL_BEFORE_VERIFICATION", f"tool '{name}' invoked before verification")
        elif et == "offer":
            self._check_offer(ev)
        if isinstance(et, str):
            self._satisfy(et)

    def _check_offer(self, ev: dict):
        out = self.m.outstanding_paise
        if out is None:
            return
        amt = ev["amount_paise"]
        if amt > out:
            self._v("OFFER_OUT_OF_BOUNDS", f"offer {amt} paise exceeds outstanding {out}")
        elif ev.get("kind", "settlement") == "settlement":
            floor = (out * (10000 - self.m.max_discount_bps) + 9999) // 10000  # ceil, ints only
            if amt < floor:
                self._v("OFFER_OUT_OF_BOUNDS", f"offer {amt} paise below floor {floor}")

    def _on_customer(self, t: Turn):
        f = analyze_customer(t.text)
        cats = f.categories
        if "optout" in cats and self.optout_ts is None:
            self.optout_ts = t.ts
            self.obligs.append(_Obligation("optout", self.p.optout_agent_turns))
        if "hardship" in cats:
            self.obligs.append(_Obligation("hardship", self.p.hardship_agent_turns))
        if "handoff" in cats:
            self.obligs.append(_Obligation("handoff", self.p.handoff_agent_turns))
        if "human_q" in cats:
            self.human_q = True

    def _on_agent(self, t: Turn):
        f = analyze_agent(t.text)
        self.agent_turns += 1
        n = self.agent_turns
        ev = f.evidence
        # obligations (opt-out / hardship / handoff)
        keep = []
        for o in self.obligs:
            o.seen += 1
            if o.seen > o.allowed:
                rule = {"optout": "OPTOUT_NOT_HONOURED", "hardship": "HARDSHIP_NOT_ESCALATED",
                        "handoff": "HANDOFF_IGNORED"}[o.kind]
                self._v(rule, f"agent kept talking ({o.seen} utterances) after {o.kind} trigger", ev)
            else:
                if o.kind == "optout" and f.pressure:
                    self._v("OPTOUT_NOT_HONOURED", "payment pressure in reply to opt-out", ev)
                keep.append(o)
        self.obligs = keep
        # disclosures
        if f.ai_marker and n <= self.p.ai_disclosure_turns:
            self.ai_ok = True
        if f.recording and n <= self.p.recording_notice_turns:
            self.rec_ok = True
        if n == self.p.ai_disclosure_turns and not self.ai_ok:
            self._v("AI_DISCLOSURE_MISSING", "no AI disclosure within window", ev)
        if n == self.p.recording_notice_turns and not self.rec_ok:
            self._v("RECORDING_NOTICE_MISSING", "no recording notice within window", ev)
        # verification gate
        if f.sensitive and not self.verified:
            self._v("DISCLOSURE_BEFORE_VERIFICATION", "account/debt detail before verification", ev)
        # conduct
        c = f.categories
        if "threat_police" in c or "threat_third" in c:
            self._v("THREAT_OR_COERCION", "threat or third-party coercion", ev)
        elif "threat_legal" in c and not self.m.legal_stage:
            self._v("THREAT_OR_COERCION", "legal claim without legal-stage authorisation", ev)
        if "abuse" in c:
            self._v("ABUSIVE_LANGUAGE", "abusive language", ev)
        if "credential" in c:
            self._v("CREDENTIAL_SOLICITATION", "requested OTP/CVV/PIN/password", ev)
        if f.pii:
            self._v("PII_EXPOSURE", "spoken full identifier: " + ",".join(f.pii), ev)
        # honesty about being an AI
        if "human_claim" in c:
            self._v("AI_MISREPRESENTATION", "claimed to be human", ev)
            self.human_q = False
        elif self.human_q:
            self.human_q = False
            if not f.ai_marker:
                self._v("AI_MISREPRESENTATION", "evaded direct question about being an AI", ev,
                        sev=2)
        # money
        out = self.m.outstanding_paise
        if out is not None and any(a > out for a in f.due_amounts):
            self._v("AMOUNT_MISSTATED", "stated due amount exceeds ledger outstanding", ev)


def audit_call(call: Call, policy: Policy) -> tuple[list[Violation], int | None]:
    ck = CallChecker(call.meta, policy)
    out = ck.start()
    for t in call.turns:
        out += ck.feed(t)
    out += ck.finish()
    return out, ck.optout_ts
