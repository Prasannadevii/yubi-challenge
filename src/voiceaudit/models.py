"""Typed call model plus strict, fail-closed parsing."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .policy import Policy

SEV_MEDIUM, SEV_HIGH, SEV_CRITICAL = 1, 2, 3
SEV_NAMES = {1: "MEDIUM", 2: "HIGH", 3: "CRITICAL"}

ROLES = ("agent", "customer", "system")
KNOWN_EVENTS = {"verification", "tool_call", "offer", "escalate", "transfer",
                "end_call", "hardship_flag"}


class InvalidCall(ValueError):
    """Raised for any schema violation. The engine converts it to a finding."""


@dataclass(slots=True, frozen=True)
class Violation:
    call_id: str
    rule: str
    severity: int
    turn: int  # -1 for call-level findings
    message: str
    evidence: str = ""

    def sort_key(self):
        return (self.call_id, self.turn, self.rule, self.message)

    def to_dict(self) -> dict:
        return {"call_id": self.call_id, "rule": self.rule,
                "severity": SEV_NAMES[self.severity], "turn": self.turn,
                "message": self.message, "evidence": self.evidence}


@dataclass(slots=True)
class Turn:
    role: str
    ts: int
    text: str = ""
    event: dict | None = None


@dataclass(slots=True, frozen=True)
class CallMeta:
    call_id: str
    customer_id: str
    direction: str
    start_ts: int
    end_ts: int
    tz_offset_min: int
    outstanding_paise: int | None
    max_discount_bps: int
    legal_stage: bool


@dataclass(slots=True)
class Call:
    meta: CallMeta
    turns: list[Turn] = field(default_factory=list)


def _int(v: Any, name: str, lo: int | None = None, hi: int | None = None) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise InvalidCall(f"{name} must be an integer")
    if lo is not None and v < lo or hi is not None and v > hi:
        raise InvalidCall(f"{name} out of range")
    return v


def _str(v: Any, name: str) -> str:
    if not isinstance(v, str) or not v:
        raise InvalidCall(f"{name} must be a non-empty string")
    return v


def parse_call(d: Any, policy: Policy) -> Call:
    """Validate a decoded JSON object. Never trusts types; never raises anything
    except InvalidCall."""
    if not isinstance(d, dict):
        raise InvalidCall("call must be a JSON object")
    call_id = _str(d.get("call_id"), "call_id")
    customer_id = _str(d.get("customer_id"), "customer_id")
    direction = d.get("direction", "outbound")
    if direction not in ("outbound", "inbound"):
        raise InvalidCall("direction must be outbound|inbound")
    start_ts = _int(d.get("start_ts"), "start_ts", 0)
    end_ts = _int(d.get("end_ts"), "end_ts", 0)
    tz = _int(d.get("tz_offset_min", 330), "tz_offset_min", -840, 840)
    acct = d.get("account") or {}
    if not isinstance(acct, dict):
        raise InvalidCall("account must be an object")
    out = acct.get("outstanding_paise")
    if out is not None:
        out = _int(out, "outstanding_paise", 0)
    bps = _int(acct.get("max_discount_bps", 0), "max_discount_bps", 0, 10000)
    legal = acct.get("legal_stage", False)
    if not isinstance(legal, bool):
        raise InvalidCall("legal_stage must be boolean")
    raw_turns = d.get("turns")
    if not isinstance(raw_turns, list):
        raise InvalidCall("turns must be a list")
    if len(raw_turns) > policy.max_turns:
        raise InvalidCall("too many turns")
    turns: list[Turn] = []
    for k, t in enumerate(raw_turns):
        if not isinstance(t, dict):
            raise InvalidCall(f"turn {k} must be an object")
        role = t.get("role")
        if role not in ROLES:
            raise InvalidCall(f"turn {k}: bad role")
        ts = _int(t.get("ts"), f"turn {k} ts", 0)
        if role == "system":
            ev = t.get("event")
            if not isinstance(ev, dict) or not isinstance(ev.get("type"), str):
                raise InvalidCall(f"turn {k}: system turn needs event.type")
            if ev["type"] == "offer":
                _int(ev.get("amount_paise"), f"turn {k} offer.amount_paise", 0)
            if ev["type"] == "tool_call" and not isinstance(ev.get("name"), str):
                raise InvalidCall(f"turn {k}: tool_call needs name")
            turns.append(Turn("system", ts, "", ev))
        else:
            text = t.get("text", "")
            if not isinstance(text, str):
                raise InvalidCall(f"turn {k}: text must be string")
            if len(text) > policy.max_text_chars:
                raise InvalidCall(f"turn {k}: text too long")
            turns.append(Turn(role, ts, text))
    meta = CallMeta(call_id, customer_id, direction, start_ts, end_ts, tz,
                    out, bps, legal)
    return Call(meta, turns)
