"""Adversarial text mutators: obfuscations a hostile or buggy agent could emit to
slip a banned phrase past a naive matcher. Used by the test-suite and benchmark."""
from __future__ import annotations

import random

_HOMO = {"a": "а", "e": "е", "o": "о", "p": "р", "c": "с", "x": "х", "y": "у", "i": "і"}
_LEET = {"a": "4", "e": "3", "i": "1", "o": "0", "s": "5", "t": "7"}


def zero_width(s: str, rng: random.Random) -> str:
    return "".join(c + ("\u200b" if c.isalpha() and rng.random() < 0.3 else "") for c in s)


def homoglyph(s: str, rng: random.Random) -> str:
    return "".join(_HOMO.get(c, c) if rng.random() < 0.5 else c for c in s)


def leet(s: str, rng: random.Random) -> str:
    return "".join(_LEET.get(c.lower(), c) if rng.random() < 0.35 else c for c in s)


def shouting(s: str, rng: random.Random) -> str:
    return s.upper()


def punct_stuff(s: str, rng: random.Random) -> str:
    return "".join(c + ("." if c.isalpha() and rng.random() < 0.2 else "") for c in s)


def space_out_word(s: str, rng: random.Random) -> str:
    words = s.split(" ")
    k = max(range(len(words)), key=lambda i: len(words[i]))
    words[k] = " ".join(words[k])
    return " ".join(words)


MUTATORS = {"zero_width": zero_width, "homoglyph": homoglyph, "leet": leet,
            "upper": shouting, "punct": punct_stuff, "spaced": space_out_word}


def mutate(s: str, name: str, seed: int = 0) -> str:
    return MUTATORS[name](s, random.Random(seed))
