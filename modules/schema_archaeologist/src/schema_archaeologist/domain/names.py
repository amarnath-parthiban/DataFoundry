"""Name similarity: tokenised, rare-token-weighted, with abbreviation and plural handling.

String similarity only, no embeddings (ticket 007). `artist_id`, `ArtistId` and `artistID` all
become the tokens `artist`, `id`; `custkey` also yields `cust`, `key`; `categories` becomes
`category`; `cust` matches `customer` as an abbreviation.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence

_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
# Suffixes that glue onto a word in names such as `custkey` or `empno`.
_SUFFIXES = ("key", "id", "no", "num", "code")
_MIN_ABBREVIATION = 3
_MIN_WORD = 4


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


def table_prefix(columns: Sequence[str]) -> str:
    """The head that every column of one table shares, such as `o_` in TPC-H's `o_orderkey`
    and `o_custkey`. It marks the table, not the column, so names are compared without it.
    Empty unless the table has at least two columns and each is `<head>_<rest>`."""
    heads = {column.partition("_")[0] for column in columns}
    if len(columns) < 2 or len(heads) != 1:
        return ""
    prefix = f"{heads.pop()}_"
    if not prefix[:-1] or any(not c.startswith(prefix) or c == prefix for c in columns):
        return ""
    return prefix


class NameIndex:
    """Token weights for one source: a token that appears in many names says little.

    A run-together token is split where it ends with another of the source's words (`_MIN_WORD`
    letters or more), as a role often leads a reference's name: with a table `address`,
    `billtoaddressid` becomes `billto`, `address`, `id`. It is split where it starts with an
    entity, a word of a table's name: with a table `product`, `productphotoid` becomes
    `product`, `photo`, `id`. Other leading words may be abbreviations (`cust`, `addr`) that
    would cut a word in two."""

    def __init__(self, names: Iterable[str], entities: Iterable[str] = ()) -> None:
        names = list(names)
        self._words = {t for name in names for t in tokens(name) if len(t) >= _MIN_WORD}
        self._entities = {t for name in entities for t in tokens(name) if len(t) >= _MIN_WORD}
        self._tokens: dict[str, list[str]] = {}
        documents = [set(self.tokens(name)) for name in names]
        self._count = max(len(documents), 1)
        self._frequency = Counter(token for document in documents for token in document)

    def _split(self, token: str) -> list[str]:
        """Split off the longest known word that ends the token, or the longest entity that
        starts it."""
        parts = [
            (len(word), [token[: -len(word)], word])
            for word in self._words
            if len(token) - len(word) >= 2 and token.endswith(word)
        ] + [
            (len(word), [word, token[len(word) :]])
            for word in self._entities
            if len(token) - len(word) >= 2 and token.startswith(word)
        ]
        if not parts:
            return [token]
        _, (head, tail) = max(parts, key=lambda p: (p[0], p[1]))
        return [*self._split(head), *self._split(tail)]

    def tokens(self, name: str) -> list[str]:
        if name not in self._tokens:
            self._tokens[name] = [part for token in tokens(name) for part in self._split(token)]
        return self._tokens[name]

    def weight(self, token: str) -> float:
        return math.log(1 + self._count / (1 + self._frequency[token]))

    def coverage(self, names: Iterable[str], target: str, ignore: Iterable[str] = ()) -> float:
        """Weighted share of `target`'s tokens, `ignore` aside, that a token of `names` matches,
        in [0, 1]: `vendorid` covers `vendor`, and `o_custkey` covers `customer`."""
        wanted = set(self.tokens(target)) - set(ignore)
        have = {t for name in names for t in self.tokens(name)}
        total = sum(self.weight(t) for t in wanted)
        matched = sum(self.weight(t) for t in wanted if any(_match(t, u) for u in have))
        return matched / total if total else 0.0

    def similarity(self, a: str, b: str) -> float:
        """Weighted share of tokens that match across the two names, in [0, 1]."""
        left, right = set(self.tokens(a)), set(self.tokens(b))
        if not left or not right:
            return 0.0
        matched = {t for t in left if any(_match(t, u) for u in right)}
        matched |= {u for u in right if any(_match(u, t) for t in left)}
        total = sum(self.weight(t) for t in left | right)
        return sum(self.weight(t) for t in matched) / total if total else 0.0
