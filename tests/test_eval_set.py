"""The retrieval question set and its pass bar are frozen before any tuning (design §8)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import polars as pl

QUESTIONS = Path("evals/retrieval_questions.jsonl")
BAR = Path("evals/pass_bar.json")
TEST2 = Path("evals/retrieval_questions_test2.jsonl")
ID_RE = re.compile(
    r"^(company:\d{10}|month:\d{4}-\d{2}|topic:(about|ai-share-by-year|ai-roles|method|warn))$"
)


def test_question_set_shape() -> None:
    qs = [json.loads(line) for line in QUESTIONS.read_text().splitlines()]
    in_scope = [q for q in qs if q["expected"]]
    assert len(in_scope) >= 80 and len(qs) - len(in_scope) >= 40
    assert len({q["id"] for q in qs}) == len(qs)
    assert all(0 < len(q["question"]) <= 300 for q in qs)
    assert all(ID_RE.match(e) for q in qs for e in q["expected"])
    for group in (in_scope, [q for q in qs if not q["expected"]]):
        dev = sum(q["split"] == "dev" for q in group)
        assert abs(dev - len(group) / 2) <= 3


def test_every_audited_filing_has_a_question() -> None:
    seed = pl.read_parquet("data/seed/sec_8k_ai_reason_2019.parquet").filter(pl.col("audited"))
    ciks = pl.read_parquet("data/filings.parquet").join(seed.select("adsh"), on="adsh")["cik"]
    expected = {
        e for line in QUESTIONS.read_text().splitlines() for e in json.loads(line)["expected"]
    }
    assert {f"company:{c}" for c in ciks} <= expected


def test_pass_bar_is_approved_and_frozen() -> None:
    bar = json.loads(BAR.read_text())
    assert bar["approved_by"] == "Tanner" and bar["approved_on"]
    assert bar["questions_sha256"] == hashlib.sha256(QUESTIONS.read_bytes()).hexdigest()


def test_fresh_test_split_shape_and_freeze() -> None:
    qs = [json.loads(line) for line in TEST2.read_text().splitlines()]
    in_scope = [q for q in qs if q["expected"]]
    assert len(in_scope) >= 50 and len(qs) - len(in_scope) >= 25
    assert {q["split"] for q in qs} == {"test2"} and len({q["id"] for q in qs}) == len(qs)
    assert all(0 < len(q["question"]) <= 300 for q in qs)
    assert all(ID_RE.match(e) for q in qs for e in q["expected"])
    old = {json.loads(line)["question"] for line in QUESTIONS.read_text().splitlines()}
    assert not old & {q["question"] for q in qs}
    bar = json.loads(BAR.read_text())
    assert bar["test2_sha256"] == hashlib.sha256(TEST2.read_bytes()).hexdigest()
