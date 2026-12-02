"""`layoffs-tracker <step> --work DIR`: one subcommand per Airflow task, in DAG order.

Each step reads the previous step's files from the work directory (the cluster's shared
volume) and writes its own, so any step can be retried alone.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import polars as pl

from layoffs_tracker.jev.api import MODEL, Transport, http_transport, load_api_key
from layoffs_tracker.jev.label import MAX_CALLS, CallCapExceeded, label_new
from layoffs_tracker.library.embed import (
    LIBRARY_DIR,
    MODEL_REVISION,
    Embedder,
    OnnxEmbedder,
    build_library,
    fetch_model,
    model_dir,
    read_index,
)
from layoffs_tracker.library.retrieve import (
    PASS_BAR,
    QUESTIONS,
    QUESTIONS_TEST2,
    RESULTS_DIR,
    THRESHOLD,
    load_questions,
    match,
    read_aliases,
    score,
    tune_threshold,
)
from layoffs_tracker.metrics import build_latest
from layoffs_tracker.months import METHOD_SWITCH, month_end, parse_month, rescan_window
from layoffs_tracker.publish import checkout, merge_filings, publish
from layoffs_tracker.schema import FILINGS_SCHEMA
from layoffs_tracker.sec import FILINGS_RAW_SCHEMA, Fetcher, fetch_month_filings, list_filings
from layoffs_tracker.sections import (
    SECTIONS_PATH,
    SECTIONS_SCHEMA,
    backfill_targets,
    build_sections,
    listings_from,
    merge_sections,
    write_sections,
)
from layoffs_tracker.seed import AI_REASON_SEED, FILINGS_PATH, write_seed
from layoffs_tracker.warn import FIRST_YEAR, balanced_states, download, latest_sha, load_notices
from layoffs_tracker.warn import national_month as warn_national_month

__all__ = ["CallCapExceeded", "main"]
LOG = logging.getLogger("layoffs_tracker")
UA_VAR = "SEC_USER_AGENT"


# Factories the tests replace; production reads the environment.
def make_fetcher(work: Path) -> Fetcher:
    return Fetcher(work / "sec_cache", os.environ.get(UA_VAR, ""))


def make_transport() -> Transport:
    return http_transport(load_api_key())


def make_embedder() -> Embedder:
    return OnnxEmbedder(fetch_model(model_dir()))


# --- paths in the work directory ---------------------------------------------------
def repo(work: Path) -> Path:
    return work / "repo"


def filings_file(work: Path) -> Path:
    return repo(work) / "data" / "filings.parquet"


def latest_file(work: Path) -> Path:
    return repo(work) / "data" / "latest.json"


NEW, LABELED = "new_filings.parquet", "labeled.parquet"
NOTICES, KADOA_SHA = "warn_notices.parquet", "kadoa_sha.txt"


# --- steps -------------------------------------------------------------------------
def cmd_checkout(a: argparse.Namespace) -> None:
    checkout(a.repo_url, repo(a.work))


def cmd_fetch_sec(a: argparse.Namespace) -> None:
    """Filings in the run month's rescan window whose accession number is not yet known."""
    months = rescan_window(a.run_month)
    found = (
        fetch_month_filings(make_fetcher(a.work), months)
        if months
        else pl.DataFrame(schema=FILINGS_RAW_SCHEMA)
    )
    known = pl.read_parquet(filings_file(a.work), columns=["adsh"])["adsh"]
    # EDGAR can return a filing dated before the window; paper months are never relabeled.
    new = found.filter(
        (pl.col("file_date") >= METHOD_SWITCH) & ~pl.col("adsh").is_in(known.implode())
    )
    new.write_parquet(a.work / NEW)
    LOG.info("%d filings in %d months, %d new", found.height, len(months), new.height)


def cmd_label(a: argparse.Namespace) -> None:
    new = pl.read_parquet(a.work / NEW)
    if new.height == 0:  # a quiet month needs neither Jev nor its key
        pl.DataFrame(schema=FILINGS_SCHEMA).write_parquet(a.work / LABELED)
        LOG.info("nothing new to label")
        return
    out = label_new(
        new,
        make_fetcher(a.work),
        make_transport(),
        a.work / "jev_cache",
        today=date.today(),
        max_calls=a.max_calls,
    )
    out.write_parquet(a.work / LABELED)
    LOG.info("labeled %d filings", out.height)


def cmd_fetch_warn(a: argparse.Namespace) -> None:
    sha = latest_sha()
    notices = load_notices(download(sha, a.work / "kadoa"))
    notices.write_parquet(a.work / NOTICES)
    (a.work / KADOA_SHA).write_text(sha + "\n")
    LOG.info("%d WARN notices at Kadoa %s", notices.height, sha[:7])


def keep_generated_at(new: dict[str, Any], path: Path) -> dict[str, Any]:
    """Reuse the old timestamp when nothing else changed, so a re-run publishes nothing."""
    if not path.exists():
        return new
    old = json.loads(path.read_text())
    same = {k: v for k, v in old.items() if k != "generated_at"} == {
        k: v for k, v in new.items() if k != "generated_at"
    }
    return {**new, "generated_at": old["generated_at"]} if same else new


def cmd_build_metrics(a: argparse.Namespace) -> None:
    old = pl.read_parquet(filings_file(a.work))
    merged = merge_filings(old, pl.read_parquet(a.work / LABELED))
    merged.write_parquet(filings_file(a.work))
    notices = pl.read_parquet(a.work / NOTICES)
    # Re-running an older month must not move the page backwards.
    through = a.run_month
    if latest_file(a.work).exists():
        prior = json.loads(latest_file(a.work).read_text())["data_through"]
        through = max(through, parse_month(prior))
    states = balanced_states(notices, FIRST_YEAR, through)
    sources = {
        "jev_model": MODEL,
        "kadoa_sha": (a.work / KADOA_SHA).read_text().strip(),
        "warn_states": states,
    }
    warn = warn_national_month(notices, states, through)
    latest = build_latest(merged, warn, sources, through, datetime.now(UTC))
    latest = keep_generated_at(json.loads(json.dumps(latest)), latest_file(a.work))
    latest_file(a.work).write_text(json.dumps(latest, indent=1) + "\n")
    LOG.info(
        "%d filings (%d added), %d WARN states",
        merged.height,
        merged.height - old.height,
        len(states),
    )


def cmd_publish(a: argparse.Namespace) -> None:
    through = json.loads(latest_file(a.work).read_text())["data_through"]
    pushed = publish(repo(a.work), f"data: refresh through {through}")
    LOG.info("pushed" if pushed else "no change; nothing pushed")


def cmd_seed(a: argparse.Namespace) -> None:
    df = write_seed(a.out)
    LOG.info("wrote %s (%d rows)", a.out, df.height)


def cmd_backfill_text(a: argparse.Namespace) -> None:
    """One-time: fetch filing text and quotes for the targets (ADR 0005). Never labels."""
    seed, filings = pl.read_parquet(a.seed), pl.read_parquet(a.filings)
    targets = backfill_targets(seed, filings)
    firsts = sorted(
        {d.replace(day=1) for d in filings.filter(pl.col("adsh").is_in(list(targets)))["file_date"]}
    )
    fetch = make_fetcher(a.work)
    found = list_filings(fetch, [(m, month_end(m)) for m in firsts])
    listings = [f for f in found if f.adsh in targets]
    evidence = dict(
        seed.filter(pl.col("evidence_quote").is_not_null())
        .select("adsh", "evidence_quote")
        .iter_rows()
    )
    new = build_sections(listings, fetch, evidence)
    old = pl.read_parquet(a.out) if a.out.exists() else pl.DataFrame(schema=SECTIONS_SCHEMA)
    write_sections(merge_sections(old, new), a.out)
    missing = sorted(targets - {f.adsh for f in listings})
    LOG.info("%d targets, %d rows written to %s", len(targets), new.height, a.out)
    LOG.info("%d targets not found: %s", len(missing), ", ".join(missing))


def cmd_fetch_model(a: argparse.Namespace) -> None:
    LOG.info("model files ready in %s", fetch_model(a.dest or model_dir()))


def cmd_build_library(a: argparse.Namespace) -> None:
    """Add new filings' text to sections.parquet, then rebuild the report library.

    --work: the pipeline's checkout; new filings come from the fetch-sec step, and their
    text from the SEC cache (SEC_USER_AGENT covers cache misses). --local: ./data as is.
    """
    data = FILINGS_PATH.parent if a.local else repo(a.work) / "data"
    sections_path = data / SECTIONS_PATH.name
    sections = (
        pl.read_parquet(sections_path)
        if sections_path.exists()
        else pl.DataFrame(schema=SECTIONS_SCHEMA)
    )
    if not a.local and (a.work / NEW).exists():
        listings = listings_from(pl.read_parquet(a.work / NEW))
        new = build_sections(listings, make_fetcher(a.work), {})
        sections = merge_sections(sections, new)
        write_sections(sections, sections_path)
    out = a.out or data / LIBRARY_DIR.name
    n = build_library(
        pl.read_parquet(data / FILINGS_PATH.name),
        sections,
        json.loads((data / "latest.json").read_text()),
        make_embedder(),
        out,
        THRESHOLD,
    )
    LOG.info("wrote %d reports to %s", n, out)


def cmd_eval_retrieval(a: argparse.Namespace) -> None:
    """Score one split; --tune picks the threshold (dev only) and writes nothing."""
    bar = json.loads(PASS_BAR.read_text())
    if a.tune and a.split != "dev":
        raise SystemExit(f"{a.split}: tune on dev only; test splits are scored once")
    if a.split == "test2" and not bar.get("test2_approved_by"):
        raise SystemExit("test2: the fresh test split is not approved yet (evals/pass_bar.json)")
    ids, vectors, threshold = read_index(a.library)
    source = QUESTIONS_TEST2 if a.split == "test2" else QUESTIONS
    qs = [q for q in load_questions(source) if q.split == a.split]
    qv = make_embedder().embed([q.question for q in qs])
    aliases = read_aliases(a.library)
    pairs = zip(qs, qv, strict=True)
    matches = {q.id: match(q.question, v, ids, vectors, aliases) for q, v in pairs}
    if a.tune:
        try:
            threshold = tune_threshold(qs, matches, bar)
        except ValueError as e:
            raise SystemExit(f"{a.split}: {e}") from None
    rates = score(qs, matches, threshold)
    passes = (
        rates.wrong_report <= bar["wrong_report_max"]
        and rates.out_of_scope_shown <= bar["out_of_scope_shown_max"]
    )
    result = {
        "split": a.split,
        "threshold": threshold,
        "passes_hard_bars": passes,
        "rates": asdict(rates),
        "bar": {
            k: bar[k] for k in ("wrong_report_max", "in_scope_answer_min", "out_of_scope_shown_max")
        },
        "questions_sha256": bar["questions_sha256"],
        "model_revision": MODEL_REVISION,
    }
    print(json.dumps(result, indent=2))
    if a.tune:
        return
    rows = [
        {
            "id": q.id,
            "question": q.question,
            "expected": list(q.expected),
            "top_report": matches[q.id][0],
            "score": round(matches[q.id][1], 4),
            "shown": matches[q.id][1] >= threshold,
        }
        for q in qs
    ]
    a.results.mkdir(parents=True, exist_ok=True)
    out = a.results / f"retrieval-{a.split}-{date.today():%Y-%m-%d}.json"
    out.write_text(json.dumps({**result, "questions": rows}, indent=2, ensure_ascii=False) + "\n")
    LOG.info("wrote %s", out)


def month_arg(s: str) -> date:
    try:
        return parse_month(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM, got {s!r}") from None


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="layoffs-tracker", description=(__doc__ or "").split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    work = argparse.ArgumentParser(add_help=False)
    work.add_argument("--work", type=Path, required=True, help="shared work directory")
    month = argparse.ArgumentParser(add_help=False)
    month.add_argument("--run-month", type=month_arg, required=True, help="data month, YYYY-MM")

    def add(name: str, fn: Callable[[argparse.Namespace], None], help_: str, *parents: Any) -> Any:
        p = sub.add_parser(name, help=help_, parents=list(parents))
        p.set_defaults(fn=fn)
        return p

    add("checkout", cmd_checkout, "clone or reset the data repo", work).add_argument(
        "--repo-url", required=True
    )
    add("fetch-sec", cmd_fetch_sec, "find new 8-K Item 2.05 filings", work, month)
    add("label", cmd_label, "label new filings with Jev", work).add_argument(
        "--max-calls", type=int, default=MAX_CALLS
    )
    add("fetch-warn", cmd_fetch_warn, "download Kadoa's WARN notices", work)
    add("build-metrics", cmd_build_metrics, "merge filings, write latest.json", work, month)
    add("publish", cmd_publish, "commit and push data/", work)
    add("seed", cmd_seed, "build data/filings.parquet from the paper").add_argument(
        "--out", type=Path, default=FILINGS_PATH
    )
    p = add("backfill-text", cmd_backfill_text, "one-time: store filing text and quotes", work)
    p.add_argument("--out", type=Path, default=SECTIONS_PATH)
    p.add_argument("--seed", type=Path, default=AI_REASON_SEED)
    p.add_argument("--filings", type=Path, default=FILINGS_PATH)
    add("fetch-model", cmd_fetch_model, "download the pinned embedding model").add_argument(
        "--dest", type=Path, default=None
    )
    p = add("build-library", cmd_build_library, "add filing text; rebuild the report library")
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--work", type=Path, help="shared work directory (the DAG step)")
    where.add_argument("--local", action="store_true", help="build from ./data")
    p.add_argument("--out", type=Path, default=None, help="default: data/library")
    p = add("eval-retrieval", cmd_eval_retrieval, "score retrieval on one question split")
    p.add_argument("--split", choices=("dev", "test", "test2"), required=True)
    p.add_argument("--tune", action="store_true", help="pick the threshold; write nothing")
    p.add_argument("--library", type=Path, default=LIBRARY_DIR)
    p.add_argument("--results", type=Path, default=RESULTS_DIR)
    return ap


def main(argv: Sequence[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = parser().parse_args(argv)
    args.fn(args)
