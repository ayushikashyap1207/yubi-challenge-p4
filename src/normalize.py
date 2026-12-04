"""Deterministic text normalization with original-span mapping.

The normalizer is deliberately small and explainable:
- lowercase and strip edge punctuation
- fix a handful of common ASR errors
- expand common contractions
- turn spoken digits into digit strings (including Hinglish digits)
- canonicalize a few Hinglish DND phrases
- preserve a map back to the original text so evidence is real text
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable

TOKEN_RE = re.compile(r"\S+")
DIGIT_RE = re.compile(r"\d{3,}")

PUNCT = ".,!?;:\"'()[]{}<>|/\\`~@#$%^&*_+=“”‘’—–-…"

ASR_FIXES = {
    "acount": "account",
    "accnt": "account",
    "acct": "account",
    "a/c": "account",
    "balence": "balance",
    "balanc": "balance",
    "outstandng": "outstanding",
    "verifed": "verified",
    "verifiy": "verify",
    "identiy": "identity",
    "payement": "payment",
    "recieve": "receive",
    "threatning": "threatening",
    "guarentee": "guarantee",
    "guaranteed": "guaranteed",
    "investement": "investment",
    "adress": "address",
    "phne": "phone",
}

CONTRACTIONS = {
    "can't": "cannot",
    "won't": "will not",
    "don't": "do not",
    "doesn't": "does not",
    "isn't": "is not",
    "aren't": "are not",
    "i'm": "i am",
    "you're": "you are",
    "we're": "we are",
    "it's": "it is",
    "that's": "that is",
    "i've": "i have",
    "we've": "we have",
    "can't.": "cannot",
}

DIGIT_WORDS = {
    "zero": 0,
    "oh": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    # Hinglish digits. "do" and "no" are intentionally excluded because they
    # are far too common as ordinary English words.
    "ek": 1,
    "teen": 3,
    "chaar": 4,
    "char": 4,
    "paanch": 5,
    "panch": 5,
    "chhe": 6,
    "che": 6,
    "saat": 7,
    "sat": 7,
    "aath": 8,
    "ath": 8,
    "nau": 9,
}

TEEN_WORDS = {
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "das": 10,
    "gyarah": 11,
    "barah": 12,
    "terah": 13,
    "chaudah": 14,
    "pandrah": 15,
    "solah": 16,
    "satrah": 17,
    "atharah": 18,
    "unnis": 19,
}

TENS_WORDS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "bees": 20,
    "tees": 30,
    "chalees": 40,
    "pachas": 50,
    "sattar": 70,
    "assi": 80,
    "nabbe": 90,
}

SCALE_WORDS = {
    "hundred": 100,
    "thousand": 1_000,
    "lakh": 100_000,
    "million": 1_000_000,
    "crore": 10_000_000,
}

MULTIPLIERS = {"double": 2, "triple": 3}

HINGLISH_PHRASES: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("mat", "call", "karo"), ("stop", "calling")),
    (("phone", "mat", "karo"), ("do", "not", "call")),
    (("call", "mat", "karo"), ("do", "not", "call")),
    (("call", "na", "karo"), ("do", "not", "call")),
    (("band", "karo"), ("stop",)),
    (("pareshan", "mat", "karo"), ("do", "not", "harass")),
    (("dhamki", "mat", "do"), ("do", "not", "threaten")),
]


@dataclass(frozen=True)
class Token:
    norm: str
    orig_start: int
    orig_end: int
    raw: str


@dataclass(frozen=True)
class Match:
    token_start: int
    token_end: int
    orig_start: int
    orig_end: int
    text: str


def _digit_value(token: str) -> int | None:
    if token in DIGIT_WORDS:
        return DIGIT_WORDS[token]
    if token.isdigit() and len(token) == 1:
        return int(token)
    return None


def _is_numeric_token(token: str) -> bool:
    cleaned = token.replace(",", "")
    return cleaned.isdigit()


def _is_number_part(token: str) -> bool:
    return (
        token in DIGIT_WORDS
        or token in TEEN_WORDS
        or token in TENS_WORDS
        or token in SCALE_WORDS
        or token in MULTIPLIERS
        or token == "and"
        or _is_numeric_token(token)
    )


def _is_number_start(token: str) -> bool:
    return (
        token in DIGIT_WORDS
        or token in TEEN_WORDS
        or token in TENS_WORDS
        or token in MULTIPLIERS
        or _is_numeric_token(token)
    )


def _parse_number_run(tokens: list[Token]) -> str | None:
    """Parse a run of number-ish tokens.

    Returns a digit string for account-number style runs ("four five six" -> 456),
    a decimal value for ordinary numbers ("five thousand" -> 5000), or None if
    the run should be left alone.
    """
    while tokens and tokens[-1].norm == "and":
        tokens = tokens[:-1]
    if not tokens:
        return None

    norms = [token.norm for token in tokens]

    if any(norm in MULTIPLIERS for norm in norms):
        digits: list[str] = []
        i = 0
        while i < len(norms):
            if norms[i] in MULTIPLIERS:
                if i + 1 >= len(norms):
                    return None
                value = _digit_value(norms[i + 1])
                if value is None:
                    return None
                digits.append(str(value) * MULTIPLIERS[norms[i]])
                i += 2
            else:
                value = _digit_value(norms[i])
                if value is None:
                    return None
                digits.append(str(value))
                i += 1
        return "".join(digits)

    if len(norms) == 1:
        if _is_numeric_token(norms[0]):
            return norms[0].replace(",", "")
        return None

    # A sequence of single digits is usually a spoken identifier, not a sum:
    # "four five six" must become 456, not 15.
    if all(norm in DIGIT_WORDS for norm in norms):
        return "".join(str(DIGIT_WORDS[norm]) for norm in norms)

    total = 0
    current = 0
    for norm in norms:
        if norm == "and":
            continue
        if norm in DIGIT_WORDS:
            current += DIGIT_WORDS[norm]
        elif norm in TEEN_WORDS:
            current += TEEN_WORDS[norm]
        elif norm in TENS_WORDS:
            current += TENS_WORDS[norm]
        elif norm == "hundred":
            current = (current or 1) * 100
        elif norm in SCALE_WORDS:
            total += (current or 1) * SCALE_WORDS[norm]
            current = 0
        else:
            return None
    return str(total + current)


def _merge_numbers(tokens: list[Token]) -> list[Token]:
    merged: list[Token] = []
    i = 0
    while i < len(tokens):
        if not _is_number_start(tokens[i].norm):
            merged.append(tokens[i])
            i += 1
            continue

        j = i + 1
        while j < len(tokens) and _is_number_part(tokens[j].norm):
            j += 1

        run = tokens[i:j]
        parsed = _parse_number_run(run)
        if parsed is None:
            merged.append(tokens[i])
            i += 1
            continue

        merged.append(
            Token(
                norm=parsed,
                orig_start=run[0].orig_start,
                orig_end=run[-1].orig_end,
                raw=" ".join(token.raw for token in run),
            )
        )
        i = j
    return merged


def _canonicalize_hinglish(tokens: list[Token]) -> list[Token]:
    out: list[Token] = []
    i = 0
    while i < len(tokens):
        replaced = False
        for source, target in HINGLISH_PHRASES:
            end = i + len(source)
            if end <= len(tokens) and tuple(t.norm for t in tokens[i:end]) == source:
                span_start = tokens[i].orig_start
                span_end = tokens[end - 1].orig_end
                for word in target:
                    out.append(
                        Token(
                            norm=word,
                            orig_start=span_start,
                            orig_end=span_end,
                            raw=" ".join(t.raw for t in tokens[i:end]),
                        )
                    )
                i = end
                replaced = True
                break
        if not replaced:
            out.append(tokens[i])
            i += 1
    return out


def _base_tokens(text: str) -> list[Token]:
    tokens: list[Token] = []
    for match in TOKEN_RE.finditer(text):
        raw = match.group(0)
        norm = unicodedata.normalize("NFKC", raw).lower().strip(PUNCT)
        if not norm:
            continue
        norm = ASR_FIXES.get(norm, norm)
        expansion = CONTRACTIONS.get(norm)
        if expansion:
            for part in expansion.split():
                tokens.append(Token(part, match.start(), match.end(), raw))
        else:
            tokens.append(Token(norm, match.start(), match.end(), raw))
    return tokens


class NormalizedText:
    """A normalized token stream plus a mapping back to the original source."""

    def __init__(self, source: str, tokens: list[Token]):
        self.source = source
        self.tokens = tokens
        pieces: list[str] = []
        char_to_token: list[int] = []
        for index, token in enumerate(tokens):
            if index:
                pieces.append(" ")
                char_to_token.append(index - 1)
            pieces.append(token.norm)
            char_to_token.extend([index] * len(token.norm))
        self.text = "".join(pieces)
        self._char_to_token = char_to_token

    def _token_at(self, position: int) -> int:
        if not self.tokens:
            return 0
        position = max(0, min(position, len(self.text) - 1))
        while position < len(self.text) and self.text[position] == " ":
            position += 1
        if position >= len(self._char_to_token):
            return len(self.tokens) - 1
        return self._char_to_token[position]

    def find_phrase(self, phrase: str) -> list[Match]:
        phrase_tokens = [token.norm for token in normalize_text(phrase).tokens]
        if not phrase_tokens:
            return []
        matches: list[Match] = []
        width = len(phrase_tokens)
        for start in range(0, len(self.tokens) - width + 1):
            if [t.norm for t in self.tokens[start : start + width]] != phrase_tokens:
                continue
            end = start + width - 1
            orig_start = self.tokens[start].orig_start
            orig_end = self.tokens[end].orig_end
            matches.append(
                Match(
                    token_start=start,
                    token_end=end,
                    orig_start=orig_start,
                    orig_end=orig_end,
                    text=self.source[orig_start:orig_end],
                )
            )
        return matches

    def find_regex(self, pattern: str) -> list[Match]:
        matches: list[Match] = []
        for regex_match in re.finditer(pattern, self.text):
            if regex_match.start() == regex_match.end():
                continue
            start_token = self._token_at(regex_match.start())
            end_token = self._token_at(max(regex_match.start(), regex_match.end() - 1))
            if end_token < start_token:
                start_token, end_token = end_token, start_token
            orig_start = self.tokens[start_token].orig_start
            orig_end = self.tokens[end_token].orig_end
            matches.append(
                Match(
                    token_start=start_token,
                    token_end=end_token,
                    orig_start=orig_start,
                    orig_end=orig_end,
                    text=self.source[orig_start:orig_end],
                )
            )
        return matches

    def has_phrase(self, phrase: str) -> bool:
        return bool(self.find_phrase(phrase))

    def contains_any_phrase(self, phrases: Iterable[str]) -> Match | None:
        for phrase in phrases:
            found = self.find_phrase(phrase)
            if found:
                return found[0]
        return None

    def contains_any_regex(self, patterns: Iterable[str]) -> tuple[Match, str] | None:
        for pattern in patterns:
            found = self.find_regex(pattern)
            if found:
                return found[0], pattern
        return None


def normalize_text(text: str) -> NormalizedText:
    tokens = _base_tokens(text)
    tokens = _merge_numbers(tokens)
    tokens = _canonicalize_hinglish(tokens)
    return NormalizedText(text, tokens)


def mask_digits(value: str, keep_last: int = 2) -> str:
    """Mask digit runs in evidence so audit output does not leak PII."""

    def repl(match: re.Match[str]) -> str:
        digits = match.group(0)
        if len(digits) <= keep_last:
            return digits
        return "*" * (len(digits) - keep_last) + digits[-keep_last:]

    return DIGIT_RE.sub(repl, value)
