from __future__ import annotations

from datetime import date

import polars as pl

from layoffs_tracker.library.exact import company_aliases, exact_match, normalize_text

NAMES = {
    "0000000001": ["Zoom Video Communications, Inc."],
    "0000000002": ["ZoomInfo Technologies Inc."],
    "0000000003": ["PACIFIC BIOSCIENCES OF CALIFORNIA, INC."],
    "0000000004": ["United States Steel Corp"],
    "0000000005": ["Salesforce, Inc.", "salesforce.com, inc."],
    "0000000006": ["Acme Widgets Inc", "GOODYEAR TIRE & RUBBER CO /OH/"],
    "0000000007": ["Acme Tools Inc"],
    "0000000008": ["Cars.com Inc."],
    "0000000009": ["Purple Innovation, Inc."],
    "0000000010": ["ON Semiconductor Corp"],
    "0000000011": ["Rent the Runway, Inc."],
    "0000000012": ["First US Bancshares, Inc."],
    "0000000013": ["The Bancorp, Inc."],
    "0000000014": ["View, Inc."],
}
IDS = {f"company:{c}" for c in NAMES} | {"month:2026-03", "month:2023-01", "month:2025-10"}


def aliases() -> dict[str, str]:
    rows = [{"cik": c, "company": n} for c, names in NAMES.items() for n in names]
    filings = pl.DataFrame(rows).with_columns(pl.lit(date(2026, 3, 2)).alias("file_date"))
    return company_aliases(filings)


def test_normalize_keeps_only_lowercase_words() -> None:
    assert normalize_text("Did Cars.com cite “AI”?") == "did cars com cite ai"


def test_aliases_drop_suffixes_and_keep_two_word_prefixes() -> None:
    a = aliases()
    assert a["salesforce"] == a["salesforce com"] == "company:0000000005"
    assert a["pacific biosciences"] == "company:0000000003"
    assert a["zoom video"] == "company:0000000001"
    assert a["zoominfo technologies"] == "company:0000000002"
    assert a["cars com"] == "company:0000000008"
    assert a["goodyear tire rubber"] == "company:0000000006"


def test_aliases_skip_generic_and_shared_names() -> None:
    a = aliases()
    assert "united states" not in a and "pacific" not in a
    assert "purple" not in a and "zoominfo" not in a  # a lone first word is never an alias
    assert "acme" not in a and a["acme tools"] == "company:0000000007"


def test_company_beats_month() -> None:
    q = "Did Salesforce blame AI for its January 2023 layoffs?"
    assert exact_match(q, aliases(), IDS) == "company:0000000005"


def test_month_alone_matches_its_report() -> None:
    assert exact_match("How many filings in March 2026?", aliases(), IDS) == "month:2026-03"
    assert exact_match("filings for 2026-03", aliases(), IDS) == "month:2026-03"
    assert exact_match("Show me Mar 2026", aliases(), IDS) == "month:2026-03"


def test_no_exact_match_falls_through() -> None:
    a = aliases()
    assert exact_match("Layoff filings in December 2027", a, IDS) is None
    assert exact_match("How many layoffs in the United States?", a, IDS) is None
    assert exact_match("Did Salesforce or Cars.com cite AI?", a, IDS) is None
    assert exact_match("Compare March 2026 with January 2023", a, IDS) is None
    assert exact_match("Did Zoom cite AI?", a, IDS) is None
    assert exact_match("purple monkey dishwasher", a, IDS) is None


def test_aliases_never_start_or_end_with_a_function_word() -> None:
    a = aliases()
    assert "on semiconductor" not in a and "rent the" not in a and "first us" not in a
    assert a["rent the runway"] == "company:0000000011"
    assert a["first us bancshares"] == "company:0000000012"
    assert a["bancorp"] == "company:0000000013"  # a leading "the" is dropped


def test_iso_month_needs_a_dash_in_the_question() -> None:
    a = aliases()
    assert exact_match("How many in 2025? 10 of them cited AI?", a, IDS) is None
    assert exact_match("filings for 2025-10", a, IDS) == "month:2025-10"


def test_an_unconfirmed_company_falls_back_to_the_month() -> None:
    a, q = aliases(), "Can I view the data for March 2026?"
    assert exact_match(q, a, IDS) == "company:0000000014"
    assert exact_match(q, a, IDS, confirm=lambda rid: False) == "month:2026-03"


def test_a_company_without_a_report_falls_back_to_the_month() -> None:
    ids = IDS - {"company:0000000005"}
    q = "Did Salesforce blame AI for its January 2023 layoffs?"
    assert exact_match(q, aliases(), ids) == "month:2023-01"
