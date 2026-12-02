"""Exact company and month matches, tried before embeddings (design §3).

The design adds an exact company-name match when the eval shows company questions failing;
months follow the same rule. The browser repeats this logic from `aliases.json`, so every step
is plain string work that is easy to port: lowercase, letters and digits only, whole words.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Mapping

import polars as pl

SUFFIXES = {
    "inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "plc",
    "nv", "sa", "ag", "lp", "llc", "holdings", "holding", "group",
}  # fmt: skip
# ponytail: a hand-kept list of words too generic to name a company alone ("united states",
# "pacific"). An alias made only of these is dropped. Grow it when the eval shows a collision.
COMMON = {
    "the", "of", "and", "a", "an", "new", "york", "united", "states", "america", "american",
    "national", "international", "global", "first", "general", "great", "north", "south",
    "east", "west", "northern", "southern", "eastern", "western", "central", "pacific",
    "atlantic", "texas", "california", "technologies", "technology", "systems", "solutions",
    "services", "industries", "partners", "capital", "energy", "health", "healthcare", "bank",
    "financial", "therapeutics", "pharmaceuticals", "bio", "data", "digital", "software",
    "media", "communications", "brands", "resources", "trust", "home", "life", "power", "ai",
}  # fmt: skip
STATE_TAG = re.compile(r"/[A-Za-z]{2,3}/")
MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4,
    "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}  # fmt: skip
MONTH_WORD = re.compile(rf"\b({'|'.join(MONTHS)}) (\d{{4}})\b")
MONTH_ISO = re.compile(r"\b(\d{4}) (\d{2})\b")


def normalize_text(s: str) -> str:
    """Lowercase, everything but a-z and 0-9 becomes a space, spaces collapsed."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s.lower()).split())


def name_tokens(name: str) -> list[str]:
    tokens = normalize_text(STATE_TAG.sub(" ", name)).split()
    while tokens and tokens[-1] in SUFFIXES:
        tokens.pop()
    return tokens


def specific(tokens: list[str]) -> bool:
    return any(t not in COMMON for t in tokens)


def company_aliases(filings: pl.DataFrame) -> dict[str, str]:
    """alias -> company report id: each name a CIK used, and its leading runs of 2+ words,
    with legal suffixes dropped. A lone first word is never an alias ("purple", "office"), and
    aliases two companies share are dropped."""
    owners: dict[str, set[str]] = defaultdict(set)
    for cik, name in filings.select("cik", "company").unique().iter_rows():
        rid, tokens = f"company:{cik}", name_tokens(name)
        if not tokens:
            continue
        prefixes = [tokens[:k] for k in range(2, len(tokens) + 1)]
        for p in [tokens, *prefixes]:
            if specific(p):
                owners[" ".join(p)].add(rid)
    return {alias: next(iter(r)) for alias, r in sorted(owners.items()) if len(r) == 1}


def company_hits(q: str, aliases: Mapping[str, str]) -> set[str]:
    """Report ids of the longest non-overlapping aliases found as whole words in `q`."""
    padded, taken, hits = f" {q} ", [False] * (len(q) + 2), set()
    for alias in sorted((a for a in aliases if f" {a} " in padded), key=len, reverse=True):
        start = padded.index(f" {alias} ") + 1
        span = range(start, start + len(alias))
        if not any(taken[i] for i in span):
            for i in span:
                taken[i] = True
            hits.add(aliases[alias])
    return hits


def month_hits(q: str) -> set[str]:
    found = {f"month:{y}-{MONTHS[m]:02d}" for m, y in MONTH_WORD.findall(q)}
    found |= {f"month:{y}-{m}" for y, m in MONTH_ISO.findall(q) if 1 <= int(m) <= 12}
    return found


def exact_match(question: str, aliases: Mapping[str, str], ids: Collection[str]) -> str | None:
    """One named company, else one named month, if its report exists; otherwise None."""
    q = normalize_text(question)
    for hits in (company_hits(q, aliases), month_hits(q)):
        if len(hits) == 1:
            (rid,) = hits
            return rid if rid in ids else None
        if hits:
            return None
    return None
