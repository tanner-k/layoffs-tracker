from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from layoffs_tracker.library.reports import (
    LIBRARY_FILES,
    MAX_SUMMARY_WORDS,
    build_library,
    build_reports,
    company_reports,
    edgar_index_url,
    label_words,
    month_reports,
    read_reports,
    topic_reports,
    write_reports,
)
from layoffs_tracker.schema import FILINGS_SCHEMA
from layoffs_tracker.sections import (
    JEV_NONE,
    JEV_PICK,
    KEYWORD,
    PAPER,
    SECTIONS_SCHEMA,
    is_verbatim,
    section_row,
)

CIK = "0000012345"


def section(adsh: str, source: str, quotes: list[str]) -> dict[str, Any]:
    return {
        "adsh": adsh,
        "item_205_text": " ".join(quotes),
        "ex99_text": "",
        "quotes": quotes,
        "quote_source": source,
    }


def filing(
    adsh: str, name: str, d: date, ai: bool | None, role: str | None = None
) -> dict[str, Any]:
    return {
        "adsh": adsh,
        "cik": CIK,
        "company": name,
        "file_date": d,
        "is_amendment": False,
        "headcount": 300,
        "ai_reason": ai,
        "ai_role": role,
        "label_method": "jev" if d >= date(2026, 10, 1) else "paper_audited",
        "jev_model": None,
        "labeled_at": d,
    }


def frames(
    rows: list[dict[str, Any]], texts: dict[str, tuple[str, str] | None]
) -> tuple[pl.DataFrame, pl.DataFrame]:
    sections = [section_row(a, t, None) for a, t in texts.items()]
    return pl.DataFrame(rows, schema=FILINGS_SCHEMA), pl.DataFrame(sections, schema=SECTIONS_SCHEMA)


def real_data() -> tuple[pl.DataFrame, pl.DataFrame, dict[str, Any]]:
    latest = json.loads(Path("data/latest.json").read_text())
    return (
        pl.read_parquet("data/filings.parquet"),
        pl.read_parquet("data/sections.parquet"),
        latest,
    )


def test_unresolved_is_never_called_cited_or_not_cited() -> None:
    w = label_words(None, None)
    assert "unresolved" in w and "cited AI" not in w and "did not cite" not in w
    assert label_words(True, "reinvest_in_ai") == "cited AI: savings moved into AI"
    assert label_words(False, None) == "did not cite AI"


def test_unresolved_company_summary_says_unresolved() -> None:
    filings, sections = frames(
        [filing("u-1", "Acme", date(2026, 10, 2), None)], {"u-1": ("AI may help.", "")}
    )
    r = company_reports(filings, sections)[0]
    assert "unresolved" in r.summary and "cited AI" not in r.summary
    assert "did not cite" not in r.summary


def test_edgar_index_url() -> None:
    assert edgar_index_url(CIK, "0001193125-26-076557") == (
        "https://www.sec.gov/Archives/edgar/data/12345/000119312526076557/"
        "0001193125-26-076557-index.htm"
    )


def test_company_report_uses_latest_name_and_lists_old_names() -> None:
    filings, sections = frames(
        [
            filing("o-1", "Old Co", date(2020, 3, 2), False),
            filing("n-1", "New Co", date(2026, 3, 2), False),
        ],
        {},
    )
    r = company_reports(filings, sections)[0]
    assert r.id == f"company:{CIK}" and r.title == "New Co" and "Old Co" in r.summary


def test_quotes_only_for_cited_or_unresolved_filings() -> None:
    rows = [
        filing("cited-adsh", "Acme", date(2026, 3, 2), True, "ai_does_work"),
        filing("unresolved-adsh", "Acme", date(2026, 10, 2), None),
        filing("not-adsh", "Acme", date(2025, 3, 2), False),
    ]
    sections = pl.DataFrame(
        [
            section(a, JEV_PICK, [f"AI will help {a}."])
            for a in ("cited-adsh", "unresolved-adsh", "not-adsh")
        ],
        schema=SECTIONS_SCHEMA,
    )
    report = company_reports(pl.DataFrame(rows, schema=FILINGS_SCHEMA), sections)[0]
    assert {c.adsh for c in report.citations} == {"cited-adsh", "unresolved-adsh"}


def test_quotes_name_their_source_and_keyword_quotes_stay_hidden() -> None:
    months = {"p": 3, "j": 4, "k": 5, "n": 6}
    rows = [filing(a, "Acme", date(2026, m, 2), True, "ai_does_work") for a, m in months.items()]
    sections = pl.DataFrame(
        [
            section("p", PAPER, ["AI does p."]),
            section("j", JEV_PICK, ["AI does j."]),
            section("k", KEYWORD, ["AI does k."]),
            section("n", JEV_NONE, []),
        ],
        schema=SECTIONS_SCHEMA,
    )
    r = company_reports(pl.DataFrame(rows, schema=FILINGS_SCHEMA), sections)[0]
    assert [(c.adsh, c.source) for c in r.citations] == [("p", PAPER), ("j", JEV_PICK)]
    assert "**Acme, March 2026** (quote checked in the paper's audit):\n> AI does p." in r.body_md
    assert "**Acme, April 2026** (quote picked by Jev):\n> AI does j." in r.body_md
    assert "AI does k." not in r.body_md
    assert (
        "**Acme, June 2026:** Jev did not find a sentence that clearly ties AI to this layoff."
        in (r.body_md)
    )


def test_company_without_text_has_facts_and_no_quotes() -> None:
    filings, sections = frames(
        [filing("a-1", "Acme", date(2026, 3, 2), True, "ai_does_work")], {"a-1": None}
    )
    r = company_reports(filings, sections)[0]
    assert r.citations == () and "March 2026" in r.body_md and r.url


def test_company_missing_from_sections_still_gets_a_report() -> None:
    filings, sections = frames([filing("a-1", "Acme", date(2021, 3, 2), False)], {})
    r = company_reports(filings, sections)[0]
    assert r.citations == () and "March 2021" in r.summary


def test_month_counts_match_latest() -> None:
    filings, sections, latest = real_data()
    by_id = {r.id: r for r in month_reports(filings, sections, latest)}
    assert len(by_id) == len(latest["sec_monthly"])
    for m in latest["sec_monthly"]:
        assert f"{m['filings']} " in by_id[f"month:{m['month']}"].summary


def test_summaries_are_short_and_citations_verbatim() -> None:
    filings, sections, latest = real_data()
    text = {r["adsh"]: (r["item_205_text"], r["ex99_text"]) for r in sections.iter_rows(named=True)}
    for r in build_reports(filings, sections, latest):
        assert len(r.summary.split()) <= MAX_SUMMARY_WORDS, r.id
        assert r.summary.startswith(r.title), r.id
        assert all(is_verbatim(c.quote, *text[c.adsh]) for c in r.citations), r.id


def test_no_unresolved_filing_is_called_cited_or_not_cited() -> None:
    filings, sections, _ = real_data()
    unresolved = filings.filter(pl.col("ai_reason").is_null())
    assert unresolved.height >= 1
    by_id = {r.id: r for r in company_reports(filings, sections)}
    for cik, adsh in unresolved.select("cik", "adsh").iter_rows():
        row = next(x for x in by_id[f"company:{cik}"].body_md.splitlines() if adsh in x)
        assert "AI label unresolved" in row
        assert "cited AI" not in row and "did not cite" not in row


def test_topic_ids_are_exactly_the_five_slugs() -> None:
    _, _, latest = real_data()
    assert [r.id for r in topic_reports(latest)] == [
        "topic:about",
        "topic:ai-roles",
        "topic:ai-share-by-year",
        "topic:method",
        "topic:warn",
    ]


def test_reports_write_identical_bytes_twice(tmp_path: Path) -> None:
    reports = build_reports(*real_data())
    write_reports(reports, tmp_path / "a.jsonl")
    write_reports(reports, tmp_path / "b.jsonl")
    assert (tmp_path / "a.jsonl").read_bytes() == (tmp_path / "b.jsonl").read_bytes()
    assert read_reports(tmp_path / "a.jsonl") == reports
    assert [r.id for r in reports] == sorted(r.id for r in reports)


def test_company_rows_name_the_label_method() -> None:
    filings, sections = frames(
        [
            filing("p-1", "Acme", date(2026, 3, 2), True, "ai_does_work"),
            filing("j-1", "Acme", date(2026, 10, 2), None),
        ],
        {},
    )
    rows = [x for x in company_reports(filings, sections)[0].body_md.splitlines() if "-1](" in x]
    assert "paper audit" in rows[0] and "Jev" in rows[1]


def test_month_report_has_the_warn_national_count() -> None:
    filings, sections, latest = real_data()
    w = next(x for x in latest["warn_monthly"] if x["month"] == "2026-03")
    r = next(x for x in month_reports(filings, sections, latest) if x.id == "month:2026-03")
    assert (
        f"{w['notices']:,} WARN notices" in r.body_md and f"{w['workers']:,} workers" in r.body_md
    )


def test_build_library_writes_only_reports_and_is_byte_stable(tmp_path: Path) -> None:
    for out in ("a", "b"):
        n = build_library(*real_data(), tmp_path / out)
    assert {f.name for f in (tmp_path / "a").iterdir()} == set(LIBRARY_FILES)
    assert n == len((tmp_path / "a" / "reports.jsonl").read_text().splitlines())
    for f in LIBRARY_FILES:
        assert (tmp_path / "a" / f).read_bytes() == (tmp_path / "b" / f).read_bytes()
