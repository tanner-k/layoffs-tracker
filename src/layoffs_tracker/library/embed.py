"""Embed report summaries with a pinned ONNX model the browser also runs (design §2-3).

Python and transformers.js load the same file at the same revision, mean-pool over the
attention mask and L2-normalize, so a question embedded in the browser is comparable with the
stored report vectors. `tests/fixtures/embed_reference.json` checks that they agree.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt
import onnxruntime as ort  # type: ignore[import-untyped]
import polars as pl
from tokenizers import Tokenizer

from layoffs_tracker.library.exact import company_aliases
from layoffs_tracker.library.reports import build_reports, write_reports

MODEL_REPO = "Xenova/all-MiniLM-L6-v2"
MODEL_REVISION = "751bff37182d3f1213fa05d7196b954e230abad9"
MODEL_FILE = "onnx/model_quantized.onnx"  # what transformers.js loads with dtype "q8"
TOKENIZER_FILE = "tokenizer.json"
MODEL_FILES = {
    MODEL_FILE: "afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1",
    TOKENIZER_FILE: "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0",
}
JS_PACKAGE = "@huggingface/transformers@3.8.1"  # ships onnxruntime 1.21.0; pyproject pins the same
DIM = 384
# tokenizer.json truncates at 128; transformers.js truncates at the model's 512, so do the same
# here (a long month summary passes 128 tokens).
MAX_TOKENS = 512
VECTOR_DECIMALS = 4
CACHE_DIR = Path.home() / ".cache" / "layoffs-tracker" / "model"
LIBRARY_DIR = Path("data/library")
ALIASES_FILE = "aliases.json"

Vectors = npt.NDArray[np.float32]


def model_dir() -> Path:
    """`$LAYOFFS_MODEL_DIR` (the image bakes the model there), else the user cache."""
    env = os.environ.get("LAYOFFS_MODEL_DIR")
    return Path(env) if env else CACHE_DIR / MODEL_REVISION


def _download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as r:  # noqa: S310  # fixed https URL
        data: bytes = r.read()
    return data


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch_model(dest: Path) -> Path:
    """Download the pinned files into `dest`, checking each sha256; skip files already valid."""
    for name, digest in MODEL_FILES.items():
        path = dest / name
        if path.exists() and sha256(path.read_bytes()) == digest:
            continue
        data = _download(f"https://huggingface.co/{MODEL_REPO}/resolve/{MODEL_REVISION}/{name}")
        if sha256(data) != digest:
            raise ValueError(f"sha256 mismatch for {name}: got {sha256(data)}, want {digest}")
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_bytes(data)
        part.replace(path)
    return dest


class Embedder(Protocol):
    def embed(self, texts: Sequence[str]) -> Vectors:
        """Shape (n, DIM), float32, unit rows."""
        ...


class OnnxEmbedder:
    def __init__(self, model: Path) -> None:
        self.session = ort.InferenceSession(
            str(model / MODEL_FILE), providers=["CPUExecutionProvider"]
        )
        self.tokenizer = Tokenizer.from_file(str(model / TOKENIZER_FILE))
        self.tokenizer.no_padding()
        self.tokenizer.enable_truncation(MAX_TOKENS)

    def embed(self, texts: Sequence[str]) -> Vectors:
        # One text per run, never a padded batch: the q8 model quantizes activations per tensor,
        # so padding shifts a text's vector. The browser also embeds one question at a time.
        rows = [self._one(t) for t in texts]
        return np.stack(rows) if rows else np.zeros((0, DIM), np.float32)

    def _one(self, text: str) -> Vectors:
        ids = np.array([self.tokenizer.encode(text).ids], np.int64)
        feeds = {
            "input_ids": ids,
            "attention_mask": np.ones_like(ids),
            "token_type_ids": np.zeros_like(ids),
        }
        hidden: Vectors = np.asarray(self.session.run(["last_hidden_state"], feeds)[0], np.float32)
        pooled = hidden[0].mean(axis=0)
        unit: Vectors = (pooled / np.linalg.norm(pooled)).astype(np.float32)
        return unit


def write_index(ids: Sequence[str], vectors: Vectors, out_dir: Path, threshold: float) -> None:
    """`index.bin` (float32 little-endian, row-major, 4 decimals) and `index.json`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rounded = np.round(vectors.astype(np.float32), VECTOR_DECIMALS).astype("<f4")
    (out_dir / "index.bin").write_bytes(rounded.tobytes(order="C"))
    meta = {
        "model": MODEL_REPO,
        "revision": MODEL_REVISION,
        "file": MODEL_FILE,
        "dtype": "q8",
        "js_package": JS_PACKAGE,
        "dim": DIM,
        "count": len(ids),
        "ids": list(ids),
        "threshold": threshold,
    }
    text = json.dumps(meta, sort_keys=True, ensure_ascii=False)
    (out_dir / "index.json").write_text(text + "\n", encoding="utf-8")


def read_index(out_dir: Path) -> tuple[list[str], Vectors, float]:
    meta = json.loads((out_dir / "index.json").read_text(encoding="utf-8"))
    flat = np.frombuffer((out_dir / "index.bin").read_bytes(), dtype="<f4")
    vectors = flat.reshape(meta["count"], meta["dim"]).astype(np.float32)
    return list(meta["ids"]), vectors, float(meta["threshold"])


def build_library(
    filings: pl.DataFrame,
    sections: pl.DataFrame,
    latest: Mapping[str, Any],
    embedder: Embedder,
    out_dir: Path,
    threshold: float,
) -> int:
    """Write `reports.jsonl`, `index.bin`, `index.json` and `aliases.json`; return the count."""
    reports = build_reports(filings, sections, latest)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_reports(reports, out_dir / "reports.jsonl")
    aliases = json.dumps(company_aliases(filings), sort_keys=True, ensure_ascii=False)
    (out_dir / ALIASES_FILE).write_text(aliases + "\n", encoding="utf-8")
    vectors = embedder.embed([r.summary for r in reports])
    write_index([r.id for r in reports], vectors, out_dir, threshold)
    return len(reports)
