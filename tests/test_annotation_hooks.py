from pathlib import Path

import immutable_annotations
import precise_annotations
import pytest


def _codes(find, tmp_path: Path, source: str) -> list[str]:
    path = tmp_path / "module.py"
    path.write_text(source)
    return [violation.code for violation in find(path)]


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
def test_immutable_annotations_reports_mutable_container(tmp_path: Path, source: str):
    assert _codes(immutable_annotations.find_violations, tmp_path, source) == ["IMM001"]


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
def test_immutable_annotations_accepts(tmp_path: Path, source: str):
    assert _codes(immutable_annotations.find_violations, tmp_path, source) == []


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param("def f(a: object): ...", "PAN001", id="object"),
        pytest.param("import typing as t\nA: t.Any = 1", "PAN002", id="module alias"),
        pytest.param(
            "from typing import Any\ndef f(a: Any): ...", "PAN002", id="parameter"
        ),
        pytest.param(
            "from typing import Any\ndef f() -> dict[str, Any]: ...",
            "PAN002",
            id="nested in a return",
        ),
        pytest.param(
            "from typing import Any\nclass A:\n    a: Any", "PAN002", id="attribute"
        ),
        pytest.param(
            "from typing import Any\ndef f():\n    a: Any = 1",
            "PAN002",
            id="local variable",
        ),
        pytest.param(
            "from typing import Any\ntype A = tuple[Any, ...]", "PAN002", id="alias"
        ),
        pytest.param(
            "def f(a: object): ...  # noqa: PAN001", "PAN001", id="no reason given"
        ),
    ],
)
def test_precise_annotations_reports(tmp_path: Path, source: str, expected: str):
    assert _codes(precise_annotations.find_violations, tmp_path, source) == [expected]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("def f(a: int) -> str: ...", id="precise types"),
        pytest.param(
            "from jax import Array\nfrom jaxtyping import Float\n"
            "def f(a: Float[Array, 'n_obs n_states']): ...",
            id="jaxtyping shape",
        ),
        pytest.param(
            "class A:\n    def __eq__(self, other: object) -> bool: ...",
            id="object where the data model asks for it",
        ),
        pytest.param(
            "from typing import Any\n"
            "def f(a: Any): ...  # noqa: ANN401, PAN002 - dynamic serialization",
            id="exempt from ruff's rule as well",
        ),
        pytest.param(
            "def f(a: object): ...  # noqa: PAN001 - any value can be hashed",
            id="exception with a reason",
        ),
    ],
)
def test_precise_annotations_accepts(tmp_path: Path, source: str):
    assert _codes(precise_annotations.find_violations, tmp_path, source) == []


@pytest.mark.parametrize("hook", [immutable_annotations, precise_annotations])
def test_main_fails_on_a_file_it_cannot_parse(tmp_path: Path, hook):
    path = tmp_path / "module.py"
    path.write_text("def f(:\n")
    assert hook.main([str(path)]) == 1


@pytest.mark.parametrize("hook", [immutable_annotations, precise_annotations])
def test_main_accepts_file_without_findings(tmp_path: Path, hook):
    path = tmp_path / "module.py"
    path.write_text("def f(a: int) -> int: ...\n")
    assert hook.main([str(path)]) == 0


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


def test_dict_is_refused_whatever_the_minimum_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    (tmp_path / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.12"\n')
    (tmp_path / "module.py").write_text("def f(a: dict[str, int]): ...\n")
    monkeypatch.chdir(tmp_path)
    assert immutable_annotations.main(["module.py"]) == 1
