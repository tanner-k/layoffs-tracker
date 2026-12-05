"""Jev picks the sentence that ties AI to the layoff, for reports that show quotes (ADR 0006)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from layoffs_tracker.jev.evidence import NONE, pick_quotes, question
from layoffs_tracker.schema import FILINGS_SCHEMA
from layoffs_tracker.sections import SECTIONS_SCHEMA, section_row
from tests.fakes import FakeTransport

PRODUCT = "Square AI helps sellers."
REASON = "Smaller teams using AI will automate more work."
VIEW = (
    {"id": "a0", "source": "ex99", "text": PRODUCT},
    {"id": "a1", "source": "ex99", "text": REASON},
)


def filing(adsh: str, ai: bool | None) -> dict[str, Any]:
    d = date(2026, 3, 2)
    return {
        "adsh": adsh,
        "cik": "0000012345",
        "company": "Acme",
        "file_date": d,
        "is_amendment": False,
        "headcount": None,
        "ai_reason": ai,
        "ai_role": "ai_does_work" if ai else None,
        "label_method": "paper_audited",
        "jev_model": None,
        "labeled_at": d,
    }


def frames(
    labels: dict[str, bool | None], paper: dict[str, str] | None = None
) -> tuple[pl.DataFrame, pl.DataFrame]:
    paper = paper or {}
    text = ("", f"{PRODUCT} {REASON}")
    sections = [section_row(a, text, paper.get(a)) for a in labels]
    filings = [filing(a, ai) for a, ai in labels.items()]
    return pl.DataFrame(sections, schema=SECTIONS_SCHEMA), pl.DataFrame(
        filings, schema=FILINGS_SCHEMA
    )


def no_key() -> FakeTransport:
    raise AssertionError("asked for the Jev key with nothing to ask")


def test_question_offers_each_sentence_and_none() -> None:
    q = question("x-1", VIEW)
    assert q["type"] == "choice" and list(q["criteria"]) == ["a0", "a1", NONE]
    assert "state.items[x-1]" in q["instructions"] and REASON in q["criteria"]["a1"]


def test_jev_replaces_keyword_quotes_only_where_reports_show_quotes(tmp_path: Path) -> None:
    sections, filings = frames(
        {"cited": True, "unresolved": None, "not": False, "paper": True}, {"paper": REASON}
    )
    fake = FakeTransport(evidence={"cited": "a1", "unresolved": NONE})
    out = pick_quotes(sections, filings, lambda: fake, tmp_path, max_calls=5)
    got = {r["adsh"]: (r["quote_source"], r["quotes"]) for r in out.iter_rows(named=True)}
    assert got == {
        "cited": ("jev_evidence", [REASON]),
        "unresolved": ("jev_none", []),
        "not": ("ai_sentences", [PRODUCT, REASON]),
        "paper": ("paper_evidence", [REASON]),
    }
    assert {k for b in fake.bodies for k in b["questions"]} == {
        "cited_evidence",
        "unresolved_evidence",
    }
    assert out["adsh"].to_list() == sections["adsh"].to_list()
    assert sections.filter(pl.col("adsh") == "cited")["quote_source"].item() == "ai_sentences"


def test_nothing_to_ask_needs_no_key(tmp_path: Path) -> None:
    sections, filings = frames({"not": False, "paper": True}, {"paper": REASON})
    assert pick_quotes(sections, filings, no_key, tmp_path, max_calls=5).equals(sections)


def test_call_cap_leaves_rows_for_the_next_run(tmp_path: Path) -> None:
    sections, filings = frames({"cited": True})
    assert pick_quotes(sections, filings, FakeTransport, tmp_path, max_calls=0).equals(sections)


def test_rerun_reads_the_cache(tmp_path: Path) -> None:
    sections, filings = frames({"cited": True})
    first = pick_quotes(sections, filings, FakeTransport, tmp_path, max_calls=5)
    again = FakeTransport()
    assert pick_quotes(sections, filings, lambda: again, tmp_path, max_calls=5).equals(first)
    assert again.calls == 0


def test_a_pick_needs_jev_sure_some_sentence_ties_ai(tmp_path: Path) -> None:
    labels: dict[str, bool | None] = {"sure": True, "unsure": True}
    sections, filings = frames(labels)
    fake = FakeTransport(
        evidence={"sure": {"a1": 0.6, NONE: 0.19}, "unsure": {"a1": 0.6, NONE: 0.2}}
    )
    out = pick_quotes(sections, filings, lambda: fake, tmp_path, max_calls=5)
    got = dict(out.select("adsh", "quote_source").iter_rows())
    assert got == {"sure": "jev_evidence", "unsure": "jev_none"}
