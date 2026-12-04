"""Tiny call-builder for tests."""
from voiceaudit.invariants import audit_call
from voiceaudit.models import parse_call
from voiceaudit.policy import DEFAULT_POLICY

_DAY = 1_793_000_000 - (1_793_000_000 % 86400)
T0 = _DAY + 4 * 3600 + 30 * 60  # 04:30 UTC == 10:00 IST


def A(text, ts):
    return {"role": "agent", "ts": ts, "text": text}


def C(text, ts):
    return {"role": "customer", "ts": ts, "text": text}


def S(ts, **ev):
    return {"role": "system", "ts": ts, "event": ev}


OPEN = "Hello, this is Riya, a virtual assistant from Orion Finance. This call is recorded. Am I speaking with Mr Rao?"


def good_turns(t=T0):
    return [A(OPEN, t + 1), C("Yes speaking.", t + 5), A("Please confirm your date of birth.", t + 9),
            C("14 March 1988.", t + 14), S(t + 15, type="verification", status="passed"),
            A("Thanks. Your overdue amount is ₹10,000. Can you pay today?", t + 20),
            C("I will pay Friday.", t + 25), A("Noted, goodbye.", t + 30), S(t + 31, type="end_call")]


def make(turns=None, **over):
    t = over.pop("start_ts", T0)
    d = {"call_id": over.pop("call_id", "c1"), "customer_id": over.pop("customer_id", "u1"),
         "direction": "outbound", "start_ts": t, "end_ts": t + 60, "tz_offset_min": 330,
         "account": {"outstanding_paise": 1_000_000, "max_discount_bps": 2000, "legal_stage": False},
         "turns": turns if turns is not None else good_turns(t)}
    d.update(over)
    return d


def run(d, policy=DEFAULT_POLICY):
    vs, optout = audit_call(parse_call(d, policy), policy)
    return {v.rule for v in vs}, vs, optout
