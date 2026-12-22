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


def _status(tmp_path: Path, text: str, *options: str) -> int:
    path = tmp_path / "references.bib"
    path.write_text(text)
    return verify_bibliography.main((str(path), *options))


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


@pytest.mark.parametrize(
    ("text", "message"),
    [
        pytest.param(
            "@book{b, author = {A, B}, year = 2020}",
            "missing required field `title`",
            id="no title",
        ),
        pytest.param(
            "@book{b, author = {A, B}, title = {T}}",
            "missing required field `year`",
            id="no year",
        ),
        pytest.param(
            "@book{b, title = {T}, year = 2020}",
            "missing both `author` and `editor`",
            id="nobody named",
        ),
        pytest.param(COMPLETE + COMPLETE, "duplicate citation key", id="duplicate key"),
    ],
)
def test_main_says_what_makes_an_entry_unusable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str, message: str
):
    status = _status(tmp_path, text)
    assert (status, message in capsys.readouterr().out) == (1, True)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(
            "@book{b, editor = {A, B}, title = {T}, date = {2020-05}}", id="biblatex"
        ),
        pytest.param(
            '@book{b, author = "A, B", title = "T", year = 2020}', id="quotes"
        ),
        pytest.param(
            "@comment{ignored}\n@book{b, author = {A, B}, title = {T}, year = {2020},}",
            id="comment and trailing comma",
        ),
        pytest.param(
            "@book{b, title = {T}, title = {}, author = {A, B}, year = 2020}",
            id="first of two equal fields counts",
        ),
    ],
)
def test_main_reads_the_usual_spellings(tmp_path: Path, text: str):
    assert _status(tmp_path, text) == 0


@pytest.mark.parametrize(
    ("title", "expected"),
    [pytest.param('"T', 0, id="quote not closed"), pytest.param("", 1, id="no value")],
)
def test_main_reads_a_broken_last_field(tmp_path: Path, title: str, expected: int):
    text = f"@book{{b, author = {{A, B}}, year = 2020, title = {title}}}"
    assert _status(tmp_path, text) == expected


def test_article_without_journal_is_a_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    status = _status(tmp_path, COMPLETE.replace("@book", "@article"))
    output = capsys.readouterr().out
    assert (status, "`@article` without `journal`" in output) == (0, True)


@pytest.mark.parametrize(
    ("extra", "expected"),
    [("", 1), ("  url = {https://example.org},\n", 0), ("  doi = {10.1000/1},\n", 0)],
    ids=["neither", "link", "DOI"],
)
def test_require_doi_accepts_a_doi_or_a_link(tmp_path: Path, extra: str, expected: int):
    text = COMPLETE.replace("  year", f"{extra}  year")
    assert _status(tmp_path, text, "--require-doi") == expected


def test_warnings_as_errors_fails_on_a_warning(tmp_path: Path):
    assert _status(tmp_path, COMPLETE, "--warnings-as-errors") == 1


def test_main_refuses_a_file_that_does_not_exist(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    status = verify_bibliography.main((str(tmp_path / "missing.bib"),))
    assert (status, "could not read" in capsys.readouterr().out) == (1, True)
