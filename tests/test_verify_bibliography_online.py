r"""What `--online` tells the user, with CrossRef's answers replaced by made-up ones."""

import io
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

import pytest
import verify_bibliography

DOI = "10.1000/made.up"
RECORD = {
    "title": ["Saving over the Life Cycle"],
    "author": [{"family": "Example"}],
    "issued": {"date-parts": [[2020, 3, 1]]},
}


class CrossRef:
    """Answers requests like CrossRef and remembers them."""

    def __init__(self, answer: Callable[[], bytes]):
        self.answer = answer
        self.requests: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request, timeout: float) -> io.BytesIO:
        del timeout
        self.requests.append(request)
        return io.BytesIO(self.answer())


def _raise(error: Exception) -> Callable[[], bytes]:
    def answer() -> bytes:
        raise error

    return answer


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://example.org", code, "made up", {}, None)


@pytest.fixture
def crossref(monkeypatch: pytest.MonkeyPatch) -> Callable[..., CrossRef]:
    """Put a CrossRef in place that returns `record`, or does what `answer` does."""

    def install(record: dict | None = None, answer=None) -> CrossRef:
        body = json.dumps({"message": RECORD | (record or {})}).encode()
        fake = CrossRef(answer or (lambda: body))
        monkeypatch.setattr(urllib.request, "urlopen", fake)
        return fake

    return install


def _entry(**changes: str) -> str:
    fields = {
        "author": "{Example, Eva}",
        "title": "{Saving over the Life Cycle}",
        "year": "{2020}",
        "journal": "{Journal of Examples}",
        "doi": f"{{{DOI}}}",
    } | changes
    lines = ",\n".join(f"  {name} = {value}" for name, value in fields.items())
    return f"@article{{example2020,\n{lines}\n}}\n"


def _check(tmp_path: Path, text: str, *options: str) -> int:
    path = tmp_path / "references.bib"
    path.write_text(text, encoding="utf-8")
    return verify_bibliography.main([str(path), "--online", "--delay=0", *options])


@pytest.mark.parametrize(
    ("changes", "record"),
    [
        pytest.param({}, {}, id="same work"),
        pytest.param(
            {"title": "{Saving over the Life Cycle: {E}vidence from {G}ermany}"},
            {},
            id="CrossRef has the title without the subtitle",
        ),
        pytest.param({"title": "{{Saving} over the {Life Cycle}}"}, {}, id="braces"),
        pytest.param({"year": "{2021}"}, {}, id="print year after online year"),
        pytest.param({"year": "2020"}, {}, id="year without braces"),
        pytest.param({"year": '"2020"'}, {}, id="year in quotes"),
        pytest.param({"doi": f"{{https://doi.org/{DOI}}}"}, {}, id="DOI as a link"),
        pytest.param({"author": "{Eva Example}"}, {}, id="first name first"),
        pytest.param(
            {"author": "{Example, Eva and Other, Otto}"}, {}, id="several authors"
        ),
        pytest.param(
            {"author": r"{M{\"u}ller, Eva}"},
            {"author": [{"family": "Müller"}]},
            id="LaTeX umlaut",
        ),
        pytest.param(
            {"author": r"{Du\v{s}ek, Eva}"},
            {"author": [{"family": "Dušek"}]},
            id="LaTeX caron",
        ),
        pytest.param(
            {"author": r"{S{\o}rensen, Eva}"},
            {"author": [{"family": "Sørensen"}]},
            id="LaTeX letter",
        ),
        pytest.param(
            {"author": r"{Stra{\ss}er, Eva}"},
            {"author": [{"family": "Straßer"}]},
            id="LaTeX sharp s",
        ),
        pytest.param(
            {"author": r"{{\AA}kesson, Eva}"},
            {"author": [{"family": "Åkesson"}]},
            id="LaTeX ring",
        ),
        pytest.param(
            {"author": "{Garcia, Eva}"},
            {"author": [{"family": "García"}]},
            id="accent left out",
        ),
        pytest.param(
            {"author": "{Eva von Example}"},
            {"author": [{"family": "von Example"}]},
            id="name with a particle",
        ),
        pytest.param({}, {"title": [], "author": []}, id="CrossRef lacks the fields"),
        pytest.param({}, {"issued": {"date-parts": [[None]]}}, id="no year known"),
        pytest.param({"title": r"{\&}"}, {}, id="title without a word to compare"),
    ],
)
def test_matching_entry_passes_without_a_warning(
    tmp_path: Path, crossref, changes: dict[str, str], record: dict
):
    crossref(record)
    assert _check(tmp_path, _entry(**changes), "--warnings-as-errors") == 0


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        pytest.param(
            {"title": "{Voting in Small Committees}"},
            "is a different work",
            id="DOI of another work",
        ),
        pytest.param(
            {"year": "{2015}"}, "year 2015 contradicts CrossRef's 2020", id="wrong year"
        ),
    ],
)
def test_contradicting_entry_fails_and_says_why(
    tmp_path: Path, crossref, capsys, changes: dict[str, str], message: str
):
    crossref()
    status = _check(tmp_path, _entry(**changes))
    assert (status, message in capsys.readouterr().out) == (1, True)


def test_print_year_counts_before_online_year(tmp_path: Path, crossref):
    crossref({"published-print": {"date-parts": [[2023]]}})
    assert _check(tmp_path, _entry(year="{2023}")) == 0


@pytest.mark.parametrize(("year", "expected"), [("{2024}", 0), ("{2016}", 1)])
def test_ssrn_preprint_may_cite_a_later_revision_only(
    tmp_path: Path, crossref, year: str, expected: int
):
    crossref()
    entry = _entry(doi="{10.2139/ssrn.0000000}", year=year)
    assert _check(tmp_path, entry) == expected


def test_wrong_first_author_is_a_warning(tmp_path: Path, crossref, capsys):
    crossref()
    status = _check(tmp_path, _entry(author="{Other, Otto}"))
    assert (status, "first author 'other'" in capsys.readouterr().out) == (0, True)


def test_unregistered_doi_fails(tmp_path: Path, crossref, capsys):
    crossref(answer=_raise(_http_error(404)))
    status = _check(tmp_path, _entry())
    assert (status, "is not registered" in capsys.readouterr().out) == (1, True)


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        pytest.param(
            _raise(urllib.error.URLError("no route")),
            "could not reach",
            id="no network",
        ),
        pytest.param(_raise(TimeoutError()), "could not reach", id="timeout"),
        pytest.param(_raise(_http_error(503)), "could not reach", id="server error"),
        pytest.param(lambda: b"<html>", "unreadable JSON", id="not JSON"),
    ],
)
def test_trouble_with_crossref_warns_but_does_not_fail(
    tmp_path: Path, crossref, capsys, answer, message: str
):
    crossref(answer=answer)
    status = _check(tmp_path, _entry())
    assert (status, message in capsys.readouterr().out) == (0, True)


def test_entry_without_doi_is_not_looked_up(tmp_path: Path, crossref):
    fake = crossref()
    _check(tmp_path, _entry(doi="{}"))
    assert fake.requests == []


def test_request_names_the_doi_and_the_contact_address(tmp_path: Path, crossref):
    fake = crossref()
    _check(tmp_path, _entry(), "--mailto=team@example.org")
    [request] = fake.requests
    assert (request.full_url, request.get_header("User-agent")) == (
        "https://api.crossref.org/works/10.1000%2Fmade.up",
        "verify_bibliography/1.0 (mailto:team@example.org)",
    )


def test_second_run_answers_from_the_cache(tmp_path: Path, crossref):
    fake = crossref()
    for _ in range(2):
        _check(tmp_path, _entry(), f"--cache={tmp_path / 'cache.json'}")
    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    "make_unusable",
    [
        pytest.param(lambda path: path.write_text("{broken"), id="broken file"),
        pytest.param(lambda path: path.mkdir(), id="cannot be written"),
    ],
)
def test_unusable_cache_does_not_fail_the_check(
    tmp_path: Path, crossref, make_unusable
):
    crossref()
    cache = tmp_path / "cache.json"
    make_unusable(cache)
    assert _check(tmp_path, _entry(), f"--cache={cache}") == 0
