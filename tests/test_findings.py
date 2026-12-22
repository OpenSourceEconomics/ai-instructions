"""What the hooks on Python code share: exemptions, settings and output."""

import tomllib
from pathlib import Path

import immutability
import precise_annotations
import pytest
from conftest import Report

HOOKS = pytest.mark.parametrize("hook", [immutability, precise_annotations])
OBJECT = "def f(a: object): ..."
TABLE = "[tool.precise-annotations]\n"


@pytest.fixture(autouse=True)
def _in_a_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.15"\n')
    monkeypatch.chdir(tmp_path)


@HOOKS
def test_main_fails_on_a_file_it_cannot_parse(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], hook
):
    (tmp_path / "module.py").write_text("def f(:\n")
    status = hook.main(("module.py",))
    assert (status, "could not parse" in capsys.readouterr().out) == (1, True)


@HOOKS
def test_main_is_silent_without_findings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], hook
):
    (tmp_path / "module.py").write_text("def f(a: int) -> int: ...\n")
    assert (hook.main(("module.py",)), capsys.readouterr().out) == (0, "")


def test_main_says_where_and_what_and_how_many(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    (tmp_path / "module.py").write_text(f"a = 1\n{OBJECT}\n")
    precise_annotations.main(("module.py",))
    output = capsys.readouterr().out
    assert output.startswith(
        "module.py:2: PAN001 parameter names `object`\n\n1 finding(s). "
    )


def test_main_works_without_a_pyproject(tmp_path: Path):
    (tmp_path / "pyproject.toml").unlink()
    (tmp_path / "module.py").write_text(OBJECT)
    assert precise_annotations.main(("module.py",)) == 1


@HOOKS
@pytest.mark.parametrize("requires", [">=3.11", ">=3.9,<4", "~=3.11.2"])
def test_main_refuses_a_project_that_allows_python_below_3_12(
    tmp_path: Path, hook, requires: str
):
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\nrequires-python = "{requires}"\n'
    )
    with pytest.raises(SystemExit, match="must not allow Python < 3"):
        hook.main(("module.py",))


@pytest.mark.parametrize(
    ("comment", "expected"),
    [
        pytest.param("noqa: PAN001 - any value", [], id="reason"),
        pytest.param("noqa: PAN001, ANN401 - any value", [], id="several codes"),
        pytest.param("noqa: PAN001 -- any value", [], id="two hyphens"),
        pytest.param("noqa: PAN001 \N{EM DASH} any value", [], id="long dash"),
        pytest.param("noqa: PAN001", ["PAN001"], id="no reason"),
        pytest.param("noqa: PAN001 any value", ["PAN001"], id="no dash"),
        pytest.param("noqa", ["PAN001"], id="no code"),
        pytest.param("noqa: ANN001 - a reason", ["PAN001"], id="code of another tool"),
        pytest.param("noqa: PAN002 - a reason", ["PAN001", "PAN005"], id="wrong code"),
        pytest.param(
            "noqa: PAN001, PAN002 - a reason", ["PAN005"], id="one code too many"
        ),
        pytest.param(
            "noqa: PAN001, PAN042 - a reason", ["PAN005"], id="code that does not exist"
        ),
    ],
)
def test_exemption(report: Report, comment: str, expected: list[str]):
    assert report(precise_annotations, f"{OBJECT}  # {comment}") == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param("a = 1  # noqa: PAN001 - gone", ["PAN005"], id="comment"),
        pytest.param("a = 1  # noqa: E501", [], id="code of another tool"),
        pytest.param('"""Write `# noqa: PAN001 - why`."""', [], id="docstring"),
    ],
)
def test_outdated_exemption(report: Report, source: str, expected: list[str]):
    assert report(precise_annotations, source) == expected


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        pytest.param('ignore = ["PAN001"]', [], id="code"),
        pytest.param('ignore = ["PAN"]', [], id="start of a code"),
        pytest.param('ignore = ["PAN002"]', ["PAN001"], id="another code"),
        pytest.param('per-file-ignores."src/*" = ["PAN001"]', [], id="folder"),
        pytest.param('per-file-ignores."module.py" = ["PAN001"]', [], id="file name"),
        pytest.param(
            'per-file-ignores."tests/*" = ["PAN001"]', ["PAN001"], id="another folder"
        ),
    ],
)
def test_settings_switch_codes_off(report: Report, settings: str, expected: list[str]):
    assert report(precise_annotations, OBJECT, settings=TABLE + settings) == expected


def test_settings_with_an_unknown_code_are_refused(report: Report):
    with pytest.raises(SystemExit, match="unknown code 'PAN9'"):
        report(precise_annotations, OBJECT, settings=f'{TABLE}ignore = ["PAN9"]')


def test_settings_are_parsed_once_for_many_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    names = [f"module_{number}.py" for number in range(3)]
    for name in names:
        (tmp_path / name).write_text("def f(a: tuple[int, ...]) -> int: ...\n" * 3)
    parsed = []
    parse = tomllib.loads
    monkeypatch.setattr(
        tomllib, "loads", lambda text: parsed.append(text) or parse(text)
    )
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "parsed-once"\nrequires-python = ">=3.15"\n'
    )
    assert (immutability.main(names), len(parsed)) == (0, 1)
