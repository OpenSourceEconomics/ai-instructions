from pathlib import Path

import immutable_annotations
import pytest
from conftest import Report


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("def f(a: dict[str, int]): ...", id="parameter"),
        pytest.param("def f(*, a: list[int]): ...", id="keyword-only parameter"),
        pytest.param("def f(*args: set[int]): ...", id="star argument"),
        pytest.param("def f() -> dict[str, int]: ...", id="return"),
        pytest.param("class A:\n    a: list[int]", id="class attribute"),
        pytest.param(
            "class A:\n    def __init__(self):\n        self.a: list[int] = []",
            id="instance attribute",
        ),
        pytest.param("A: dict[str, int] = {}", id="module variable"),
        pytest.param("type A = dict[str, int]", id="type alias"),
        pytest.param(
            "from typing import TypeAlias\nA: TypeAlias = dict[str, int]",
            id="alias with TypeAlias",
        ),
        pytest.param("Names = list[str]", id="alias by assignment"),
        pytest.param("Names = tuple[str, ...] | list[str]", id="alias of a union"),
        pytest.param("def f[T: list[int]](a: T): ...", id="type parameter bound"),
        pytest.param("def f[T = list[int]](a: T): ...", id="type parameter default"),
        pytest.param("def f(a: tuple[list[int], ...]): ...", id="nested"),
        pytest.param("def f(a: int | list[int]): ...", id="union"),
        pytest.param("def f(a: 'list[int]'): ...", id="string annotation"),
        pytest.param(
            "from types import MappingProxyType\n"
            "def f(a: MappingProxyType[str, int]): ...",
            id="mapping proxy",
        ),
        pytest.param(
            "import types\ndef f(a: types.MappingProxyType[str, int]): ...",
            id="through the module",
        ),
        pytest.param(
            "import collections.abc\nA: collections.abc.MutableSequence[int]",
            id="through a submodule",
        ),
        pytest.param(
            "from collections import deque as queue\ndef f(a: queue[int]): ...",
            id="renamed import",
        ),
        pytest.param(
            "def f():\n    def g(a: list[int]): ...",
            id="signature of a nested function",
        ),
    ],
)
def test_immutable_annotations_reports_mutable_container(report: Report, source: str):
    assert report(immutable_annotations, source) == ["IMM001"]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "def f(a: frozendict[str, int], b: frozenset[int]) -> tuple[int, ...]: ...",
            id="immutable containers",
        ),
        pytest.param(
            "from collections.abc import Mapping, Sequence\n"
            "def f(a: Mapping[str, int], b: Sequence[int]): ...",
            id="abstract read-only containers",
        ),
        pytest.param("def f():\n    a: list[int] = []", id="local variable"),
        pytest.param("class A(dict[str, int]): ...", id="class base"),
        pytest.param("def f(a: type[dict]): ...", id="the class itself"),
        pytest.param("FIRST = list[0]\nfirst = list[0]", id="subscripted value"),
        pytest.param(
            "from typing import Literal\ndef f(a: Literal['list']): ...", id="literal"
        ),
        pytest.param(
            "from project import deque\ndef f(a: deque): ...", id="same name elsewhere"
        ),
        pytest.param(
            "def f(a: list[int]): ...  # noqa: IMM001 - the caller fills it",
            id="exception with a reason",
        ),
    ],
)
def test_immutable_annotations_accepts(report: Report, source: str):
    assert report(immutable_annotations, source) == []


PROXY = "from types import MappingProxyType\nA: MappingProxyType[str, int]\n"


def _status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, pyproject: str) -> int:
    """The hook's exit status for a module with a `MappingProxyType`."""
    (tmp_path / "pyproject.toml").write_text(pyproject)
    (tmp_path / "module.py").write_text(PROXY)
    monkeypatch.chdir(tmp_path)
    return immutable_annotations.main(["module.py"])


@pytest.mark.parametrize(
    ("requires", "expected"),
    [
        (">=3.12", 0),
        (">=3.14,<3.15", 0),
        ("<3.16,>=3.14", 0),
        ("~=3.14.0", 0),
        ("==3.14.*", 0),
        (">=3.15", 1),
        ("==3.15.*", 1),
        (">= 3.16", 1),
    ],
)
def test_mapping_proxy_is_refused_once_every_supported_python_has_frozendict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, requires: str, expected: int
):
    pyproject = f'[project]\nrequires-python = "{requires}"\n'
    assert _status(tmp_path, monkeypatch, pyproject=pyproject) == expected


@pytest.mark.parametrize(
    "pyproject",
    [
        pytest.param("", id="no project table"),
        pytest.param("[project]\n", id="no requires-python"),
        pytest.param('[project]\nrequires-python = "<3.15"\n', id="no lower bound"),
        pytest.param('[project]\nrequires-python = ">3.14"\n', id="unread: above"),
        pytest.param('[project]\nrequires-python = ">=3"\n', id="unread: major only"),
    ],
)
def test_immutable_annotations_asks_for_the_minimum_python(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    pyproject: str,
):
    status = _status(tmp_path, monkeypatch, pyproject=pyproject)
    assert (status, "`>=3.14`" in capsys.readouterr().out) == (1, True)


def test_immutable_annotations_needs_a_pyproject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.chdir(tmp_path)
    status = immutable_annotations.main(["module.py"])
    assert (status, "`>=3.14`" in capsys.readouterr().out) == (1, True)


def test_dict_is_refused_whatever_the_minimum_python(report: Report):
    source = "def f(a: dict[str, int]): ..."
    assert report(immutable_annotations, source, python=">=3.12") == ["IMM001"]


def test_outdated_exemption_is_reported(report: Report):
    source = "def f(a: int): ...  # noqa: IMM001 - the caller fills it"
    assert report(immutable_annotations, source) == ["IMM010"]
