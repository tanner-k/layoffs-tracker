"""Keep Airflow's config and database out of the developer's home during tests."""

from __future__ import annotations

import os
import tempfile
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from layoffs_tracker.library.embed import OnnxEmbedder

os.environ.setdefault("AIRFLOW_HOME", tempfile.mkdtemp(prefix="airflow-home-"))
os.environ.setdefault("AIRFLOW__CORE__LOAD_EXAMPLES", "False")


@pytest.fixture(scope="session")
def embedder() -> OnnxEmbedder:
    """The pinned ONNX model, downloaded once to the user cache (CI caches it)."""
    from layoffs_tracker.library.embed import OnnxEmbedder, fetch_model, model_dir

    return OnnxEmbedder(fetch_model(model_dir()))
