from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_builder():
    path = ROOT / "packaging" / "build_engine_pack.py"
    spec = importlib.util.spec_from_file_location("build_engine_pack", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_engine_pack_keeps_runtime_dependencies():
    builder = _load_builder()
    # pluggy is used by docling's plugin system; do not treat it as a dev-only package.
    assert builder._skip_top("pluggy") is False
    assert builder._skip_top("pluggy-1.7.0.dist-info") is False
    assert builder._skip_top("docling") is False
    assert builder._skip_top("torch") is False
    assert builder._skip_top("pytest") is True
    assert builder._skip_top("__editable__.pdftoall-0.1.19.pth") is True
    assert len(builder.PYTHON_EMBED_SHA256) == 64
    assert builder.PYTHON_EMBED_URL.endswith("python-3.12.10-embed-amd64.zip")


def test_engine_pack_ignores_python_caches():
    builder = _load_builder()
    ignored = builder._ignore_cache("site-packages", ["__pycache__", "a.pyc", "a.py", "a.pyo"])
    assert ignored == {"__pycache__", "a.pyc", "a.pyo"}
