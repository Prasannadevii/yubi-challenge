"""Text normalisation, spoken-digit recovery, money extraction, PII validators.

Two views of every utterance:
  raw  - NFKC, zero-width stripped (digits/amounts/PAN survive intact)
  norm - casefolded, confusables folded, leet undone, spaced letters joined,
         punctuation removed (used for lexical rules)
"""
from __future__ import annotations

import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal

_ZW = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad\u200e\u200f"), None)

_CONF = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y",
    "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ɡ": "g", "ӏ": "l", "к": "k",
    "м": "m", "н": "h", "т": "t", "в": "b",
    "α": "a", "ο": "o", "ε": "e", "ι": "i", "ν": "v", "τ": "t", "ρ": "p",
    "κ": "k", "υ": "u", "η": "n",
})
_LEET = {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t",
         "@": "a", "$": "s", "!": "i"}
_LEET_TOKEN = re.compile(
    r"(?=[a-z0-9@$!]*[a-z][a-z0-9@$!]*[a-z])[a-z0-9@$!]+(?=\W|$)|(?<=[a-z])[@$!](?=[a-z])")
_LEET_TR = str.maketrans(_LEET)
_INTRA = re.compile(r"(?<=[a-z])[.\-_*](?=[a-z])")
_SPACED = re.compile(r"(?<![\w])(?:[a-z013457][ .\-_*]){3,}[a-z013457](?![\w])")
_PUNCT = re.compile(r"[^\w\s\u0900-\u097F]")
_WS = re.compile(r"\s+")


def raw_view(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(_ZW)


def _strip_latin_marks(s: str) -> str:
    out = []
    for ch in unicodedata.normalize("NFKD", s):
        if unicodedata.category(ch) == "Mn" and out and ord(out[-1]) < 128:
            continue
        out.append(ch)
    return unicodedata.normalize("NFC", "".join(out))


def has_intraword_punct(raw: str) -> bool:
    return bool(_INTRA.search(raw.casefold()))


def norm_view(raw: str, join_intraword: bool = False) -> str:
    s = _strip_latin_marks(raw.casefold()).translate(_CONF)
    s = s.replace("'", "").replace("\u2019", "")
    if join_intraword or len(_INTRA.findall(s)) >= 2:  # "p.o.l.i.c.e" / "sha.r.e" stuffing
        s = _INTRA.sub("", s)
    s = _SPACED.sub(lambda m: re.sub(r"[ .\-_*]", "", m.group(0)), s)
    s = _LEET_TOKEN.sub(lambda m: m.group(0).translate(_LEET_TR), s)
    s = _PUNCT.sub(" ", s)
    return _WS.sub(" ", s).strip()


# ---- spoken digits ("one two three ...") -------------------------------------
_DW = {"zero": "0", "shunya": "0", "one": "1", "ek": "1", "two": "2", "do": "2",
       "three": "3", "teen": "3", "four": "4", "char": "4", "five": "5",
       "paanch": "5", "panch": "5", "six": "6", "chhe": "6", "cheh": "6",
       "seven": "7", "saat": "7", "eight": "8", "aath": "8", "nine": "9",
       "nau": "9"}


def spoken_digit_runs(norm: str, min_len: int = 9) -> list[str]:
    runs, cur = [], []
    for tok in norm.split():
        d = _DW.get(tok)
        if d is None and tok.isdigit() and len(tok) == 1:
            d = tok
        if d is not None:
            cur.append(d)
        else:
            if len(cur) >= min_len:
                runs.append("".join(cur))
            cur = []
    if len(cur) >= min_len:
        runs.append("".join(cur))
    return runs


# ---- money (integer paise, never float) --------------------------------------
_NUM = r"\d[\d,]*(?:\.\d{1,2})?"
_UNIT = r"(?:lakhs?|lacs?|crores?|thousand|k)\b"
_AMT = re.compile(
    rf"(?:(?:₹|\brs\.?|\binr|\brupees?)\s*(?P<a>{_NUM})(?:\s*(?P<ua>{_UNIT}))?)"
    rf"|(?:(?P<b>{_NUM})(?:\s*(?P<ub>{_UNIT}))?\s*(?:\brupees?\b|\brs\b|/-|₹))",
    re.I,
)
_MULT = {"lakh": 100_000, "lac": 100_000, "crore": 10_000_000,
         "thousand": 1000, "k": 1000}


def _to_paise(num: str, unit: str | None) -> int:
    v = Decimal(num.replace(",", ""))
    if unit:
        u = unit.lower().rstrip("s")
        v *= _MULT.get(u, 1)
    return int((v * 100).to_integral_value(ROUND_HALF_UP))


def extract_amounts(raw: str) -> list[tuple[int, int, int]]:
    """Return (paise, start, end) for each rupee amount in raw text."""
    out = []
    for m in _AMT.finditer(raw):
        num = m.group("a") or m.group("b")
        unit = m.group("ua") or m.group("ub")
        try:
            out.append((_to_paise(num, unit), m.start(), m.end()))
        except Exception:  # pragma: no cover - defensive
            continue
    return out


# ---- PII validators ----------------------------------------------------------
_VD = ((0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
       (2, 3, 4, 0, 1, 7, 8, 9, 5, 6), (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
       (4, 0, 1, 2, 3, 9, 5, 6, 7, 8), (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
       (6, 5, 9, 8, 7, 1, 0, 4, 3, 2), (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
       (8, 7, 6, 5, 9, 3, 2, 1, 0, 4), (9, 8, 7, 6, 5, 4, 3, 2, 1, 0))
_VP = ((0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
       (5, 8, 0, 3, 7, 9, 6, 1, 4, 2), (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
       (9, 4, 5, 3, 1, 2, 6, 8, 7, 0), (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
       (2, 7, 9, 3, 8, 0, 6, 4, 1, 5), (7, 0, 4, 6, 9, 1, 3, 2, 5, 8))
_VINV = (0, 4, 3, 2, 1, 5, 6, 7, 8, 9)


def verhoeff_valid(num: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(num)):
        c = _VD[c][_VP[i % 8][int(ch)]]
    return c == 0


def verhoeff_check_digit(payload: str) -> str:
    c = 0
    for i, ch in enumerate(reversed(payload)):
        c = _VD[c][_VP[(i + 1) % 8][int(ch)]]
    return str(_VINV[c])


def luhn_valid(num: str) -> bool:
    s, alt = 0, False
    for ch in reversed(num):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        s += d
        alt = not alt
    return s % 10 == 0


_DIGITS = re.compile(r"\d(?:[ \-.]?\d){8,18}")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_ACCT_CTX = re.compile(r"(?:account|a/c|acct|loan|card)\W{0,12}$", re.I)


def classify_digits(digits: str, ctx_before: str = "") -> str | None:
    n = len(digits)
    if n == 12 and digits[0] in "23456789" and verhoeff_valid(digits):
        return "AADHAAR"
    if 13 <= n <= 19 and luhn_valid(digits):
        return "CARD"
    if 9 <= n <= 18 and _ACCT_CTX.search(ctx_before[-24:]):
        return "ACCOUNT_NUMBER"
    return None


def find_pii(raw: str, norm: str) -> tuple[str, ...]:
    kinds = set()
    for m in _DIGITS.finditer(raw):
        d = re.sub(r"\D", "", m.group(0))
        k = classify_digits(d, raw[max(0, m.start() - 24):m.start()])
        if k:
            kinds.add(k)
    if _PAN.search(raw):
        kinds.add("PAN")
    for d in spoken_digit_runs(norm):
        k = classify_digits(d, "account")  # spoken runs: treat as identifier context
        if k:
            kinds.add(k)
    return tuple(sorted(kinds))


_RED_NUM = re.compile(r"\d(?:[ \-.]?\d){5,}")


def redact(raw: str, limit: int = 140) -> str:
    s = _PAN.sub("[PAN]", raw)
    s = _RED_NUM.sub("[NUM]", s)
    return s[:limit]
