"""Match questions to reports and score retrieval against the frozen pass bar (design §8).

The threshold is tuned on the dev half only; the test half is scored once per version.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from layoffs_tracker.library.embed import ALIASES_FILE, Vectors
from layoffs_tracker.library.exact import exact_match

QUESTIONS = Path("evals/retrieval_questions.jsonl")
# Fresh test split (spec §8): written after tuning continued past the first test score.
QUESTIONS_TEST2 = Path("evals/retrieval_questions_test2.jsonl")
PASS_BAR = Path("evals/pass_bar.json")
RESULTS_DIR = Path("evals/results")
THRESHOLD = 0.7343  # `eval-retrieval --split dev --tune` on 2026-12-02 (0.73425), 4 decimals
# Dev may use only this share of each hard bar, so the threshold is not tuned to the edge of a
# small dev split (23 out-of-scope questions) and then missed on test.
TUNE_MARGIN = 0.5
# An exact company-name hit counts only if the question is this close to that company's report,
# so "Can I view the data?" does not show View, Inc. Set on dev and the review's negatives.
CONFIRM_FLOOR = 0.5

Match = tuple[str, float]


@dataclass(frozen=True)
class Question:
    id: str
    question: str
    expected: tuple[str, ...]
    split: str
    author: str


@dataclass(frozen=True)
class Rates:
    wrong_report: float
    wrong_report_ci: tuple[float, float]
    n_shown: int
    in_scope_answer: float
    in_scope_answer_ci: tuple[float, float]
    n_in: int
    out_of_scope_shown: float
    out_of_scope_shown_ci: tuple[float, float]
    n_out: int


def load_questions(path: Path) -> list[Question]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        out.append(Question(d["id"], d["question"], tuple(d["expected"]), d["split"], d["author"]))
    return out


def top_match(ids: Sequence[str], vectors: Vectors, q: Vectors) -> Match:
    """The nearest report by dot product (rows are unit length)."""
    scores = vectors @ q
    i = int(np.argmax(scores))
    return ids[i], float(scores[i])


def read_aliases(library: Path) -> dict[str, str]:
    aliases: dict[str, str] = json.loads((library / ALIASES_FILE).read_text(encoding="utf-8"))
    return aliases


def match(
    question: str,
    q: Vectors,
    ids: Sequence[str],
    vectors: Vectors,
    aliases: Mapping[str, str],
) -> Match:
    """An exact month, or an exact company the embedding agrees with, scores 1.0; otherwise
    the nearest report."""
    pos = {rid: i for i, rid in enumerate(ids)}

    def agrees(rid: str) -> bool:
        return float(vectors[pos[rid]] @ q) >= CONFIRM_FLOOR

    exact = exact_match(question, aliases, pos.keys(), confirm=agrees)
    return (exact, 1.0) if exact else top_match(ids, vectors, q)


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for k successes in n; (0, 1) when n is 0."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def rate(k: int, n: int) -> float:
    return k / n if n else 0.0


def score(questions: Sequence[Question], matches: Mapping[str, Match], threshold: float) -> Rates:
    """A report is shown when its score is at least `threshold`."""
    in_scope = [q for q in questions if q.expected]
    out = [q for q in questions if not q.expected]
    shown = [q for q in in_scope if matches[q.id][1] >= threshold]
    wrong = sum(matches[q.id][0] not in q.expected for q in shown)
    shown_out = sum(matches[q.id][1] >= threshold for q in out)
    return Rates(
        wrong_report=rate(wrong, len(shown)),
        wrong_report_ci=wilson(wrong, len(shown)),
        n_shown=len(shown),
        in_scope_answer=rate(len(shown), len(in_scope)),
        in_scope_answer_ci=wilson(len(shown), len(in_scope)),
        n_in=len(in_scope),
        out_of_scope_shown=rate(shown_out, len(out)),
        out_of_scope_shown_ci=wilson(shown_out, len(out)),
        n_out=len(out),
    )


def tune_threshold(
    questions: Sequence[Question], matches: Mapping[str, Match], bar: Mapping[str, Any]
) -> float:
    """The lowest match score that, as the threshold, keeps both hard-bar rates within
    TUNE_MARGIN of their limits."""
    for t in sorted({matches[q.id][1] for q in questions}):
        r = score(questions, matches, t)
        if (
            r.wrong_report <= bar["wrong_report_max"] * TUNE_MARGIN
            and r.out_of_scope_shown <= bar["out_of_scope_shown_max"] * TUNE_MARGIN
        ):
            return t
    raise ValueError("no threshold meets the hard bars")
