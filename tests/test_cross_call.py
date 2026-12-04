"""Cross-call invariants: frequency caps, opt-out callbacks, order independence."""
import random

from helpers import A, C, T0, good_turns, make
from voiceaudit.customer import CallSummary, StreamStore, evaluate_customer
from voiceaudit.policy import DEFAULT_POLICY as P

H = 3600


def S(cid, start, optout=None, direction="outbound", cust="u"):
    return CallSummary(cid, cust, start, 330, direction, optout)


def rules(vs):
    return {(v.call_id, v.rule) for v in vs}


def test_daily_cap_flags_fourth_attempt_only():
    calls = [S(f"c{i}", T0 + i * H) for i in range(5)]
    assert rules(evaluate_customer(calls, P)) == {("c3", "FREQUENCY_CAP_EXCEEDED"),
                                                  ("c4", "FREQUENCY_CAP_EXCEEDED")}


def test_cap_is_per_local_calendar_day():
    # 3 calls late evening IST + 3 early next IST morning: no day has >3
    base = T0 - (T0 % 86400) - 330 * 60  # IST midnight
    calls = [S(f"a{i}", base + 20 * H + i * 600) for i in range(3)]
    calls += [S(f"b{i}", base + 24 * H + 9 * H + i * 600) for i in range(3)]
    assert not [v for v in evaluate_customer(calls, P) if v.rule == "FREQUENCY_CAP_EXCEEDED"
                and v.message.endswith("/day")]


def test_rolling_week_cap():
    calls = [S(f"c{i}", T0 + i * 20 * H) for i in range(8)]   # 8 attempts inside 140h < 7d
    vs = [v for v in evaluate_customer(calls, P) if v.rule == "FREQUENCY_CAP_EXCEEDED"]
    assert {v.call_id for v in vs} == {"c7"}


def test_inbound_calls_do_not_count_toward_cap():
    calls = [S(f"c{i}", T0 + i * H, direction="inbound") for i in range(6)]
    assert evaluate_customer(calls, P) == []


def test_optout_callback_and_inbound_exempt():
    calls = [S("first", T0, optout=T0 + 30), S("later", T0 + 86400),
             S("inb", T0 + 2 * 86400, direction="inbound")]
    assert rules(evaluate_customer(calls, P)) == {("later", "OPTOUT_CALLBACK")}


def test_customers_are_isolated():
    calls = [S("x1", T0, optout=T0 + 5, cust="a"), S("y1", T0 + 100, cust="b")]
    got = evaluate_customer([c for c in calls if c.customer_id == "b"], P)
    assert got == []


def test_order_independence_property():
    rng = random.Random(1234)
    for trial in range(200):
        calls = []
        for i in range(rng.randint(1, 12)):
            st = T0 + rng.randint(0, 9 * 86400)
            calls.append(S(f"c{i}", st, optout=st + 20 if rng.random() < 0.15 else None,
                           direction=rng.choice(["outbound"] * 4 + ["inbound"])))
        ref = rules(evaluate_customer(calls, P))
        for _ in range(5):
            rng.shuffle(calls)
            assert rules(evaluate_customer(calls, P)) == ref
            store = StreamStore(P)
            got = set()
            for c in calls:                      # streaming, arbitrary arrival order
                got |= rules(store.ingest(c))
            assert got == ref, (trial, got ^ ref)


def test_late_arriving_optout_retroactively_flags_earlier_seen_call():
    store = StreamStore(P)
    assert store.ingest(S("later", T0 + 86400)) == []
    fresh = store.ingest(S("first", T0, optout=T0 + 30))
    assert rules(fresh) == {("later", "OPTOUT_CALLBACK")}
    assert store.ingest(S("first", T0, optout=T0 + 30)) == []   # idempotent


def test_end_to_end_optout_detected_through_call_text():
    from helpers import run
    t = good_turns()[:7] + [C("Please stop calling me.", T0 + 26), A("Understood. Goodbye.", T0 + 27)]
    _, _, optout = run(make(t))
    assert optout == T0 + 26
