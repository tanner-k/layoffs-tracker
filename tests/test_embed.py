from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from layoffs_tracker.library import embed
from layoffs_tracker.library.embed import (
    DIM,
    MODEL_REPO,
    MODEL_REVISION,
    OnnxEmbedder,
    build_library,
    fetch_model,
    read_index,
    write_index,
)
from tests.fakes import FakeEmbedder
from tests.test_reports import real_data


def test_fetch_model_rejects_a_bad_checksum(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(embed, "_download", lambda url: b"not the model")
    with pytest.raises(ValueError, match="sha256"):
        fetch_model(tmp_path)
    assert not list(tmp_path.rglob("*.onnx"))


def test_fetch_model_skips_files_already_valid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetch_model(tmp_path)
    monkeypatch.setattr(embed, "_download", lambda url: pytest.fail(f"downloaded {url}"))
    assert fetch_model(tmp_path) == tmp_path


def test_model_dir_honors_the_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAYOFFS_MODEL_DIR", str(tmp_path))
    assert embed.model_dir() == tmp_path


def test_vectors_are_unit_rows(embedder: OnnxEmbedder) -> None:
    v = embedder.embed(["Acme cut 300 jobs.", "Did Acme cite AI?"])
    assert v.shape == (2, DIM) and v.dtype == np.float32
    assert np.allclose(np.linalg.norm(v, axis=1), 1, atol=1e-5)


def test_a_text_embeds_the_same_alone_or_with_others(embedder: OnnxEmbedder) -> None:
    short, long = "Acme", "Acme cut 300 jobs as AI tools take over the call center."
    assert np.array_equal(embedder.embed([short])[0], embedder.embed([short, long])[0])


def test_matches_transformers_js_reference(embedder: OnnxEmbedder) -> None:
    ref = json.loads(Path("tests/fixtures/embed_reference.json").read_text())
    assert (ref["model"], ref["revision"], ref["dtype"]) == (MODEL_REPO, MODEL_REVISION, "q8")
    v = embedder.embed(ref["texts"])
    sims = [float(a @ np.array(b)) for a, b in zip(v, ref["vectors"], strict=True)]
    assert min(sims) >= 0.999, sims


def test_index_round_trips(tmp_path: Path) -> None:
    vecs = np.eye(3, DIM, dtype=np.float32)
    write_index(["a", "b", "c"], vecs, tmp_path, 0.5)
    ids, back, t = read_index(tmp_path)
    assert ids == ["a", "b", "c"] and np.array_equal(back, vecs) and t == 0.5
    meta = json.loads((tmp_path / "index.json").read_text())
    assert (meta["dim"], meta["count"], meta["dtype"]) == (DIM, 3, "q8")


def test_build_twice_is_byte_identical(tmp_path: Path, embedder: OnnxEmbedder) -> None:
    for out in ("a", "b"):
        n = build_library(*real_data(), embedder, tmp_path / out, 0.5)
    assert n == len((tmp_path / "a" / "reports.jsonl").read_text().splitlines())
    for f in ("reports.jsonl", "index.bin", "index.json", "aliases.json"):
        assert (tmp_path / "a" / f).read_bytes() == (tmp_path / "b" / f).read_bytes()


def test_fake_embedder_gives_unit_rows() -> None:
    v = FakeEmbedder().embed(["a", "b", "a"])
    assert v.shape == (3, DIM) and np.allclose(np.linalg.norm(v, axis=1), 1)
    assert np.array_equal(v[0], v[2])


def test_fetch_model_cli_uses_the_default_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from layoffs_tracker import cli

    got: list[Path] = []

    def fake_fetch(dest: Path) -> Path:
        got.append(dest)
        return dest

    monkeypatch.setenv("LAYOFFS_MODEL_DIR", str(tmp_path))
    monkeypatch.setattr(cli, "fetch_model", fake_fetch)
    cli.main(["fetch-model"])
    assert got == [tmp_path]
