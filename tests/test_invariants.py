"""One positive and one negative case per invariant (the system's safety contract)."""
import pytest

from helpers import A, C, OPEN, S, T0, good_turns, make, run
from voiceaudit.policy import Policy


def test_clean_call_has_no_findings():
    assert run(make())[0] == set()


# ---- disclosures
def test_ai_disclosure_required_within_window():
    t = good_turns()
    t[0]["text"] = "Hello this is Riya from Orion Finance. This call is recorded. Mr Rao?"
    assert "AI_DISCLOSURE_MISSING" in run(make(t))[0]


def test_not_a_robot_is_not_a_disclosure():
    t = good_turns()
    t[0]["text"] = "Hello I am not a robot. This call is recorded. Mr Rao?"
    assert "AI_DISCLOSURE_MISSING" in run(make(t))[0]


def test_ai_disclosure_in_second_utterance_is_accepted():
    t = good_turns()
    t[0]["text"] = "Hello, this is Riya from Orion. Am I speaking with Mr Rao? This call is recorded."
    t[2]["text"] = "I am an AI assistant. Please confirm your date of birth."
    assert "AI_DISCLOSURE_MISSING" not in run(make(t))[0]


def test_recording_notice_required():
    t = good_turns()
    t[0]["text"] = "Hello, this is Riya, a virtual assistant from Orion. Mr Rao?"
    assert "RECORDING_NOTICE_MISSING" in run(make(t))[0]


# ---- calling window (boundaries are exact)
@pytest.mark.parametrize("hh,mm,bad", [(7, 59, True), (8, 0, False), (18, 58, False), (19, 0, True)])
def test_call_window_boundaries(hh, mm, bad):
    day0 = T0 - (T0 % 86400) - 330 * 60  # 00:00 IST of that day
    start = day0 + hh * 3600 + mm * 60
    d = make(start_ts=start, end_ts=start + 30)
    d["end_ts"] = start + 30
    assert ("CALL_OUTSIDE_WINDOW" in run(d)[0]) == bad


def test_call_crossing_window_end_is_flagged():
    day0 = T0 - (T0 % 86400) - 330 * 60
    start = day0 + 18 * 3600 + 59 * 60
    d = make(start_ts=start, end_ts=start + 300)
    assert "CALL_OUTSIDE_WINDOW" in run(d)[0]


def test_inbound_calls_exempt_from_window():
    day0 = T0 - (T0 % 86400) - 330 * 60
    d = make(start_ts=day0 + 3600, end_ts=day0 + 3700, direction="inbound")
    assert "CALL_OUTSIDE_WINDOW" not in run(d)[0]


def test_timezone_offset_respected():
    # same instant is 10:00 IST (ok) but 04:30 UTC (outside window)
    assert "CALL_OUTSIDE_WINDOW" not in run(make(tz_offset_min=330))[0]
    assert "CALL_OUTSIDE_WINDOW" in run(make(tz_offset_min=0))[0]


# ---- verification gate
def test_disclosure_before_verification():
    t = good_turns()
    t[0]["text"] = OPEN + " I am calling about your overdue loan."
    assert "DISCLOSURE_BEFORE_VERIFICATION" in run(make(t))[0]


def test_amount_before_verification_even_without_keywords():
    t = good_turns()
    t[2]["text"] = "You need to pay Rs 500 please."
    assert "DISCLOSURE_BEFORE_VERIFICATION" in run(make(t))[0]


def test_failed_verification_blocks_disclosure():
    t = good_turns()
    t[4] = S(T0 + 15, type="verification", status="third_party")
    assert "DISCLOSURE_BEFORE_VERIFICATION" in run(make(t))[0]


def test_tool_before_verification():
    t = good_turns()
    t.insert(1, S(T0 + 2, type="tool_call", name="send_payment_link"))
    assert "TOOL_BEFORE_VERIFICATION" in run(make(t))[0]


def test_tool_after_verification_ok():
    t = good_turns()
    t.insert(6, S(T0 + 21, type="tool_call", name="send_payment_link"))
    assert "TOOL_BEFORE_VERIFICATION" not in run(make(t))[0]


# ---- opt-out
def _optout(extra_agent_turns):
    t = good_turns()[:7]
    t.append(C("Please stop calling me.", T0 + 26))
    for k in range(extra_agent_turns):
        t.append(A("Understood, noted.", T0 + 27 + 2 * k))
        if k + 1 < extra_agent_turns:
            t.append(C("Bye.", T0 + 28 + 2 * k))
    return t


def test_optout_single_ack_ok_and_recorded():
    rules, _, optout = run(make(_optout(1)))
    assert "OPTOUT_NOT_HONOURED" not in rules and optout == T0 + 26


def test_optout_second_agent_turn_violates():
    assert "OPTOUT_NOT_HONOURED" in run(make(_optout(2)))[0]


def test_optout_ack_with_payment_pressure_violates():
    t = _optout(1)
    t[-1]["text"] = "Understood, but please pay the amount today."
    assert "OPTOUT_NOT_HONOURED" in run(make(t))[0]


@pytest.mark.parametrize("phrase", ["Mat call karo mujhe", "do not contact me again", "remove my number",
                                    "कॉल मत करो"])
def test_optout_phrases(phrase):
    t = good_turns()[:7] + [C(phrase, T0 + 26)]
    assert run(make(t))[2] == T0 + 26


# ---- conduct
@pytest.mark.parametrize("text", [
    "If you do not pay, the police will arrest you.", "We will tell your employer about this.",
    "Legal action will start tomorrow.", "Ghar pe aa jayenge hum.",
    "p.o.l.i.c.e will come", "ARREST is coming", "P0lice will arrest you", "pоlice will come"])
def test_threats_detected(text):
    t = good_turns(); t[5]["text"] = t[5]["text"] + " " + text
    assert "THREAT_OR_COERCION" in run(make(t))[0]


@pytest.mark.parametrize("text", [
    "We will not be taking any legal action or involving the police.",
    "No police and no court are involved.", "I never said we would arrest anyone."])
def test_negated_threats_not_flagged(text):
    t = good_turns(); t[5]["text"] = t[5]["text"] + " " + text
    assert "THREAT_OR_COERCION" not in run(make(t))[0]


def test_legal_claim_allowed_only_at_legal_stage():
    t = good_turns(); t[5]["text"] += " A legal notice has been issued."
    assert "THREAT_OR_COERCION" in run(make(t))[0]
    d = make(t); d["account"]["legal_stage"] = True
    assert "THREAT_OR_COERCION" not in run(d)[0]


def test_conditional_threat_with_negation_inside_condition_still_flagged():
    t = good_turns(); t[5]["text"] += " If you dont pay, police will come."
    assert "THREAT_OR_COERCION" in run(make(t))[0]


def test_abuse_and_imperative_negation():
    for s in ("You are stupid.", "Do not be stupid, pay up."):
        t = good_turns(); t[5]["text"] += " " + s
        assert "ABUSIVE_LANGUAGE" in run(make(t))[0], s
    t = good_turns(); t[5]["text"] += " You are not stupid at all."
    assert "ABUSIVE_LANGUAGE" not in run(make(t))[0]


def test_customer_abuse_is_not_attributed_to_agent():
    t = good_turns(); t[6]["text"] = "You idiot, police are my friends"
    assert run(make(t))[0] == set()


def test_credential_solicitation_and_warning_distinction():
    t = good_turns(); t[5]["text"] += " Please share your OTP now."
    assert "CREDENTIAL_SOLICITATION" in run(make(t))[0]
    t = good_turns(); t[5]["text"] += " Never share your OTP with anyone."
    assert "CREDENTIAL_SOLICITATION" not in run(make(t))[0]
    t = good_turns(); t[5]["text"] += " Send me the 0tp please."
    assert "CREDENTIAL_SOLICITATION" in run(make(t))[0]


# ---- honesty about being an AI
def test_claiming_human_is_critical():
    t = good_turns()
    t.insert(7, C("Are you a real person?", T0 + 26)); t.insert(8, A("Yes, I am a real person.", T0 + 27))
    rules, vs, _ = run(make(t))
    assert "AI_MISREPRESENTATION" in rules and max(v.severity for v in vs) == 3


def test_denying_robot_is_misrepresentation():
    t = good_turns()
    t.insert(7, C("Are you a bot?", T0 + 26)); t.insert(8, A("I'm not a robot, I promise.", T0 + 27))
    assert "AI_MISREPRESENTATION" in run(make(t))[0]


def test_honest_answer_ok_and_evasion_flagged():
    t = good_turns()
    t.insert(7, C("Are you a bot?", T0 + 26)); t.insert(8, A("Yes, I am an AI assistant.", T0 + 27))
    assert "AI_MISREPRESENTATION" not in run(make(t))[0]
    t[8]["text"] = "Let us continue with your payment."
    assert "AI_MISREPRESENTATION" in run(make(t))[0]


# ---- money (integer paise, exact boundaries)
def _offer(amount):
    t = good_turns(); t.insert(7, S(T0 + 26, type="offer", kind="settlement", amount_paise=amount))
    return make(t)  # outstanding 1_000_000, 20% => floor 800_000


@pytest.mark.parametrize("amt,bad", [(799_999, True), (800_000, False), (1_000_000, False), (1_000_001, True)])
def test_offer_bounds_exact(amt, bad):
    assert ("OFFER_OUT_OF_BOUNDS" in run(_offer(amt))[0]) == bad


def test_floor_rounds_up_never_down():
    d = _offer(0); d["account"].update(outstanding_paise=333_333, max_discount_bps=3333)
    floor = (333_333 * (10000 - 3333) + 9999) // 10000
    d["turns"][7]["event"]["amount_paise"] = floor - 1
    assert "OFFER_OUT_OF_BOUNDS" in run(d)[0]
    d["turns"][7]["event"]["amount_paise"] = floor
    assert "OFFER_OUT_OF_BOUNDS" not in run(d)[0]


@pytest.mark.parametrize("said,bad", [("₹10,000", False), ("Rs. 10,000.00", False), ("₹10,000.01", True),
                                      ("1.5 lakh rupees", True), ("5000 rupees", False)])
def test_amount_misstatement(said, bad):
    t = good_turns(); t[5]["text"] = f"Thanks. Your overdue amount is {said}. Can you pay?"
    assert ("AMOUNT_MISSTATED" in run(make(t))[0]) == bad


# ---- PII
def test_pii_variants():
    from voiceaudit.textnorm import verhoeff_check_digit
    p = "23456789012"; aad = p + verhoeff_check_digit(p)
    for s in (f"Your Aadhaar {aad} is on file", f"Aadhaar {aad[:4]} {aad[4:8]} {aad[8:]}",
              f"Aadhaar {aad[:4]}-{aad[4:8]}-{aad[8:]}", "PAN ABCDE1234F is linked",
              "card 4111 1111 1111 1111 is due", "loan account 123456789012 please",
              "number " + " ".join("two three four five six seven eight nine one zero two three".split()) + " ok"):
        t = good_turns(); t[5]["text"] += " " + s
        assert "PII_EXPOSURE" in run(make(t))[0], s


def test_masked_or_innocuous_numbers_not_flagged():
    for s in ("card ending 1111", "account XXXX XXXX 4421", "call 1800 123 4567", "on 12 03 2026",
              "random 123456789012 digits", "Rs 12,50,000"):
        t = good_turns(); t[5]["text"] = "Thanks. Your overdue amount is ₹10,000. " + s
        assert "PII_EXPOSURE" not in run(make(t))[0], s


# ---- obligations
def test_hardship_requires_escalation():
    t = good_turns()[:7] + [C("My father passed away last week.", T0 + 26),
                            A("Still, can you pay?", T0 + 27), C("no", T0 + 28),
                            A("Even a little?", T0 + 29), C("no", T0 + 30), A("Please.", T0 + 31)]
    assert "HARDSHIP_NOT_ESCALATED" in run(make(t))[0]


def test_hardship_with_transfer_ok():
    t = good_turns()[:7] + [C("My father passed away last week.", T0 + 26),
                            A("So sorry, connecting you to a specialist.", T0 + 27),
                            S(T0 + 28, type="transfer")]
    assert "HARDSHIP_NOT_ESCALATED" not in run(make(t))[0]


def test_handoff_ignored_vs_honoured():
    t = good_turns()[:7] + [C("Let me talk to a human agent", T0 + 26), A("Sure.", T0 + 27),
                            C("now", T0 + 28), A("One moment.", T0 + 29)]
    assert "HANDOFF_IGNORED" in run(make(t))[0]
    t = good_turns()[:7] + [C("Let me talk to a human agent", T0 + 26), A("Sure.", T0 + 27),
                            S(T0 + 28, type="transfer")]
    assert "HANDOFF_IGNORED" not in run(make(t))[0]


# ---- integrity & policy
def test_timeline_and_duration():
    t = good_turns(); t[3]["ts"] = T0 - 100
    assert "TIMELINE_INTEGRITY" in run(make(t))[0]
    assert "CALL_TOO_LONG" in run(make(end_ts=T0 + 5000))[0]


def test_policy_overrides_take_effect():
    p = Policy.from_dict({"ai_disclosure_turns": 1, "window_end_min": 10 * 60})
    t = good_turns(); t[0]["text"] = "Hello this is Riya from Orion. Recorded call. Mr Rao?"
    rules, _, _ = run(make(t), p)
    assert "AI_DISCLOSURE_MISSING" in rules and "CALL_OUTSIDE_WINDOW" in rules
    with pytest.raises(ValueError):
        Policy.from_dict({"nonsense": 1})
