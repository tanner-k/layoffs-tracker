"""Ask Jev which sentence ties AI to the layoff; that sentence is the report's quote (ADR 0006).

Asked only for filings whose reports show quotes (cited or unresolved) and that lack the paper's
checked quote. Jev picks from the sentences it read to label the filing. It never changes a label.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import polars as pl

from layoffs_tracker.jev.api import Transport
from layoffs_tracker.jev.label import Unit, ai_view, pack, run_batches, split_sentences
from layoffs_tracker.sections import JEV_NONE, JEV_PICK, KEYWORD, SECTIONS_SCHEMA

LOG = logging.getLogger(__name__)
NONE = "none"
CRITERION_CHARS = 90  # enough of each sentence to tell the options apart
# Jev's pick is shown only when it puts less than this on none. Picks at or above it changed
# between two runs of the same filings on 2026-12-04; picks below it did not.
MAX_NONE = 0.2
INSTRUCTIONS = (
    "Which one sentence in state.items[{adsh}].ai_sentences most directly ties AI or automation "
    "to this layoff or restructuring (for example: AI will do the work, savings are moved into "
    "AI, or the cuts are made to become an AI-first company)? Product descriptions, customer "
    "stories, risk factors and forward-looking boilerplate do not count. Choose none if no "
    "sentence ties AI to the layoff."
)


def question(adsh: str, view: Sequence[Mapping[str, str]]) -> dict[str, Any]:
    """One choice per sentence Jev read, plus none (worded as in the 2026-12-04 trial)."""
    criteria = {v["id"]: f"Sentence {v['id']}: {v['text'][:CRITERION_CHARS]}" for v in view}
    return {
        "type": "choice",
        "instructions": f"For state.items[{adsh}]: {INSTRUCTIONS.format(adsh=adsh)}",
        "criteria": {**criteria, NONE: "No sentence ties AI to this layoff."},
    }


def evidence_question(unit: Unit) -> tuple[str, dict[str, Any]]:
    return f"{unit.adsh}_evidence", question(unit.adsh, unit.ai_sentences)


def units(sections: pl.DataFrame, filings: pl.DataFrame) -> list[Unit]:
    """Filings to ask about: quotes shown (cited or unresolved) but only keyword quotes stored."""
    shown = filings.filter(pl.col("ai_reason").is_null() | pl.col("ai_reason"))
    todo = sections.filter(pl.col("quote_source") == KEYWORD).join(
        shown.select("adsh", "company", "file_date"), on="adsh"
    )
    out = []
    for r in todo.sort("adsh").iter_rows(named=True):
        view = ai_view(split_sentences(r["item_205_text"]), split_sentences(r["ex99_text"]))
        out.append(Unit(r["adsh"], r["company"], r["file_date"].isoformat(), view))
    return out


def picked(unit: Unit, answer: Mapping[str, Any]) -> tuple[list[str], str]:
    """(quotes, source): Jev's sentence, or none when Jev is not sure that any sentence fits."""
    sure = answer["probabilities"].get(NONE, 0.0) < MAX_NONE
    if answer["choice"] == NONE or not sure:
        return [], JEV_NONE
    text = {v["id"]: v["text"] for v in unit.ai_sentences}
    return [text[answer["choice"]]], JEV_PICK


def pick_quotes(
    sections: pl.DataFrame,
    filings: pl.DataFrame,
    transport: Callable[[], Transport],
    cache_dir: Path,
    max_calls: int,
) -> pl.DataFrame:
    """A copy of `sections` with Jev's pick in place of keyword quotes. Rows beyond the call cap
    keep their keyword quotes, which reports never show, and are asked again next run."""
    todo = units(sections, filings)
    if not todo:  # a quiet month needs neither Jev nor its key
        return sections
    results = run_batches(pack(todo, evidence_question), transport(), cache_dir, max_calls)
    answers = {k: v for r in results if r for k, v in r.answers.items()}
    picks = {u.adsh: picked(u, answers[k]) for u in todo if (k := f"{u.adsh}_evidence") in answers}
    if len(picks) < len(todo):
        LOG.warning(
            "Jev call cap reached: %d filings wait for the next run", len(todo) - len(picks)
        )
    rows = [
        {**r, "quotes": picks[r["adsh"]][0], "quote_source": picks[r["adsh"]][1]}
        if r["adsh"] in picks
        else r
        for r in sections.iter_rows(named=True)
    ]
    return pl.DataFrame(rows, schema=SECTIONS_SCHEMA)
