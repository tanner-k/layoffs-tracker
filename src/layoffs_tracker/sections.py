"""Filing text and verbatim quotes, stored in `data/sections.parquet` (ADR 0005).

Text only: nothing here labels a filing. Labels come from `filings.parquet` (ADR 0004).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

import polars as pl

from layoffs_tracker import sec
from layoffs_tracker.jev.label import listing_from_row, split_sentences

SECTIONS_PATH = Path("data/sections.parquet")
SECTIONS_SCHEMA: dict[str, pl.DataType] = {
    "adsh": pl.Utf8(),
    "item_205_text": pl.Utf8(),
    "ex99_text": pl.Utf8(),
    "quotes": pl.List(pl.Utf8()),
    "quote_source": pl.Utf8(),  # one of the sources below
}
# Where a row's quotes came from. Reports show only PAPER and JEV_PICK quotes (ADR 0006).
PAPER, KEYWORD, NO_QUOTE = "paper_evidence", "ai_sentences", "none"
JEV_PICK, JEV_NONE = "jev_evidence", "jev_none"  # Jev's pick, or Jev found no such sentence
MAX_QUOTES = 3
# Safe-harbor boilerplate names AI as a risk, not as a reason; never quote it.
BOILERPLATE = re.compile(
    r"forward-looking|safe harbor|actual results|risks and uncertainties|"
    r"private securities litigation",
    re.IGNORECASE,
)
ZSTD_LEVEL = 22  # keeps ~2.6M characters of SEC text near 560 KB
FIRST_TARGET_YEAR = 2026


def normalize(s: str) -> str:
    """Collapse whitespace; the only normalization the verbatim check allows."""
    return " ".join(s.split())


def is_verbatim(quote: str, *texts: str) -> bool:
    """True when `quote` appears, after whitespace normalization, in one of `texts`."""
    q = normalize(quote)
    return bool(q) and any(q in normalize(t) for t in texts)


def ai_sentences(item_205: str, ex99: str, limit: int = MAX_QUOTES) -> list[str]:
    """The first `limit` sentences with an AI term, Item 2.05 before EX-99."""
    sentences = [*split_sentences(item_205), *split_sentences(ex99)]
    hits = dict.fromkeys(
        s for s in sentences if sec.AI_TERMS.search(s) and not BOILERPLATE.search(s)
    )
    return list(hits)[:limit]


def filing_text(fetch: sec.Fetcher, listing: sec.Listing) -> tuple[str, str] | None:
    """(Item 2.05 section, EX-99 text), or None when SEC has no main document."""
    text = sec.main_doc_text(fetch, listing)
    if text is None:
        return None
    try:
        ex99 = sec.ex99_text(fetch, listing)
    except (json.JSONDecodeError, KeyError, TypeError):  # a malformed index.json
        ex99 = ""
    return sec.item_205_section(text), ex99


def section_row(
    adsh: str, texts: tuple[str, str] | None, evidence: str | None
) -> dict[str, object]:
    """One sections row; the paper's quote only when it is verbatim in the fetched text."""
    item, ex99 = texts or ("", "")
    if texts is not None and evidence and is_verbatim(evidence, item, ex99):
        quotes, source = [evidence], PAPER
    else:
        quotes = ai_sentences(item, ex99)
        source = KEYWORD if quotes else NO_QUOTE
    return {
        "adsh": adsh,
        "item_205_text": item,
        "ex99_text": ex99,
        "quotes": quotes,
        "quote_source": source,
    }


def build_sections(
    listings: Sequence[sec.Listing], fetch: sec.Fetcher, evidence: Mapping[str, str]
) -> pl.DataFrame:
    rows = [section_row(f.adsh, filing_text(fetch, f), evidence.get(f.adsh)) for f in listings]
    return pl.DataFrame(rows, schema=SECTIONS_SCHEMA)


def merge_sections(old: pl.DataFrame, new: pl.DataFrame) -> pl.DataFrame:
    """Every old row, plus new rows for filings not yet stored, sorted by adsh."""
    added = new.filter(~pl.col("adsh").is_in(old["adsh"].implode()))
    return pl.concat([old, added]).unique("adsh", keep="first").sort("adsh")


def write_sections(df: pl.DataFrame, path: Path) -> None:
    """Write with fixed settings, so the same rows always give the same bytes."""
    df.write_parquet(path, compression="zstd", compression_level=ZSTD_LEVEL)


def listings_from(raw: pl.DataFrame) -> list[sec.Listing]:
    """Rows of `sec.FILINGS_RAW_SCHEMA` as Listings."""
    return [listing_from_row(r) for r in raw.iter_rows(named=True)]


def backfill_targets(seed: pl.DataFrame, filings: pl.DataFrame) -> set[str]:
    """Every 2026 filing (paper and live), every AI-cited filing and every audited filing."""
    recent = filings.filter(pl.col("file_date").dt.year() >= FIRST_TARGET_YEAR)["adsh"]
    cited = seed.filter(pl.col("ai_reason_audited").fill_null(False) | pl.col("audited"))["adsh"]
    return set(recent) | set(cited)
