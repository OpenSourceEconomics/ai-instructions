import json
from pathlib import Path

import fix_notebook_cell_source
import pytest

LINES = ["a = 1\n", "b = 2"]
TEXT = "a = 1\nb = 2"


def _notebook(tmp_path: Path, *cells: dict) -> Path:
    path = tmp_path / "notebook.ipynb"
    path.write_text(json.dumps({"cells": cells}))
    return path


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        pytest.param({"source": TEXT}, {"source": LINES}, id="source"),
        pytest.param(
            {"source": LINES, "outputs": [{"text": TEXT}]},
            {"source": LINES, "outputs": [{"text": LINES}]},
            id="printed output",
        ),
    ],
)
def test_main_rewrites_single_string_as_lines(
    tmp_path: Path, cell: dict, expected: dict
):
    path = _notebook(tmp_path, cell)
    status = fix_notebook_cell_source.main((str(path),))
    assert (status, json.loads(path.read_text())["cells"]) == (1, [expected])


def test_main_leaves_notebook_with_lines_untouched(tmp_path: Path):
    outputs = [{"text": LINES}, {"data": {"image/png": "abc"}}]
    path = _notebook(tmp_path, {"source": LINES, "outputs": outputs})
    before = path.read_text()
    status = fix_notebook_cell_source.main((str(path),))
    assert (status, path.read_text()) == (0, before)


def test_main_keeps_special_characters_readable(tmp_path: Path):
    path = _notebook(tmp_path, {"source": "μ = 1"})
    fix_notebook_cell_source.main((str(path),))
    assert "μ" in path.read_text(encoding="utf-8")


def test_main_reports_a_broken_file_and_still_fixes_the_next(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    broken = tmp_path / "broken.ipynb"
    broken.write_text("{")
    path = _notebook(tmp_path, {"source": TEXT})
    status = fix_notebook_cell_source.main((str(broken), str(path)))
    assert (
        status,
        "broken.ipynb: could not parse" in capsys.readouterr().out,
        json.loads(path.read_text())["cells"][0]["source"],
    ) == (1, True, LINES)
