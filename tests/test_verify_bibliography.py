from pathlib import Path

import pytest
import verify_bibliography

COMPLETE = """@book{first2020,
  author = {First, Ada},
  title = {A Title},
  year = {2020},
  publisher = {Press},
}
"""
UNCLOSED = """@book{broken2021,
  author = {Second, Bea},
  title = {Another Title},
  year = {2021},
"""


def _status(tmp_path: Path, text: str) -> int:
    path = tmp_path / "references.bib"
    path.write_text(text)
    return verify_bibliography.main([str(path)])


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(COMPLETE, id="complete entry"),
        pytest.param("", id="empty file"),
        pytest.param("@string{press = {A Press}}\n", id="strings only"),
    ],
)
def test_main_accepts_readable_file(tmp_path: Path, text: str):
    assert _status(tmp_path, text) == 0


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(UNCLOSED, id="only entry is unclosed"),
        pytest.param(COMPLETE + UNCLOSED, id="unclosed entry after a complete one"),
        pytest.param(UNCLOSED + COMPLETE, id="unclosed entry before a complete one"),
        pytest.param("no BibTeX here\n", id="content without entries"),
        pytest.param(COMPLETE + COMPLETE, id="duplicate key"),
    ],
)
def test_main_refuses_file_it_cannot_check_in_full(tmp_path: Path, text: str):
    assert _status(tmp_path, text) == 1


def test_main_names_the_line_of_an_unclosed_entry(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    _status(tmp_path, COMPLETE + UNCLOSED)
    assert "references.bib:7: [broken2021]" in capsys.readouterr().out
