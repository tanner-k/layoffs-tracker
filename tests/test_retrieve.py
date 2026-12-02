from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from layoffs_tracker import cli
from layoffs_tracker.library.embed import LIBRARY_DIR, OnnxEmbedder, read_index
from layoffs_tracker.library.retrieve import (
    QUESTIONS,
    Question,
    load_questions,
    match,
    read_aliases,
    score,
    top_match,
    tune_threshold,
    wilson,
)
from tests.fakes import FakeEmbedder


def q(id_: str, *expected: str) -> Question:
    return Question(id_, "?", tuple(expected), "dev", "claude")


def test_wilson_known_values() -> None:
    assert wilson(0, 40) == pytest.approx((0.0, 0.0876), abs=1e-4)
    assert wilson(5, 100) == pytest.approx((0.0215, 0.1118), abs=1e-4)
    assert wilson(0, 0) == (0.0, 1.0)


def test_top_match_takes_the_highest_dot_product() -> None:
    vecs = np.eye(3, 4, dtype=np.float32)
    best, sim = top_match(["a", "b", "c"], vecs, np.array([0, 0.6, 0.8, 0], np.float32))
    assert best == "c" and sim == pytest.approx(0.8)


def test_an_exact_name_beats_the_embedding() -> None:
    ids = ["company:0000000001", "month:2026-03"]
    vecs = np.eye(2, 4, dtype=np.float32)
    q_vec = np.array([0.6, 0.8, 0, 0], np.float32)  # nearest is the month; agrees with Acme
    aliases = {"acme widgets": "company:0000000001"}
    assert match("Did Acme Widgets cite AI?", q_vec, ids, vecs, aliases) == (ids[0], 1.0)
    best, sim = match("anything else", q_vec, ids, vecs, aliases)
    assert best == "month:2026-03" and sim == pytest.approx(0.8)


def test_an_exact_company_needs_the_embedding_to_agree() -> None:
    ids = ["company:0000000001", "month:2026-03", "topic:about"]
    vecs = np.eye(3, 4, dtype=np.float32)
    aliases = {"view": "company:0000000001"}
    far = np.array([0, 0, 1, 0], np.float32)  # similarity 0 to the company report
    assert match("Can I view the data?", far, ids, vecs, aliases) == ("topic:about", 1.0)
    assert match("Can I view March 2026?", far, ids, vecs, aliases) == ("month:2026-03", 1.0)
    near = np.array([1, 0, 0, 0], np.float32)
    assert match("Can I view the data?", near, ids, vecs, aliases) == ("company:0000000001", 1.0)


def test_score_counts_wrong_shows_and_abstentions() -> None:
    qs = [q("a", "x"), q("b", "y"), q("c")]
    r = score(qs, {"a": ("x", 0.9), "b": ("z", 0.8), "c": ("x", 0.2)}, threshold=0.5)
    assert (r.wrong_report, r.in_scope_answer, r.out_of_scope_shown) == (0.5, 1.0, 0.0)
    assert (r.n_shown, r.n_in, r.n_out) == (2, 2, 1)


def test_score_with_nothing_shown_is_zero_not_an_error() -> None:
    r = score([q("a", "x"), q("c")], {"a": ("x", 0.1), "c": ("x", 0.1)}, threshold=0.5)
    assert (r.wrong_report, r.wrong_report_ci) == (0.0, (0.0, 1.0))
    assert r.in_scope_answer == 0.0


def test_tune_picks_the_lowest_threshold_meeting_the_bar() -> None:
    bar = {"wrong_report_max": 0.0, "out_of_scope_shown_max": 0.0}
    assert (
        tune_threshold([q("a", "x"), q("b", "y")], {"a": ("x", 0.9), "b": ("z", 0.6)}, bar) == 0.9
    )


def test_tune_leaves_half_of_each_bar_as_margin() -> None:
    qs = [q(f"i{n}", "x") for n in range(10)] + [q(f"o{n}") for n in range(10)]
    matches = {f"i{n}": ("x", 0.9) for n in range(10)} | {f"o{n}": ("x", 0.1) for n in range(10)}
    matches["o0"] = ("x", 0.7)  # one out-of-scope question in ten shows a report: 10%
    bar = {"wrong_report_max": 0.05, "out_of_scope_shown_max": 0.2}
    assert tune_threshold(qs, matches, bar) == 0.7  # 10% <= half of 20%
    assert tune_threshold(qs, matches, {**bar, "out_of_scope_shown_max": 0.15}) == 0.9


def test_tune_raises_when_no_threshold_meets_the_bar() -> None:
    bar = {"wrong_report_max": 0.0, "out_of_scope_shown_max": 0.0}
    with pytest.raises(ValueError, match="no threshold"):
        tune_threshold([q("a", "x")], {"a": ("z", 0.9)}, bar)


def test_load_questions_reads_the_frozen_set() -> None:
    qs = load_questions(QUESTIONS)
    assert len(qs) == 147 and {x.split for x in qs} == {"dev", "test"}


def test_every_expected_id_exists_in_the_library() -> None:
    ids, _, _ = read_index(LIBRARY_DIR)
    assert {e for x in load_questions(QUESTIONS) for e in x.expected} <= set(ids)


def test_retrieval_meets_hard_bars(embedder: OnnxEmbedder) -> None:
    ids, vecs, threshold = read_index(LIBRARY_DIR)
    bar = json.loads(Path("evals/pass_bar.json").read_text())
    qs = load_questions(QUESTIONS)
    qv = embedder.embed([x.question for x in qs])
    aliases = read_aliases(LIBRARY_DIR)
    pairs = zip(qs, qv, strict=True)
    matches = {x.id: match(x.question, v, ids, vecs, aliases) for x, v in pairs}
    r = score(qs, matches, threshold)
    assert r.wrong_report <= bar["wrong_report_max"]
    assert r.out_of_scope_shown <= bar["out_of_scope_shown_max"]


def test_build_and_eval_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "make_embedder", FakeEmbedder)
    lib, results = tmp_path / "library", tmp_path / "results"
    cli.main(["build-library", "--local", "--out", str(lib)])
    assert {f.name for f in lib.iterdir()} == {
        "aliases.json",
        "index.bin",
        "index.json",
        "reports.jsonl",
    }
    args = ["--library", str(lib), "--results", str(results)]
    cli.main(["eval-retrieval", "--split", "test", *args])
    (out,) = results.glob("retrieval-test-*.json")
    result = json.loads(out.read_text())
    assert result["split"] == "test" and len(result["questions"]) == 75
    assert set(result["rates"]) >= {"wrong_report", "in_scope_answer", "out_of_scope_shown"}


def test_eval_refuses_unapproved_or_tuned_fresh_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "make_embedder", FakeEmbedder)
    lib = tmp_path / "library"
    cli.main(["build-library", "--local", "--out", str(lib)])
    args = ["--library", str(lib), "--results", str(tmp_path)]
    with pytest.raises(SystemExit, match="tune on dev only"):
        cli.main(["eval-retrieval", "--split", "test2", "--tune", *args])
    bar = json.loads(Path("evals/pass_bar.json").read_text())
    if bar["test2_approved_by"] is None:
        with pytest.raises(SystemExit, match="not approved"):
            cli.main(["eval-retrieval", "--split", "test2", *args])
