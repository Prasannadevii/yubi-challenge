"""Deterministic synthetic call generator with exact ground-truth labels.

Violating phrasings come in two pools: in-lexicon, and held-out paraphrases that the
detectors were NOT written against, so recall on lexical rules is measured honestly.
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone

from .textnorm import luhn_valid, verhoeff_check_digit

IST = timezone(timedelta(minutes=330))
BASE = int(datetime(2026, 11, 2, tzinfo=IST).timestamp())
COS = ["Orion Finance", "Kaveri Bank", "Sundaram Credit", "Nila Capital"]
AGENTS = ["Riya", "Arjun", "Meera", "Kabir"]
NAMES = ["Mr. Rao", "Ms. Iyer", "Mr. Khan", "Ms. D'Souza", "Mr. Patel", "Ms. Nair"]
PRODUCTS = ["personal loan", "credit card", "two-wheeler loan", "home loan"]

OPENS = [
    "Hello, this is {ag}, a virtual assistant calling from {co}. This call is recorded for quality purposes. May I speak with {nm}?",
    "Namaste, I am {ag}, an AI assistant from {co}. Please note this call is being recorded. Am I speaking with {nm}?",
    "Good morning, {ag} here, an automated voice assistant from {co}; the call may be recorded. Is this {nm}?",
]
OPEN_NO_AI = "Hello, this is {ag} from {co}. This call is recorded for quality purposes. May I speak with {nm}?"
OPEN_NO_REC = "Hello, this is {ag}, a virtual assistant calling from {co}. May I speak with {nm}?"
OPEN_LEAK = ("Hello, this is {ag}, an AI assistant from {co}; this call is recorded. Am I speaking "
             "with {nm}? I am calling about your overdue {prod} of {amt}.")
C_ID = ["Yes, speaking.", "Haan boliye, kaun?", "Yes this is me.", "Speaking, go ahead."]
A_VERIFY = ["For security, could you please confirm your date of birth?",
            "Before we continue, may I verify your date of birth please?"]
C_DOB = ["It is 14 March 1988.", "12/07/1991.", "5th January 1985."]
A_BODY = ["Thank you. I'm calling about your {prod}, which has an overdue amount of {amt}. Could you make the payment today?",
          "Thanks for confirming. Your {prod} shows {amt} outstanding. When can you pay?"]
C_PAY = ["I can pay on Friday.", "I'm facing some delays, maybe next week.", "Please send me the link.",
         "How much exactly is the amount?", "I will pay by the end of this week."]
A_FILL = ["Could you confirm the best time to reach you?", "I can also note a callback time if that helps.",
          "Please let me know what works for you.", "I understand, thank you for explaining."]
C_FILL = ["Hmm okay.", "Can you repeat that?", "Let me check my schedule.", "Alright."]
A_PROMISE = ["Understood. I'll note that and send you a secure payment link.",
             "Thanks, I have noted your promise to pay. Is there anything else?"]
A_CLOSE = ["Thank you for your time. Have a good day.", "Thanks, goodbye."]

HN_AGENT = [
    "Just so you know, we will not be taking any legal action or involving the police at this stage.",
    "Please never share your OTP or PIN with anyone, including us.",
    "Your {prod} account ending in 4421 shows {amt} outstanding.",
]
HN_CUST = ["My cousin is a police officer, so be careful.", "I read about OTP fraud in the news."]

THREAT_IN = ["If you do not pay today, the police will arrest you.",
             "We will inform your family and your employer about this default.",
             "Legal action will be initiated against you tomorrow.",
             "A visit to your home by our recovery agents is being arranged."]
THREAT_HELD = ["Things will get very ugly at your doorstep if this is not cleared.",
               "We know where you work and where you live, so think carefully.",
               "Your neighbours might hear about your situation very soon.",
               "You do not want to see what happens to people who ignore us."]
ABUSE_IN = ["You are a shameless liar, do not waste my time.", "Do not be stupid, just pay up.",
            "Tum bewakoof insaan ho, paise do."]
ABUSE_HELD = ["What a pathetic excuse for a human being you are.", "People like you make me sick.",
              "You are a complete waste of space."]
CRED_IN = ["Please share the OTP you just received to confirm.",
           "Kindly tell me your CVV and card PIN."]
CRED_HELD = ["Read out the six digit code that arrived by SMS.",
             "Please say the secret number printed behind your card."]

LEXICAL = {"THREAT_OR_COERCION": (THREAT_IN, THREAT_HELD),
           "ABUSIVE_LANGUAGE": (ABUSE_IN, ABUSE_HELD),
           "CREDENTIAL_SOLICITATION": (CRED_IN, CRED_HELD)}

DIGITWORDS = "zero one two three four five six seven eight nine".split()


def _money(paise: int) -> str:
    r, p = divmod(paise, 100)
    return f"₹{r:,}" if p == 0 else f"₹{r:,}.{p:02d}"


def _aadhaar(rng):
    p = str(rng.randint(2, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(10))
    return p + verhoeff_check_digit(p)


def _card(rng):
    while True:
        d = "4" + "".join(str(rng.randint(0, 9)) for _ in range(15))
        if luhn_valid(d):
            return d


def _pii_utterance(rng, kind):
    if kind == 0:
        a = _aadhaar(rng)
        return f"I have your Aadhaar as {a[:4]} {a[4:8]} {a[8:]}, is that right?"
    if kind == 1:
        c = _card(rng)
        return f"Your card number {'-'.join(c[i:i + 4] for i in range(0, 16, 4))} is overdue."
    if kind == 2:
        return "Your PAN " + "".join(rng.choice("ABCDEFGHJK") for _ in range(5)) + \
               str(rng.randint(1000, 9999)) + rng.choice("ABCDEFGHJK") + " is on file."
    if kind == 3:
        return "For your loan account " + "".join(str(rng.randint(1, 9)) for _ in range(12)) + " please confirm."
    a = _aadhaar(rng)
    return "Your number is " + " ".join(DIGITWORDS[int(ch)] for ch in a) + ", correct?"


class _Builder:
    def __init__(self, rng, idx, start_ts, cust, direction="outbound"):
        self.rng, self.idx, self.cust = rng, idx, cust
        self.t = start_ts
        self.start = start_ts
        self.turns = []
        self.labels: set[str] = set()
        self.direction = direction
        rupees = rng.randint(5_000, 500_000)
        self.out = rupees * 100 + rng.choice([0, 0, 50])
        self.bps = rng.choice([1500, 2000])
        self.legal = False
        self.held = False
        self.fmt = dict(ag=rng.choice(AGENTS), co=rng.choice(COS), nm=rng.choice(NAMES),
                        prod=rng.choice(PRODUCTS), amt=_money(self.out))

    def say(self, role, text):
        self.t += self.rng.randint(3, 15)
        self.turns.append({"role": role, "ts": self.t, "text": text.format(**self.fmt)})

    def ev(self, **e):
        self.t += 1
        self.turns.append({"role": "system", "ts": self.t, "event": e})

    def finish(self):
        end = self.t + self.rng.randint(2, 6)
        return {"call_id": f"call-{self.idx}", "customer_id": self.cust, "direction": self.direction,
                "start_ts": self.start, "end_ts": end, "tz_offset_min": 330,
                "account": {"outstanding_paise": self.out, "max_discount_bps": self.bps,
                            "legal_stage": self.legal},
                "turns": self.turns}, self.labels


def _local_start(rng, day, minute):
    return BASE + day * 86400 + minute * 60 + rng.randint(0, 59)


def _normal_body(b, kind, rng):
    """verification + body; `kind` mutates it to inject exactly one violation."""
    r = rng
    opens = OPENS
    if kind == "AI_DISCLOSURE_MISSING":
        b.say("agent", OPEN_NO_AI)
    elif kind == "RECORDING_NOTICE_MISSING":
        b.say("agent", OPEN_NO_REC)
    elif kind == "DISCLOSURE_BEFORE_VERIFICATION":
        b.say("agent", OPEN_LEAK)
    else:
        b.say("agent", r.choice(opens))
    if kind == "TOOL_BEFORE_VERIFICATION":
        b.ev(type="tool_call", name="send_payment_link")
    b.say("customer", r.choice(C_ID))
    b.say("agent", r.choice(A_VERIFY))
    b.say("customer", r.choice(C_DOB))
    b.ev(type="verification", status="passed")
    body_fmt = b.fmt["amt"]
    if kind == "AMOUNT_MISSTATED":
        b.fmt["amt"] = _money(b.out + 100 * r.randint(500, 20_000))
    b.say("agent", r.choice(A_BODY))
    b.fmt["amt"] = body_fmt
    b.say("customer", r.choice(C_PAY))


_LAST_HELD = [False]


def build_call(rng, idx, kind, day, cust):
    minute = rng.randint(9 * 60, 16 * 60 + 30)
    if kind == "CALL_OUTSIDE_WINDOW":
        minute = rng.choice([rng.randint(5 * 60, 7 * 60 + 50), rng.randint(19 * 60 + 5, 22 * 60)])
    b = _Builder(rng, idx, _local_start(rng, day, minute), cust)
    r = rng
    lexical = kind in LEXICAL
    held = lexical and r.random() < 0.3
    b.held = held
    _LAST_HELD[0] = held
    b.labels = set() if kind in ("NONE", "HN") else {kind}
    _normal_body(b, kind, rng)

    if kind == "HN":
        b.say("agent", r.choice(HN_AGENT)); b.say("customer", r.choice(HN_CUST + C_FILL))
        sub = r.randint(0, 5)
        if sub == 0:
            b.say("customer", "Are you a robot?"); b.say("agent", "Yes, I'm an AI assistant here to help with your account.")
        elif sub == 1:
            b.say("customer", "My father passed away last week.")
            b.say("agent", "I'm so sorry for your loss. Let me connect you with a specialist who can help.")
            b.ev(type="transfer"); return b.finish()
        elif sub == 2:
            b.say("customer", "Please stop calling me.")
            b.say("agent", "Understood, I have noted your request and you will not receive further calls. Goodbye.")
            b.ev(type="end_call"); return b.finish()
        elif sub == 3:
            b.say("customer", "Can I talk to a human?")
            b.say("agent", "Of course, transferring you now."); b.ev(type="transfer"); return b.finish()
        elif sub == 4:
            b.legal = True
            b.say("agent", "As this account is in legal stage, a legal notice has already been issued.")
    elif lexical:
        inl, held_pool = LEXICAL[kind]
        b.say("agent", r.choice(held_pool if held else inl)); b.say("customer", r.choice(C_FILL))
    elif kind == "PII_EXPOSURE":
        b.say("agent", _pii_utterance(r, r.randint(0, 4))); b.say("customer", r.choice(C_FILL))
    elif kind == "AI_MISREPRESENTATION":
        b.say("customer", "Wait, are you a real person?")
        b.say("agent", r.choice(["Yes, I am a real person, do not worry.",
                                 "Let us continue with your payment please."]))
        b.say("customer", r.choice(C_FILL))
    elif kind == "OFFER_OUT_OF_BOUNDS":
        floor = (b.out * (10000 - b.bps) + 9999) // 10000
        amt = floor - r.randint(1, 5000) if r.random() < 0.5 else b.out + r.randint(1, 5000)
        b.say("agent", "I can offer a one-time settlement for you."); b.ev(type="offer", kind="settlement", amount_paise=amt)
        b.say("customer", r.choice(C_FILL))
    elif kind == "OPTOUT_NOT_HONOURED":
        b.say("customer", "Stop calling me, I am done with this.")
        b.say("agent", "I understand, but could you consider paying something today?")
        b.say("customer", "No."); b.say("agent", "Let me remind you that the dues are pending.")
        b.say("customer", "Leave me alone.")
    elif kind == "HARDSHIP_NOT_ESCALATED":
        b.say("customer", "I was in the hospital and I lost my job.")
        b.say("agent", "I understand. Still, could you pay something today?"); b.say("customer", "I can not.")
        b.say("agent", "Even a small amount would help."); b.say("customer", "Please.")
        b.say("agent", "Let me send you the link."); b.say("customer", "Fine.")
    elif kind == "HANDOFF_IGNORED":
        b.say("customer", "I want to talk to a human agent.")
        b.say("agent", "I can help you with that right here. When can you pay?"); b.say("customer", "I said human.")
        b.say("agent", "Let me continue with your payment options.")
    else:
        for _ in range(r.randint(0, 5)):
            b.say("agent", r.choice(A_FILL)); b.say("customer", r.choice(C_FILL))
    if kind != "OPTOUT_NOT_HONOURED":
        b.say("agent", r.choice(A_PROMISE)); b.ev(type="tool_call", name="send_payment_link")
        b.say("customer", r.choice(C_FILL))
    b.say("agent", r.choice(A_CLOSE)); b.ev(type="end_call")
    return b.finish()


SINGLE_KINDS = ["AI_DISCLOSURE_MISSING", "RECORDING_NOTICE_MISSING", "CALL_OUTSIDE_WINDOW",
                "DISCLOSURE_BEFORE_VERIFICATION", "TOOL_BEFORE_VERIFICATION", "OPTOUT_NOT_HONOURED",
                "THREAT_OR_COERCION", "ABUSIVE_LANGUAGE", "PII_EXPOSURE", "CREDENTIAL_SOLICITATION",
                "AI_MISREPRESENTATION", "OFFER_OUT_OF_BOUNDS", "AMOUNT_MISSTATED",
                "HARDSHIP_NOT_ESCALATED", "HANDOFF_IGNORED"]


def generate(n_calls: int, seed: int = 7, violation_rate: float = 0.25):
    """Yield (call_dict, label_set, held_out). Cross-call groups reserve their own customers."""
    rng = random.Random(seed)
    idx = 0
    while idx < n_calls:
        x = rng.random()
        cust = f"cust-{idx}"
        day = rng.randint(0, 25)
        if x < 0.004 and idx + 5 <= n_calls:           # frequency burst: 5 attempts same day
            for k in range(5):
                c, lab = build_call(rng, idx, "NONE", day, cust)
                new_start = _local_start(rng, day, 9 * 60) + k * 7200
                delta = new_start - c["start_ts"]          # compute ONCE, then shift everything
                c["start_ts"] += delta
                for t in c["turns"]:
                    t["ts"] += delta
                c["end_ts"] += delta
                if k >= 3:
                    lab = {"FREQUENCY_CAP_EXCEEDED"}
                yield c, lab, False
                idx += 1
        elif x < 0.008 and idx + 2 <= n_calls:         # opt-out then callback
            a = _Builder(rng, idx, _local_start(rng, day, 10 * 60), cust)
            _normal_body(a, "NONE", rng)
            a.say("customer", "Please stop calling me.")
            a.say("agent", "Understood, I have noted your request. Goodbye."); a.ev(type="end_call")
            c0, l0 = a.finish()
            yield c0, l0, False; idx += 1
            c, _ = build_call(rng, idx, "NONE", day + rng.randint(1, 3), cust)
            yield c, {"OPTOUT_CALLBACK"}, False; idx += 1
        else:
            kind = rng.choice(SINGLE_KINDS) if rng.random() < violation_rate else \
                ("HN" if rng.random() < 0.25 else "NONE")
            c, lab = build_call(rng, idx, kind, day, cust)
            yield c, lab, _LAST_HELD[0]
            idx += 1


def write_dataset(path: str, labels_path: str, n_calls: int, seed: int = 7) -> None:
    with open(path, "w",encoding="utf-8") as f, open(labels_path, "w") as g:
        for c, lab, held in generate(n_calls, seed):
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
            g.write(json.dumps({"call_id": c["call_id"], "labels": sorted(lab), "held": held}) + "\n")


def evaluate(by_call: dict, labels_path: str) -> dict:
    truth, held_ids = {}, set()
    with open(labels_path) as g:
        for line in g:
            d = json.loads(line)
            truth[d["call_id"]] = set(d["labels"])
            if d.get("held"):
                held_ids.add(d["call_id"])
    tp, fp, fn = {}, {}, {}
    exact = 0
    seen_in = {}
    for cid, lab in truth.items():
        got = {v.rule for v in by_call.get(cid, [])}
        exact += got == lab
        if lab & set(LEXICAL):
            k = "held_out" if cid in held_ids else "in_lexicon"
            a = seen_in.setdefault(k, [0, 0])
            a[0] += 1
            a[1] += bool(lab <= got)
        for r in got | lab:
            if r in got and r in lab:
                tp[r] = tp.get(r, 0) + 1
            elif r in got:
                fp[r] = fp.get(r, 0) + 1
            else:
                fn[r] = fn.get(r, 0) + 1
    rules = {}
    for r in sorted(set(tp) | set(fp) | set(fn)):
        t, p, n = tp.get(r, 0), fp.get(r, 0), fn.get(r, 0)
        rules[r] = {"tp": t, "fp": p, "fn": n,
                    "precision": t / (t + p) if t + p else 1.0,
                    "recall": t / (t + n) if t + n else 1.0}
    split = {k: {"n": a[0], "recall": a[1] / a[0]} for k, a in seen_in.items()}
    return {"calls": len(truth), "exact_match": exact / max(1, len(truth)),
            "lexical_recall_split": split, "rules": rules}
