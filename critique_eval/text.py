"""Text normalisation and phrase matching.

Everything is compared after `norm()`: Unicode NFKC (which turns "…" into "..."),
curly quotes and dashes mapped to ASCII, casefolded, whitespace collapsed.

Phrases (used in config/kinds.json and config/rejection_rules.json) match on word
boundaries. A trailing "*" makes a phrase a prefix: "compet*" matches "competes"
and "competing". Phrases that start or end with a symbol (e.g. "⋮") match as
plain substrings on that side.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import Iterable, List, Optional

_CHAR_MAP = str.maketrans({
    # curly quotes and guillemets -> straight quotes
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u00ab": '"', "\u00bb": '"',
    "\u2018": "'", "\u2019": "'",
    # hyphen, non-breaking hyphen, figure dash, en dash, em dash, minus sign -> "-"
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
})


def norm(s: Optional[str]) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    s = s.translate(_CHAR_MAP).casefold()
    s = s.replace("-", " ")           # "body-size" == "body size", "api-gateway" == "api gateway"
    return re.sub(r"\s+", " ", s).strip()


def alnum_len(s: str) -> int:
    return sum(c.isalnum() for c in s)


def strip_ellipsis(s: str) -> str:
    return re.sub(r"\s*\.\.\.\s*$", "", s).strip()


def quoted(s: str) -> List[str]:
    """Double-quoted substrings of an already-normalised string."""
    return re.findall(r'"([^"]+)"', s)


def element_keys(element: str) -> List[str]:
    """The visible-text keys of a planted element, e.g. 'the "Partially paid" tab'
    -> ['partially paid']. Keys with fewer than 2 letters/digits ('+', '−') are
    too generic to search for and are dropped."""
    keys = [strip_ellipsis(q) for q in quoted(norm(element))]
    return [k for k in keys if alnum_len(k) >= 2]


@lru_cache(maxsize=4096)
def _pattern(phrase: str) -> "re.Pattern[str]":
    p = norm(phrase)
    is_prefix = p.endswith("*")
    if is_prefix:
        p = p[:-1]
    left = r"(?<!\w)" if p[:1].isalnum() else ""
    right = "" if is_prefix or not p[-1:].isalnum() else r"(?!\w)"
    return re.compile(left + re.escape(p) + right)


def has_phrase(text_norm: str, phrase: str) -> bool:
    return _pattern(phrase).search(text_norm) is not None


def phrase_pos(text_norm: str, phrase: str) -> Optional[int]:
    """Character position of the first match of `phrase` in `text_norm`, or None."""
    m = _pattern(phrase).search(text_norm)
    return m.start() if m else None


def first_phrase(text_norm: str, phrases: Iterable[str]) -> Optional[str]:
    """The first phrase from `phrases` found in `text_norm`, or None."""
    for p in phrases:
        if has_phrase(text_norm, p):
            return p
    return None


def _truncated_fragments(text_norm: str) -> List[str]:
    """Text that the critic shows cut off with '...', e.g. '"Partiall..." tab'
    -> ['partiall']. Returns every word-suffix of each run of words before '...',
    so 'pro feature unlimit...' yields 'pro feature unlimit', 'feature unlimit',
    'unlimit'."""
    out: List[str] = []
    for m in re.finditer(r"([^\"().,:;]{1,60}?)\.\.\.", text_norm):
        words = m.group(1).strip().split(" ")
        for i in range(len(words)):
            frag = " ".join(words[i:]).strip()
            if alnum_len(frag) >= 4:
                out.append(frag)
    return out


def truncation_hit(text_norm: str, key: str) -> Optional[str]:
    """If the finding shows a truncated form of `key` (e.g. 'partiall...' for
    'partially paid'), return that fragment."""
    for frag in _truncated_fragments(text_norm):
        if len(frag) < len(key) and key.startswith(frag):
            return frag
    return None
