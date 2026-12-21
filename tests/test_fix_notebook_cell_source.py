import json
from pathlib import Path

import fix_notebook_cell_source
import pytest


def _notebook(tmp_path: Path, source: str | list[str]) -> Path:
    path = tmp_path / "notebook.ipynb"
    path.write_text(json.dumps({"cells": [{"source": source}]}))
    return path


def test_main_rewrites_single_string_source_as_lines(tmp_path: Path):
    path = _notebook(tmp_path, "a = 1\nb = 2")
    fix_notebook_cell_source.main([str(path)])
    assert json.loads(path.read_text())["cells"][0]["source"] == ["a = 1\n", "b = 2"]


@pytest.mark.parametrize(
    ("source", "expected"), [("a = 1\nb = 2", 1), (["a = 1\n", "b = 2"], 0)]
)
def test_main_fails_only_when_it_rewrites(
    tmp_path: Path, source: str | list[str], expected: int
):
    path = _notebook(tmp_path, source)
    assert fix_notebook_cell_source.main([str(path)]) == expected
