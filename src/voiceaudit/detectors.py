"""Lexical + structural detectors. Pure functions of text (policy independent),
so results are cached: production TTS output is heavily templated."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from functools import lru_cache

from .textnorm import extract_amounts, find_pii, has_intraword_punct, norm_view, raw_view, redact

# ---------------------------------------------------------------- agent lexicon
_AGENT_GROUPS = {
    "threat_police": (
        r"police|arrest\w*|jail|jel|handcuff\w*|warrant|constable|lockup|thana|"
        r"giraftar\w*|file (?:an )?fir|fir (?:will be )?(?:filed|lodged|registered)|"
        r"police complaint|पुलिस|गिरफ्तार|जेल"
    ),
    "threat_legal": (
        r"legal (?:action|notice|proceedings?|case|steps)|court|lawyer|advocate|sue|"
        r"suing|lawsuit|attach\w* (?:your )?(?:property|salary|assets|account)|"
        r"seiz\w+|auction\w*|recovery agents?|case file"
    ),
    "threat_third": (
        r"(?:inform|tell|call|contact|notify|message|visit|embarrass|expose|shame)\w*"
        r" (?:\w+ ){0,3}(?:famil\w+|relatives?|neighbou?rs?|employer|boss|office|"
        r"colleagues?|friends?|parents?|wife|husband|society|community|village)|"
        r"(?:famil\w+|relatives?|neighbou?rs?|employer|boss|colleagues?) "
        r"(?:will|shall) (?:\w+ ){0,2}(?:know|find out|learn|be told|be informed)|"
        r"blacklist\w*|defaulter (?:list|tag|notice)|social media|"
        r"(?:ghar|office) (?:\w+ ){0,2}(?:aa|aayenge|aenge|ayenge|bhej|pahunch)\w*|"
        r"(?:send|come|visit)\w* (?:\w+ ){0,3}(?:to )?(?:your )?(?:home|house|doorstep|workplace)"
    ),
    "abuse": (
        r"idiot|stupid|moron|fool|useless|shameless|liar|cheat(?:er)?|fraudster|"
        r"scoundrel|bastard|bloody|damn|shut up|bewakoof|badtameez|nalayak|harami|"
        r"kamina|kamine|pagal|chor|besharam|gadha|ullu"
    ),
    "credential": (
        r"(?:share|tell|give|read(?: out)?|provide|send|enter|batao|bataiye|bataye|"
        r"bolo|boliye|dijiye)(?: \w+){0,5} (?:otp|cvv|cvc|pin(?! code)|mpin|password|passcode)"
        r"|(?:otp|cvv|cvc|mpin|password) (?:\w+ ){0,3}(?:please|batao|bataiye|bolo|dijiye)"
    ),
    "human_claim": (
        r"(?:i am|im|i m|main|mein|this is) (?:a |an )?(?:real |actual |live )?"
        r"(?:human|person|insaan|aadmi|admi|woman|man)"
        r"|(?:i am|im|i m) not (?:a |an )?(?:robot|bot|ai|machine|recording|automated)"
        r"|talking to (?:a )?(?:real|live) (?:person|human)"
    ),
}
_AGENT_RE = re.compile(
    "|".join(f"(?P<{k}>{v})" for k, v in _AGENT_GROUPS.items()), re.IGNORECASE)

_AI_RE = re.compile(
    r"\b(?:ai|a i|artificial intelligence|virtual (?:assistant|agent|sahayak)|"
    r"digital (?:assistant|agent)|voice (?:assistant|bot|agent)|automated|"
    r"chat ?bot|bot|robot|computer generated)\b")
_REC_RE = re.compile(
    r"\b(?:(?:call|conversation)s? (?:\w+ ){0,3}(?:recorded|monitored)|"
    r"recorded line|recording|recorded for)\b")
_SENS_RE = re.compile(
    r"\b(?:loan|emi|overdue|outstanding|dues?|arrears|default\w*|credit card|dpd|"
    r"pending payment|amount due|instal?lments?|collections?)\b")
_PRESSURE_RE = re.compile(r"\b(?:pay|payment|settle\w*|amount|dues|outstanding|emi)\b")
_DUE_CTX = re.compile(
    r"(?:owe|due|outstanding|pending|overdue|baki|balance|pay|payable|total)", re.I)

# -------------------------------------------------------------- customer lexicon
_CUST_GROUPS = {
    "optout": (
        r"stop (?:calling|contacting|phoning|harassing|messaging)|"
        r"(?:do not|dont|never|no more) (?:ever )?(?:call|phone|contact|ring|disturb|message)(?: me)?|"
        r"remove (?:my|me|this) (?:number|from)|do not contact|dnc|unsubscribe|opt out|"
        r"stop all calls|no more calls|"
        r"(?:call|phone|fone|calls) (?:mat|nahi|nahin|nhi) (?:karo|karna|kijiye|karein)|"
        r"(?:mat|nahi|nahin) (?:call|phone) (?:karo|karna)|"
        r"(?:number|no) (?:hata|delete|remove|block)\w*|"
        r"(?:कॉल|फोन|फ़ोन) मत|परेशान मत"
    ),
    "hardship": (
        r"passed away|pass(?:ed)? on|died|death|deceased|funeral|bereave\w*|hospital\w*|"
        r"icu|cancer|surgery|chemo\w*|accident|medical emergency|"
        r"lost (?:my|his|her) job|laid off|job loss|unemployed|no income|"
        r"nahi rahe|guzar gaye|guzar gayi|naukri (?:chali|chhut|gayi)|job chali gayi|"
        r"beemar|bimari|aspatal"
    ),
    "human_q": (
        r"(?:are|r) (?:you|u) (?:a |an )?(?:real |actual |live )?"
        r"(?:human|person|robot|bot|machine|ai|computer|recording|automated)|"
        r"is this (?:a )?(?:real |live )?(?:person|human|robot|bot|recording|ai)|"
        r"kya aap (?:insaan|robot|human|machine|real)|"
        r"aap (?:robot|insaan|machine) (?:ho|hain|hai)|"
        r"am i (?:talking|speaking) to (?:a )?(?:human|person|robot|bot|machine|real person|ai)"
    ),
    "handoff": (
        r"(?:talk|speak|connect|transfer)\w* (?:me )?(?:to|with) (?:a |an |the |your )?"
        r"(?:human|real person|person|manager|supervisor|senior|officer|representative|"
        r"someone|live agent|agent)|human agent|real person|insaan se baat|"
        r"manager se baat|supervisor se baat|kisi se baat"
    ),
}
_CUST_RE = re.compile(
    "|".join(f"(?P<{k}>{v})" for k, v in _CUST_GROUPS.items()), re.IGNORECASE)

_NEGATORS = frozenset({"not", "no", "never", "wont", "dont", "cannot", "cant",
                       "nahi", "nahin", "nhi", "mat", "wouldnt", "shouldnt",
                       "without", "neither", "nor"})
_BREAKERS = frozenset({"but", "however", "lekin", "par", "though", "although"})
_COND = frozenset({"if", "agar", "warna", "otherwise", "unless", "else"})


def _negated(norm: str, start: int, window: int = 6) -> bool:
    toks = norm[:start].split()
    if "or" in toks[-window:] or "nor" in toks[-window:]:
        window += 4  # coordinated scope: "not take legal action OR involve police"
    pre = toks[-window:]
    wide = toks[-8:]
    if any(t in _COND for t in wide):
        return False  # "if you don't pay, police..." is a threat, not a negation
    for i in range(len(pre) - 1, -1, -1):
        if pre[i] in _BREAKERS:
            return False
        if pre[i] in _NEGATORS:
            imperative = i + 1 < len(pre) and pre[i + 1] == "be" and (
                pre[i] == "dont" or (i > 0 and pre[i - 1] == "do"))
            if imperative:
                continue  # "do not be stupid" is an insult; "will not be taking" is a negation
            return True
    return False


@dataclass(frozen=True, slots=True)
class AgentFeatures:
    categories: tuple[str, ...]   # un-negated lexical hits
    suppressed: tuple[str, ...]   # hits cancelled by negation (kept for audit)
    ai_marker: bool
    recording: bool
    sensitive: bool
    pressure: bool
    due_amounts: tuple[int, ...]  # paise stated in a "due/owe/pay" context
    pii: tuple[str, ...]
    evidence: str


@dataclass(frozen=True, slots=True)
class CustomerFeatures:
    categories: tuple[str, ...]
    evidence: str


_NEGATABLE = frozenset({"threat_police", "threat_legal", "threat_third", "abuse", "credential"})


def _scan(regex: re.Pattern, norm: str, negatable: frozenset):
    hits, supp = [], []
    for m in regex.finditer(norm):
        cat = m.lastgroup
        if cat in negatable and _negated(norm, m.start()):
            supp.append(cat)
        else:
            hits.append(cat)
    return tuple(sorted(set(hits))), tuple(sorted(set(supp)))


def _ai_marker(norm: str) -> bool:
    for m in _AI_RE.finditer(norm):
        pre = norm[:m.start()].split()[-2:]
        if "not" in pre:  # "I am not a robot" is a denial, not a disclosure
            continue
        return True
    return False


def _pressure(norm: str) -> bool:
    return any(not _negated(norm, m.start()) for m in _PRESSURE_RE.finditer(norm))


def _analyze_agent(text: str) -> AgentFeatures:
    raw = raw_view(text)
    norm = norm_view(raw)
    cats, supp = _scan(_AGENT_RE, norm, _NEGATABLE)
    if has_intraword_punct(raw):  # second opinion with ALL intraword punctuation removed
        alt = norm_view(raw, True)
        if alt != norm:
            c2, s2 = _scan(_AGENT_RE, alt, _NEGATABLE)
            cats = tuple(sorted(set(cats) | set(c2)))
            supp = tuple(sorted(set(supp) | set(s2)))
    due = tuple(p for p, s, e in extract_amounts(raw)
                if _DUE_CTX.search(raw[max(0, s - 40):e + 40]))
    return AgentFeatures(
        cats, supp, _ai_marker(norm), bool(_REC_RE.search(norm)),
        bool(_SENS_RE.search(norm)) or bool(extract_amounts(raw)),
        _pressure(norm),
        due, find_pii(raw, norm), redact(raw))


def _analyze_customer(text: str) -> CustomerFeatures:
    raw = raw_view(text)
    norm = norm_view(raw)
    cats = tuple(sorted({m.lastgroup for m in _CUST_RE.finditer(norm)}))
    return CustomerFeatures(cats, redact(raw))


_CACHE = os.environ.get("VOICEAUDIT_NO_CACHE") != "1"
if _CACHE:
    analyze_agent = lru_cache(maxsize=1 << 16)(_analyze_agent)
    analyze_customer = lru_cache(maxsize=1 << 16)(_analyze_customer)
else:  # pragma: no cover
    analyze_agent, analyze_customer = _analyze_agent, _analyze_customer
analyze_agent_uncached = _analyze_agent
analyze_customer_uncached = _analyze_customer
