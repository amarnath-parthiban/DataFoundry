"""Realistic values for random text columns (issue #61), never taken from the source.

A column's Text class is the first of email, URL, postal code, phone and person name whose
pattern matches at least `CLASS_SHARE` of its fitted values, else free text; the share each
pattern matches is the Evidence. Emails, URLs and names come from built-in word lists, on the
reserved example.com domain. Phones and postal codes keep a shape (digits masked to 9, letters
to A) that at least `rare_label_min_rows` fitted values share, filled with fresh characters.
Free text is placeholder Latin cut to a length in the source's range.
"""

import re
from collections import Counter
from collections.abc import Sequence

import numpy as np

from data_mirage.domain.model import TextClass, TextKind

CLASS_SHARE = 0.8
# Tried in order; full matches only.
PATTERNS: dict[TextKind, re.Pattern[str]] = {
    "email": re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}"),
    "url": re.compile(r"(?:https?|ftp)://\S+|www\.\S+\.\S+", re.IGNORECASE),
    "postal_code": re.compile(r"(?=\D*\d)[A-Z0-9]{2,5}(?:[ -][A-Z0-9]{2,4})?"),
    "phone": re.compile(r"(?=(?:\D*\d){7})\+?[0-9 ().-]{7,20}"),
    "person_name": re.compile(r"[A-Z][a-z'-]+(?: [A-Z][a-z'-]+){1,3}"),
}
_DEFAULT_SHAPE = {"postal_code": "99999", "phone": "999-999-9999"}
_FILL = {"9": "0123456789", "A": "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}
_FIRST = (
    "Ada", "Alan", "Amara", "Bruno", "Chen", "Dana", "Elena", "Farah", "Grace", "Hiro", "Ines",
    "Jonas", "Kofi", "Lena", "Mateo", "Nadia", "Omar", "Priya", "Quinn", "Rosa", "Sven", "Tara",
    "Uma", "Viktor", "Wanjiru", "Yara", "Zane",
)  # fmt: skip
_LAST = (
    "Abara", "Berg", "Castillo", "Dimitrov", "Eriksen", "Fontaine", "Gallo", "Haddad",
    "Ivanova", "Jensen", "Kowalski", "Lindqvist", "Moreau", "Nakamura", "Okafor", "Petrov",
    "Quispe", "Rossi", "Sato", "Tanaka", "Urban", "Varga", "Weber", "Xu", "Yilmaz", "Zimmer",
)  # fmt: skip
_LOREM = (
    "lorem", "ipsum", "dolor", "sit", "amet", "consectetur", "adipiscing", "elit", "sed",
    "do", "eiusmod", "tempor", "incididunt", "ut", "labore", "et", "dolore", "magna",
    "aliqua", "enim", "ad", "minim", "veniam", "quis", "nostrud", "exercitation", "ullamco",
    "laboris", "nisi", "aliquip", "ex", "ea", "commodo", "consequat", "duis", "aute",
    "irure", "in", "reprehenderit", "voluptate", "velit", "esse", "cillum", "fugiat",
    "nulla", "pariatur", "excepteur", "sint", "occaecat", "cupidatat", "non", "proident",
    "sunt", "culpa", "qui", "officia", "deserunt", "mollit", "anim", "id", "est", "laborum",
)  # fmt: skip


def classify(values: Sequence[str]) -> TextClass:
    shares = {
        kind: sum(1 for v in values if pattern.fullmatch(v)) / max(len(values), 1)
        for kind, pattern in PATTERNS.items()
    }
    kind: TextKind = next((k for k, share in shares.items() if share >= CLASS_SHARE), "free_text")
    return TextClass(kind=kind, shares={k: round(s, 6) for k, s in shares.items() if s})


def generate_text(
    text: TextClass, values: Sequence[str], n: int, min_rows: int, rng: np.random.Generator
) -> list[str]:
    """`n` values of the column's class; `values` give only lengths and common shapes."""
    kind = text.kind
    if kind in _DEFAULT_SHAPE:
        return _shaped(kind, values, n, min_rows, rng)
    if kind == "free_text":
        return _free_text([len(v) for v in values], n, rng)
    first = rng.integers(0, len(_FIRST), n).tolist()
    last = rng.integers(0, len(_LAST), n).tolist()
    if kind == "person_name":
        return [f"{_FIRST[a]} {_LAST[b]}" for a, b in zip(first, last, strict=True)]
    if kind == "email":
        numbers = rng.integers(1, 1000, n).tolist()
        return [
            f"{_FIRST[a]}.{_LAST[b]}{k}@example.com".lower()
            for a, b, k in zip(first, last, numbers, strict=True)
        ]
    words = rng.integers(0, len(_LOREM), (n, 2)).tolist()
    return [f"https://example.com/{_LOREM[a]}-{_LOREM[b]}" for a, b in words]


def _shaped(
    kind: TextKind, values: Sequence[str], n: int, min_rows: int, rng: np.random.Generator
) -> list[str]:
    counts = Counter(_mask(v) for v in values if PATTERNS[kind].fullmatch(v))
    common = sorted((s, c) for s, c in counts.items() if c >= min_rows)
    common = common or [(_DEFAULT_SHAPE[kind], 1)]
    weights = np.asarray([c for _, c in common], dtype=float)
    shapes = [common[i][0] for i in rng.choice(len(common), n, p=weights / weights.sum())]
    # 260 is a multiple of 10 and 26, so each pool is drawn uniformly.
    draws = iter(rng.integers(0, 260, sum(map(len, shapes))).tolist())
    return ["".join(_fill(c, next(draws)) for c in shape) for shape in shapes]


def _mask(value: str) -> str:
    return "".join("9" if c.isdigit() else "A" if c.isalpha() else c for c in value)


def _fill(c: str, draw: int) -> str:
    pool = _FILL.get(c)
    return pool[draw % len(pool)] if pool else c


def _free_text(lengths: Sequence[int], n: int, rng: np.random.Generator) -> list[str]:
    """Each value starts at a random word of one long placeholder stream; the stream has
    `longest` words after any start, so no value runs off its end."""
    sizes = rng.integers(min(lengths), max(lengths) + 1, n).tolist()
    starts_among = 4 * n
    drawn = rng.integers(0, len(_LOREM), starts_among + max(lengths)).tolist()
    words = [_LOREM[i] for i in drawn]
    offsets = np.cumsum([0] + [len(w) + 1 for w in words[:starts_among]])
    stream = " ".join(words)
    chosen = offsets[rng.integers(0, starts_among, n)].tolist() if n else []
    return [stream[s : s + size].capitalize() for s, size in zip(chosen, sizes, strict=True)]
