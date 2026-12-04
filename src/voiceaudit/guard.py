"""Live pre-emission guard: vets a candidate agent utterance against the same
incremental invariants used offline, before it is sent to TTS."""
from __future__ import annotations

from dataclasses import dataclass

from .invariants import CallChecker
from .models import CallMeta, Turn, Violation
from .policy import DEFAULT_POLICY, Policy


@dataclass(slots=True)
class GuardDecision:
    allowed: bool
    violations: list[Violation]


class LiveGuard:
    def __init__(self, meta: CallMeta, policy: Policy = DEFAULT_POLICY):
        self.ck = CallChecker(meta, policy)
        self.history = list(self.ck.start())

    def on_customer(self, text: str, ts: int) -> list[Violation]:
        vs = self.ck.feed(Turn("customer", ts, text))
        self.history += vs
        return vs

    def on_event(self, event: dict, ts: int) -> list[Violation]:
        vs = self.ck.feed(Turn("system", ts, "", event))
        self.history += vs
        return vs

    def propose(self, text: str, ts: int) -> GuardDecision:
        """Dry-run: never mutates live state."""
        trial = self.ck.clone()
        vs = trial.feed(Turn("agent", ts, text))
        return GuardDecision(not vs, vs)

    def commit(self, text: str, ts: int) -> list[Violation]:
        vs = self.ck.feed(Turn("agent", ts, text))
        self.history += vs
        return vs

    def speak(self, text: str, ts: int) -> GuardDecision:
        """Atomically vet and, only if clean, commit."""
        d = self.propose(text, ts)
        if d.allowed:
            self.commit(text, ts)
        return d
