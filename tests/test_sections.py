from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest

from layoffs_tracker import cli
from layoffs_tracker.cli import main
from layoffs_tracker.sections import (
    SECTIONS_SCHEMA,
    ai_sentences,
    backfill_targets,
    is_verbatim,
    merge_sections,
    section_row,
    write_sections,
)
from tests.fakes import FakeFetcher, hit
from tests.test_label import filing_doc


def test_evidence_quote_used_when_verbatim() -> None:
    row = section_row(
        "a-1", ("We  will invest in\nAI tools. Other text.", ""), "will invest in AI tools."
    )
    assert row["quotes"] == ["will invest in AI tools."]
    assert row["quote_source"] == "paper_evidence"


def test_non_verbatim_evidence_falls_back_to_ai_sentences() -> None:
    row = section_row(
        "a-1", ("Costs fall. Automation will handle intake.", ""), "AI will replace staff."
    )
    assert row["quotes"] == ["Automation will handle intake."]
    assert row["quote_source"] == "ai_sentences"


def test_missing_main_document_gives_an_empty_row() -> None:
    row = section_row("a-1", None, "anything")
    got = (row["item_205_text"], row["ex99_text"], row["quotes"], row["quote_source"])
    assert got == ("", "", [], "none")


def test_text_without_ai_terms_has_no_quotes() -> None:
    row = section_row("a-1", ("We cut 40 jobs.", "Costs fall."), None)
    assert (row["quotes"], row["quote_source"]) == ([], "none")


def test_verbatim_only_normalizes_whitespace() -> None:
    assert is_verbatim("cut  40\njobs", "We cut 40 jobs.")
    assert not is_verbatim("Cut 40 jobs", "We cut 40 jobs.")
    assert not is_verbatim("cut 40 jobs", "")


def test_ai_sentences_take_item_205_before_ex99_and_cap_at_three() -> None:
    item = "AI one. Plain. AI two."
    ex99 = "AI three. AI four."
    assert ai_sentences(item, ex99) == ["AI one.", "AI two.", "AI three."]


def test_merge_keeps_existing_rows() -> None:
    old = pl.DataFrame([section_row("a", ("Old AI text.", ""), None)], schema=SECTIONS_SCHEMA)
    new = pl.DataFrame(
        [section_row("a", ("New AI text.", ""), None), section_row("b", None, None)],
        schema=SECTIONS_SCHEMA,
    )
    out = merge_sections(old, new)
    assert out["adsh"].to_list() == ["a", "b"] and out["item_205_text"][0] == "Old AI text."


def test_backfill_targets_cover_2026_ai_audit_and_live_months() -> None:
    seed = pl.read_parquet("data/seed/sec_8k_ai_reason_2019.parquet")
    filings = pl.read_parquet("data/filings.parquet")
    t = backfill_targets(seed, filings)
    assert set(seed.filter(pl.col("file_date").dt.year() == 2026)["adsh"]) <= t
    assert set(seed.filter(pl.col("ai_reason_audited").fill_null(False))["adsh"]) <= t
    assert set(seed.filter(pl.col("audited"))["adsh"]) <= t
    assert set(filings.filter(pl.col("file_date") >= date(2026, 10, 1))["adsh"]) <= t


def test_backfill_cli_writes_sections(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = "We will cut 300 employees. Automation tools will take over intake."
    fake = FakeFetcher(
        tmp_path / "sec_cache",
        {'"Item 2.05"|2026-03-01': [hit("a-1", "2026-03-04"), hit("a-2", "2026-03-05")]},
        {"/a1/d1.htm": filing_doc(text)},
    )
    monkeypatch.setattr(cli, "make_fetcher", lambda work: fake)
    seed = pl.DataFrame(
        {
            "adsh": ["a-1", "b-9"],
            "file_date": [date(2026, 3, 4), date(2026, 4, 1)],
            "ai_reason_audited": [True, False],
            "audited": [False, False],
            "evidence_quote": ["not in the text", None],
        }
    )
    filings = seed.select("adsh", "file_date")
    seed.write_parquet(tmp_path / "seed.parquet")
    filings.write_parquet(tmp_path / "filings.parquet")
    out = tmp_path / "sections.parquet"
    args = [
        "--seed",
        str(tmp_path / "seed.parquet"),
        "--filings",
        str(tmp_path / "filings.parquet"),
    ]
    main(["backfill-text", "--work", str(tmp_path), "--out", str(out), *args])
    rows = pl.read_parquet(out)
    assert rows["adsh"].to_list() == ["a-1"]  # a-2 is not a target; b-9 was not found
    assert rows["quote_source"][0] == "ai_sentences"
    assert rows["quotes"][0].to_list() == ["Automation tools will take over intake."]
    assert is_verbatim(rows["quotes"][0][0], rows["item_205_text"][0])


def test_write_sections_is_byte_stable_and_round_trips(tmp_path: Path) -> None:
    df = pl.DataFrame([section_row("a", ("AI text.", ""), None)], schema=SECTIONS_SCHEMA)
    write_sections(df, tmp_path / "a.parquet")
    write_sections(df, tmp_path / "b.parquet")
    assert (tmp_path / "a.parquet").read_bytes() == (tmp_path / "b.parquet").read_bytes()
    assert pl.read_parquet(tmp_path / "a.parquet").equals(df)


def test_ai_sentences_skip_safe_harbor_boilerplate() -> None:
    item = (
        "This report contains forward-looking statements about AI. "
        "Actual results may differ, including risks of automation. "
        "We will use AI tools to handle intake."
    )
    assert ai_sentences(item, "") == ["We will use AI tools to handle intake."]
