"""Company, month and topic reports for the ask box (design §1-2).

Labels come from `filings.parquet` only (ADR 0004); quotes from `sections.parquet` (ADR 0005),
shown only when the paper's audit checked them or Jev picked them (ADR 0006).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from itertools import groupby
from operator import itemgetter
from pathlib import Path
from typing import Any, Literal

import polars as pl

from layoffs_tracker.months import METHOD_SWITCH, month_end, parse_month
from layoffs_tracker.sec import ARCHIVE_URL
from layoffs_tracker.sections import JEV_NONE, JEV_PICK, NO_QUOTE, PAPER

MAX_SUMMARY_WORDS = 60
LIBRARY_DIR = Path("data/library")
LIBRARY_FILES = ("reports.jsonl",)  # the portfolio renders a page per line; Pagefind indexes them
ROLE_WORDS: dict[str, str] = {
    "ai_does_work": "AI or automation will do the work",
    "reinvest_in_ai": "savings moved into AI",
    "ai_strategy_framing": "AI-era strategy framing",
}
FORM = "8-K Item 2.05"
METHOD_WORDS = {"paper_audited": "paper audit", "jev": "Jev"}
QUOTE_WORDS = {PAPER: "checked in the paper's audit", JEV_PICK: "picked by Jev"}  # shown
NO_SENTENCE = "Jev did not find a sentence that clearly ties AI to this layoff."

Row = Mapping[str, Any]
Quotes = Mapping[str, tuple[str, list[str]]]  # adsh -> (quote source, quotes)


@dataclass(frozen=True)
class Citation:
    adsh: str
    quote: str
    source: str  # a QUOTE_WORDS key


@dataclass(frozen=True)
class Report:
    id: str
    kind: Literal["company", "month", "topic", "answer"]
    title: str
    summary: str
    body_md: str
    url: str | None
    citations: tuple[Citation, ...]


# --- wording -------------------------------------------------------------------------
def label_words(ai_reason: bool | None, ai_role: str | None) -> str:
    """How a filing's label reads; an unresolved filing is never called cited or not cited."""
    if ai_reason is None:
        return "AI label unresolved"
    if not ai_reason:
        return "did not cite AI"
    words = ROLE_WORDS.get(ai_role or "")
    return f"cited AI: {words}" if words else "cited AI"


def edgar_index_url(cik: str, adsh: str) -> str:
    return f"{ARCHIVE_URL}/{int(cik)}/{adsh.replace('-', '')}/{adsh}-index.htm"


def month_words(d: date) -> str:
    return d.strftime("%B %Y")


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def fit(head: str, items: Sequence[str], tail: str = ".", sep: str = "; ") -> str:
    """`head` plus as many `items` as fit in MAX_SUMMARY_WORDS, then 'and N more'."""
    for k in range(len(items), -1, -1):
        more = f"{sep}and {len(items) - k} more" if k < len(items) else ""
        text = head + sep.join(items[:k]) + more + tail
        if len(text.split()) <= MAX_SUMMARY_WORDS:
            return text
    return head.rstrip(" :;,") + tail


# --- shared pieces -------------------------------------------------------------------
def quotes_by_adsh(sections: pl.DataFrame) -> dict[str, tuple[str, list[str]]]:
    return {
        r["adsh"]: (r["quote_source"], list(r["quotes"])) for r in sections.iter_rows(named=True)
    }


def quote_source(r: Row, quotes: Quotes) -> str:
    """Where a shown filing's quotes came from; NO_QUOTE for not-cited or missing filings."""
    if r["ai_reason"] is False:
        return NO_QUOTE
    return quotes.get(r["adsh"], (NO_QUOTE, []))[0]


def citations(rows: Iterable[Row], quotes: Quotes) -> tuple[Citation, ...]:
    """The paper's checked quote or Jev's pick, for filings that cited AI or are unresolved.
    Keyword quotes are never shown, and not-cited filings never get quotes."""
    return tuple(
        Citation(r["adsh"], q, source)
        for r in rows
        if (source := quote_source(r, quotes)) in QUOTE_WORDS
        for q in quotes[r["adsh"]][1]
    )


def filing_table(rows: Sequence[Row], with_company: bool) -> list[str]:
    head = "| Filed | Headcount | AI | Method | Filing |"
    if with_company:
        head = "| Company " + head
    lines = [head, "|" + "---|" * head.count(" | ") + "---|"]
    for r in rows:
        filed = f"{month_words(r['file_date'])} ({r['file_date']:%Y-%m-%d})"
        if r["is_amendment"]:
            filed += ", amendment"
        cells = [
            filed,
            f"{r['headcount']:,}" if r["headcount"] is not None else "not stated",
            label_words(r["ai_reason"], r["ai_role"]),
            METHOD_WORDS.get(r["label_method"], str(r["label_method"])),
            f"[{r['adsh']}]({edgar_index_url(r['cik'], r['adsh'])})",
        ]
        lines.append("| " + " | ".join([r["company"], *cells] if with_company else cells) + " |")
    return lines


def quote_blocks(rows: Sequence[Row], quotes: Quotes) -> list[str]:
    out: list[str] = []
    for r in rows:
        head = f"**{r['company']}, {month_words(r['file_date'])}"
        cited = citations([r], quotes)
        if cited:
            out += ["", f"{head}** (quote {QUOTE_WORDS[cited[0].source]}):"]
            out += [f"> {c.quote}" for c in cited]
        elif quote_source(r, quotes) == JEV_NONE:
            out += ["", f"{head}:** {NO_SENTENCE}"]
    return out


# --- company reports -----------------------------------------------------------------
def company_report(cik: str, rows: Sequence[Row], quotes: Quotes) -> Report:
    title = rows[-1]["company"]
    old = [n for n in dict.fromkeys(r["company"] for r in rows) if n != title]
    also = f" (also filed as {', '.join(old)})" if old else ""
    head = f"{title}{also} filed {plural(len(rows), 'layoff notice')} ({FORM}): "
    items = [
        f"{month_words(r['file_date'])}, {label_words(r['ai_reason'], r['ai_role'])}" for r in rows
    ]
    body = [f"# {title}", ""]
    if old:
        body += [f"Also filed as: {', '.join(old)}.", ""]
    body += filing_table(rows, with_company=False) + quote_blocks(rows, quotes)
    return Report(
        id=f"company:{cik}",
        kind="company",
        title=title,
        summary=fit(head, items),
        body_md="\n".join(body) + "\n",
        url=edgar_index_url(cik, rows[-1]["adsh"]),
        citations=citations(rows, quotes),
    )


def company_reports(filings: pl.DataFrame, sections: pl.DataFrame) -> list[Report]:
    quotes = quotes_by_adsh(sections)
    ordered = filings.sort("cik", "file_date", "adsh").iter_rows(named=True)
    return [
        company_report(cik, list(rows), quotes) for cik, rows in groupby(ordered, itemgetter("cik"))
    ]


# --- month reports -------------------------------------------------------------------
def warn_line(warn: Row | None) -> str:
    if warn is None:
        return "No state WARN data for this month."
    return (
        f"State WARN notices this month: {warn['notices']:,} WARN notices covering "
        f"{warn['workers']:,} workers (national series; context, not matched to these filings)."
    )


def month_report(
    start: date, rows: Sequence[Row], quotes: Quotes, warn: Row | None = None
) -> Report:
    title = month_words(start)
    cited = [r for r in rows if r["ai_reason"]]
    unresolved = [r for r in rows if r["ai_reason"] is None]
    others = [r for r in rows if r["ai_reason"] is False]
    head = f"{title}: {plural(len(rows), 'layoff filing')} ({FORM}), {len(cited)} citing AI"
    head += f", {len(unresolved)} with the AI label unresolved" if unresolved else ""
    names = (
        [f"{r['company']} (cited AI)" for r in cited]
        + [f"{r['company']} (AI label unresolved)" for r in unresolved]
        + [r["company"] for r in others]
    )
    summary = fit(head + ". Companies: ", names, sep=", ") if rows else head + "."
    method = (
        "Labeled by Jev alone. Unresolved filings make the AI count a low-to-high range, and "
        "this month can still rise as late filings arrive."
        if start >= METHOD_SWITCH
        else "Labels are the working paper's audited labels."
    )
    body = [f"# {title}", "", method, "", warn_line(warn), ""]
    body += filing_table(rows, with_company=True)
    return Report(
        id=f"month:{start:%Y-%m}",
        kind="month",
        title=title,
        summary=summary,
        body_md="\n".join(body + quote_blocks(rows, quotes)) + "\n",
        url=None,
        citations=citations(rows, quotes),
    )


def month_reports(
    filings: pl.DataFrame, sections: pl.DataFrame, latest: Mapping[str, Any]
) -> list[Report]:
    """One report per month in `latest['sec_monthly']`, counting original filings only, as
    `metrics.build_latest` does."""
    quotes = quotes_by_adsh(sections)
    warn = {w["month"]: w for w in latest["warn_monthly"]}
    orig = filings.filter(~pl.col("is_amendment")).sort("file_date", "adsh")
    out = []
    for m in latest["sec_monthly"]:
        start = parse_month(m["month"])
        rows = orig.filter(pl.col("file_date").is_between(start, month_end(start)))
        out.append(
            month_report(start, list(rows.iter_rows(named=True)), quotes, warn.get(m["month"]))
        )
    return out


# --- topic reports -------------------------------------------------------------------
def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def year_share(r: Row) -> str:
    share = pct(r["share_low"])
    if r["share_high"] != r["share_low"]:
        share = f"{pct(r['share_low'])}-{pct(r['share_high'])}"
    return share


def year_label(r: Row, years: Sequence[Row], switch: date) -> str:
    """'2025', or '2026 before October' / '2026 from October' in the switch year."""
    if sum(y["year"] == r["year"] for y in years) == 1:
        return str(r["year"])
    return f"{r['year']} {'from' if r['method'] == 'jev' else 'before'} {switch:%B}"


def topic(slug: str, title: str, rest: str, body: Sequence[str]) -> Report:
    return Report(
        id=f"topic:{slug}",
        kind="topic",
        title=title,
        summary=f"{title}: {rest}",
        body_md="\n".join([f"# {title}", "", *body]) + "\n",
        url=None,
        citations=(),
    )


def topic_reports(latest: Mapping[str, Any]) -> list[Report]:
    through = month_words(parse_month(latest["data_through"]))
    switch = parse_month(latest["method_switch"])
    years = latest["ai_yearly"]
    labels = [year_label(r, years, switch) for r in years]
    shares = [f"{lab} {year_share(r)}" for lab, r in zip(labels, years, strict=True)]
    warn = latest["warn_monthly"]
    last_year = max((int(w["month"][:4]) for w in warn if w["month"].endswith("-12")), default=0)
    yr = [w for w in warn if w["month"].startswith(f"{last_year}-")]
    yr_notices, yr_workers = sum(w["notices"] for w in yr), sum(w["workers"] for w in yr)
    states = len(latest["sources"].get("warn_states", []))
    roles = [f"- **{words}** (`{slug}`)" for slug, words in ROLE_WORDS.items()]
    return [
        topic(
            "about",
            "About this tracker",
            "it counts US public companies' layoff filings (SEC 8-K Item 2.05, exit or disposal "
            "costs) each month since January 2019, flags which filings give AI as a reason, and "
            "shows state WARN layoff notices for context. "
            f"Data through {through}, updated monthly.",
            [
                "Each month a pipeline finds new 8-K Item 2.05 filings on SEC EDGAR, labels "
                "whether each gives AI as a reason for the layoff, adds state WARN notices, and "
                f"publishes the counts. Data runs from January 2019 through {through}.",
            ],
        ),
        topic(
            "ai-roles",
            "How filings cite AI",
            "a filing cites AI when it gives AI as a reason for the layoff, in one of three "
            "ways: AI or automation will do the work; savings reinvested in AI; or AI-era "
            "strategy framing. A passing mention of AI does not count.",
            ["A filing that cites AI is tagged with one role:", "", *roles],
        ),
        topic(
            "ai-share-by-year",
            "AI share of layoff filings by year",
            "; ".join(shares) + ".",
            [
                "| Year | Method | Filings | Cited AI | Unresolved | Share |",
                "|---|---|---|---|---|---|",
                *(
                    f"| {lab} | {r['method']} | {r['total']} | {r['ai_true']} "
                    f"| {r['unresolved']} | {year_share(r)} |"
                    for lab, r in zip(labels, years, strict=True)
                ),
            ],
        ),
        topic(
            "method",
            "How filings are labeled",
            f"filings before {month_words(switch)} keep the working paper's audited labels (a "
            "language-model pass checked by a blind human audit). From "
            f"{month_words(switch)} the Jev model labels new filings alone, and unresolved "
            "filings make a low-to-high range. Recent months can still rise as late filings "
            "arrive.",
            [
                "Original filings count; amendments do not. A month's count can rise for a few "
                "months as late filings appear in EDGAR search.",
            ],
        ),
        topic(
            "warn",
            "WARN notices",
            "advance notices employers file with states before large layoffs, under the WARN "
            f"Act, from {states} states via Kadoa. In {last_year}, {yr_notices:,} notices "
            f"covered {yr_workers:,} workers. They give context and are not matched to SEC "
            "filings.",
            [
                "| Month | Notices | Workers |",
                "|---|---|---|",
                *(f"| {w['month']} | {w['notices']:,} | {w['workers']:,} |" for w in warn),
            ],
        ),
    ]


# --- library -------------------------------------------------------------------------
def build_reports(
    filings: pl.DataFrame, sections: pl.DataFrame, latest: Mapping[str, Any]
) -> list[Report]:
    reports = [
        *company_reports(filings, sections),
        *month_reports(filings, sections, latest),
        *topic_reports(latest),
    ]
    return sorted(reports, key=lambda r: r.id)


def write_reports(reports: Sequence[Report], path: Path) -> None:
    """One JSON object per line, keys sorted, so the same reports give the same bytes."""
    lines = (json.dumps(asdict(r), sort_keys=True, ensure_ascii=False) for r in reports)
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


def read_reports(path: Path) -> list[Report]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        out.append(Report(**{**d, "citations": tuple(Citation(**c) for c in d["citations"])}))
    return out


def build_library(
    filings: pl.DataFrame, sections: pl.DataFrame, latest: Mapping[str, Any], out_dir: Path
) -> int:
    """Write `reports.jsonl` into `out_dir`; return the report count."""
    reports = build_reports(filings, sections, latest)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_reports(reports, out_dir / LIBRARY_FILES[0])
    return len(reports)
