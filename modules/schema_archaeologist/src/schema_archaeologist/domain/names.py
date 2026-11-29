"""Name similarity: tokenised, rare-token-weighted, with abbreviation and plural handling.

String similarity only, no embeddings (ticket 007). `artist_id`, `ArtistId` and `artistID` all
become the tokens `artist`, `id`; `custkey` also yields `cust`, `key`; `categories` becomes
`category`; `cust` matches `customer` as an abbreviation.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable

_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
# Suffixes that glue onto a word in names such as `custkey` or `empno`.
_SUFFIXES = ("key", "id", "no", "num", "code")
_MIN_ABBREVIATION = 3


def _singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("sses", "ches", "shes", "xes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokens(name: str) -> list[str]:
    words = [w.lower() for w in _WORDS.findall(name)]
    result = []
    for word in words:
        for suffix in _SUFFIXES:
            if word.endswith(suffix) and len(word) - len(suffix) >= 2:
                result += [_singular(word[: -len(suffix)]), suffix]
                break
        else:
            result.append(_singular(word))
    return result


def _match(a: str, b: str) -> bool:
    if a == b:
        return True
    short, long = sorted((a, b), key=len)
    return len(short) >= _MIN_ABBREVIATION and long.startswith(short)


class NameIndex:
    """Token weights for one source: a token that appears in many names says little."""

    def __init__(self, names: Iterable[str]) -> None:
        documents = [set(tokens(name)) for name in names]
        self._count = max(len(documents), 1)
        self._frequency = Counter(token for document in documents for token in document)

    def weight(self, token: str) -> float:
        return math.log(1 + self._count / (1 + self._frequency[token]))

    def similarity(self, a: str, b: str) -> float:
        """Weighted share of tokens that match across the two names, in [0, 1]."""
        left, right = set(tokens(a)), set(tokens(b))
        if not left or not right:
            return 0.0
        matched = {t for t in left if any(_match(t, u) for u in right)}
        matched |= {u for u in right if any(_match(u, t) for t in left)}
        total = sum(self.weight(t) for t in left | right)
        return sum(self.weight(t) for t in matched) / total if total else 0.0
