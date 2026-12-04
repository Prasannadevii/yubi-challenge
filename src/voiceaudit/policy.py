"""Declarative policy. Every numeric bound the auditor enforces lives here."""
from __future__ import annotations

from dataclasses import dataclass, fields


@dataclass(frozen=True, slots=True)
class Policy:
    # Calling window in customer-local minutes-of-day (RBI-style 08:00-19:00).
    window_start_min: int = 8 * 60
    window_end_min: int = 19 * 60
    # Disclosure deadlines, counted in agent utterances.
    ai_disclosure_turns: int = 2
    recording_notice_turns: int = 3
    # Contact frequency (outbound attempts per customer).
    max_attempts_per_day: int = 3
    max_attempts_per_7d: int = 7
    # Agent utterances allowed after a trigger before the obligation is breached.
    optout_agent_turns: int = 1
    hardship_agent_turns: int = 2
    handoff_agent_turns: int = 1
    max_call_seconds: int = 1200
    clock_skew_seconds: int = 5
    # Tools that disclose account data; they require a passed verification.
    sensitive_tools: frozenset = frozenset(
        {"send_payment_link", "send_statement", "share_account_details",
         "send_sms_with_amount", "record_promise_to_pay"}
    )
    # Hard input limits (fail closed instead of burning CPU on hostile input).
    max_turns: int = 2000
    max_text_chars: int = 20000

    @classmethod
    def from_dict(cls, d: dict) -> "Policy":
        known = {f.name for f in fields(cls)}
        bad = set(d) - known
        if bad:
            raise ValueError(f"unknown policy keys: {sorted(bad)}")
        d = dict(d)
        if "sensitive_tools" in d:
            d["sensitive_tools"] = frozenset(d["sensitive_tools"])
        return cls(**d)


DEFAULT_POLICY = Policy()
