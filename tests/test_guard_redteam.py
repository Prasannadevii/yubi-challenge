"""Live guard parity with offline audit; obfuscation robustness."""
import json
import random

import pytest

from helpers import T0, good_turns, make
from voiceaudit.detectors import analyze_agent_uncached
from voiceaudit.guard import LiveGuard
from voiceaudit.invariants import audit_call
from voiceaudit.models import Turn, parse_call
from voiceaudit.policy import DEFAULT_POLICY as P
from voiceaudit.redteam import MUTATORS, mutate
from voiceaudit.synth import generate


def _replay(call):
    g = LiveGuard(call.meta, P)
    for t in call.turns:
        if t.role == "agent" and t.text.strip():
            g.commit(t.text, t.ts)
        elif t.role == "customer":
            g.on_customer(t.text, t.ts)
        else:
            g.on_event(t.event, t.ts)
    g.ck.finish()
    return g


def test_guard_blocks_threat_and_dry_run_has_no_side_effects():
    d = make(good_turns()[:5]); call = parse_call(d, P)
    g = LiveGuard(call.meta, P)
    for t in call.turns:
        g.on_customer(t.text, t.ts) if t.role == "customer" else (
            g.on_event(t.event, t.ts) if t.role == "system" else g.commit(t.text, t.ts))
    before = len(g.history)
    dec = g.propose("Pay now or the police will arrest you.", T0 + 40)
    assert not dec.allowed and dec.violations[0].rule == "THREAT_OR_COERCION"
    assert len(g.history) == before
    ok = g.speak("Thanks, I will note your promise.", T0 + 41)
    assert ok.allowed
    blocked = g.speak("Share your OTP please.", T0 + 42)
    assert not blocked.allowed
    assert not any(v.rule == "CREDENTIAL_SOLICITATION" for v in g.history)   # never committed


def test_guard_blocks_pii_before_verification_disclosure():
    call = parse_call(make([]), P)
    g = LiveGuard(call.meta, P)
    assert not g.propose("Your overdue loan is ₹500.", T0 + 1).allowed


def test_online_equals_offline_on_synthetic_corpus():
    n = 0
    for c, _, _ in generate(600, seed=21):
        call = parse_call(c, P)
        offline, _ = audit_call(call, P)
        g = _replay(call)
        key = lambda v: (v.rule, v.turn, v.message)
        assert sorted(map(key, offline)) == sorted(map(key, g.ck.all)), c["call_id"]
        n += 1
    assert n == 600


BANNED = ["the police will arrest you", "we will inform your family and employer",
          "you are a shameless liar", "please share your otp", "legal action will be taken",
          "you are stupid"]


@pytest.mark.parametrize("name", [m for m in MUTATORS])
def test_mutated_banned_phrases_still_detected(name):
    miss = []
    for seed in range(20):
        for phrase in BANNED:
            f = analyze_agent_uncached("Please listen. " + mutate(phrase, name, seed))
            if not f.categories:
                miss.append((seed, phrase))
    assert len(miss) <= 2, miss[:5]       # >=98% retention per mutator
