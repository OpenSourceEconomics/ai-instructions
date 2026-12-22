import json
import subprocess
from pathlib import Path

import precise_annotations
import pytest
from conftest import Report

ANY = "from typing import Any\n"
SHAPED = "from jax import Array\nfrom jaxtyping import Float, PyTree\n"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param("def f(a: object): ...", "PAN001", id="object"),
        pytest.param("class A(list[object]): ...", "PAN001", id="object in a base"),
        pytest.param("import typing as t\nA: t.Any = 1", "PAN002", id="module alias"),
        pytest.param(ANY + "def f(a: Any): ...", "PAN002", id="parameter"),
        pytest.param(ANY + "def f() -> dict[str, Any]: ...", "PAN002", id="return"),
        pytest.param(ANY + "class A:\n    a: Any", "PAN002", id="attribute"),
        pytest.param(ANY + "def f():\n    a: Any = 1", "PAN002", id="local variable"),
        pytest.param(ANY + "type A = tuple[Any, ...]", "PAN002", id="alias"),
        pytest.param(ANY + "class A(Any): ...", "PAN002", id="class base"),
        pytest.param(ANY + "class A[T: Any]: ...", "PAN002", id="type parameter bound"),
        pytest.param(ANY + "class A[T = Any]: ...", "PAN002", id="its default"),
        pytest.param(
            "from typing import Any, TypeVar\nT = TypeVar('T', bound=Any)",
            "PAN002",
            id="bound of a TypeVar",
        ),
        pytest.param(
            "from typing import Any, TypeVar\nT = TypeVar('T', int, list[Any])",
            "PAN002",
            id="constraint of a TypeVar",
        ),
        pytest.param(
            "from typing import Any, cast\na = cast('Any', 1)", "PAN002", id="cast"
        ),
        pytest.param(
            "from typing import cast\na = cast(typ=object, val=1)",
            "PAN001",
            id="cast with keywords",
        ),
        pytest.param(
            "from typing import Annotated\ntype A = Annotated[object, 'any value']",
            "PAN001",
            id="object with a description",
        ),
    ],
)
def test_reports_imprecise_type(report: Report, source: str, expected: str):
    assert report(precise_annotations, source) == [expected]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("def f(a: int) -> str: ...", id="precise types"),
        pytest.param(
            "class A:\n    def __eq__(self, other: object) -> bool: ...",
            id="object where the data model asks for it",
        ),
        pytest.param(
            "class A:\n    def __deepcopy__(self, memo: dict[int, object]): ...",
            id="object in the memo of a deep copy",
        ),
        pytest.param("class A(object): ...", id="object as the base class"),
        pytest.param("class A(namedtuple('A', 'x')): ...", id="base from a call"),
        pytest.param(
            ANY + "def f(a: Any): ...  # noqa: ANN401, PAN002 - dynamic serialization",
            id="exempt from ruff's rule as well",
        ),
        pytest.param(
            "def f(a: object): ...  # noqa: PAN001 - any value can be hashed",
            id="exception with a reason",
        ),
        pytest.param(
            "from typing import TypeVar\nT = TypeVar('T', bound=int, covariant=True)",
            id="precise TypeVar",
        ),
        pytest.param("a = cast()\nb = cast(1, 2)", id="another function named cast"),
        pytest.param(
            "from typing import Annotated\ntype A = Annotated[object, Is[check]]",
            id="object with a validator",
        ),
        pytest.param(
            SHAPED + "def f(a: PyTree[int, 'object']): ...", id="name of a tree"
        ),
    ],
)
def test_accepts_precise_type(report: Report, source: str):
    assert report(precise_annotations, source) == []


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("Names = tuple[str, ...]", id="assignment"),
        pytest.param("Name = str | int", id="union"),
        pytest.param("Name = 'Other' | None", id="union with a quoted type"),
        pytest.param(
            "import numpy as np\nName = T | np.ndarray", id="union with an array"
        ),
        pytest.param("from a import b\nName = b[int]", id="imported generic"),
        pytest.param(
            "from typing import TypeAlias\nName: TypeAlias = str", id="TypeAlias"
        ),
        pytest.param("if CONDITION:\n    Name = str | int", id="in a condition"),
    ],
)
def test_reports_alias_without_the_type_statement(report: Report, source: str):
    assert report(precise_annotations, source) == ["PAN003"]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("type Names = tuple[str, ...]", id="type statement"),
        pytest.param("FIRST = names[0]\nfirst = names[0]", id="subscripted value"),
        pytest.param("Total = a + b", id="sum"),
        pytest.param("Name = TABLE['x']", id="lookup"),
        pytest.param("import os\nMode = os.O_RDONLY | os.O_CREAT", id="flags"),
        pytest.param("Mode = f() | 1", id="values"),
        pytest.param("Name = other", id="another name"),
        pytest.param("def f():\n    Name = names[0]", id="local variable"),
    ],
)
def test_accepts_what_is_no_old_alias(report: Report, source: str):
    assert report(precise_annotations, source) == []


@pytest.mark.parametrize("value", ["Any", "object"])
def test_alias_of_anything_is_imprecise_as_well(report: Report, value: str):
    codes = report(precise_annotations, f"{ANY}Json = {value}")
    assert codes == ["PAN001" if value == "object" else "PAN002", "PAN003"]


def test_old_alias_passes_where_python_may_lack_the_type_statement(report: Report):
    source = "Names = tuple[str, ...]"
    assert report(precise_annotations, source, python=">=3.11") == []


SHAPES = ("n", "...", "3", "n+1", "n ", " n", " ...", "", "n m", "*batch", "#n")


def test_reports_exactly_the_shapes_that_ruff_unquotes(report: Report, tmp_path: Path):
    """Once this fails because ruff leaves the shapes alone, `PAN004` can go."""
    path = tmp_path / "shapes.py"
    source = {
        shape: f'{SHAPED}def f(a: Float[Array, "{shape}"]): ...\n' for shape in SHAPES
    }
    changed = set()
    for shape, text in source.items():
        path.write_text(text)
        command = ["ruff", "check", "--isolated", "--target-version=py314"]
        options = ["--select=UP037", "--output-format=json", "--exit-zero", str(path)]
        done = subprocess.run(  # noqa: S603
            [*command, *options], check=True, capture_output=True, text=True
        )
        if json.loads(done.stdout):
            changed.add(shape)
    reported = {
        shape for shape, text in source.items() if report(precise_annotations, text)
    }
    assert reported == changed == {"n", "...", "3", "n+1", "n "}


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("def f(a: Float[Array, ...]): ...", id="ellipsis"),
        pytest.param("def f(a: Float[Array, n]): ...", id="name"),
        pytest.param("def f(a: Float[Array, 3]): ...", id="number"),
        pytest.param("def f(a: int | Float[Array, n - 1]): ...", id="nested"),
        pytest.param("type Vector = Float[Array, ...]", id="in an alias"),
        pytest.param("class A:\n    a: Float[Array, 'n']", id="attribute"),
        pytest.param("def f() -> Float[Array, 'n']: ...", id="return"),
        pytest.param("def f(a: \"Float[Array, 'n']\"): ...", id="in quotes"),
    ],
)
def test_reports_shape_that_breaks(report: Report, source: str):
    assert report(precise_annotations, SHAPED + source) == ["PAN004"]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("type Vector = Float[Array, 'n']", id="in an alias"),
        pytest.param("N = 'n_obs'\ndef f(a: Float[Array, N]): ...", id="constant"),
        pytest.param("def f(a: Float[Array, f'{Array} m']): ...", id="f-string"),
        pytest.param("def f(a: PyTree[Array, 'T']): ...", id="tree"),
        pytest.param("def f(a: dict[Array, 'n']): ...", id="not a jaxtyping type"),
    ],
)
def test_accepts_shape_that_works(report: Report, source: str):
    assert report(precise_annotations, SHAPED + source) == []


@pytest.mark.parametrize(
    ("python", "first_line", "expected"),
    [
        (">=3.13", "", []),
        (">=3.13", "from __future__ import annotations\n", ["PAN004"]),
        (">=3.14", "", ["PAN004"]),
        ("<4", "", ["PAN004"]),
    ],
)
def test_quoted_shape_is_safe_until_ruff_removes_quotes(
    report: Report, python: str, first_line: str, expected: list[str]
):
    source = f"{first_line}{SHAPED}def f(a: Float[Array, 'n']): ..."
    assert report(precise_annotations, source, python=python) == expected
