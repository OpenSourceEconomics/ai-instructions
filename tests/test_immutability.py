from pathlib import Path

import immutability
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
        pytest.param(
            "from collections.abc import Mapping\ndef f(a: Mapping[str, int]): ...",
            id="abstract container",
        ),
        pytest.param(
            "from collections.abc import Iterable\ndef f(a: Iterable[int]): ...",
            id="iterable parameter",
        ),
        pytest.param(
            "from collections.abc import Iterable\n"
            "def f() -> tuple[Iterable[int], ...]: ...",
            id="iterable inside a return",
        ),
        pytest.param("import weakref\nA: weakref.WeakSet[int]", id="weak container"),
        pytest.param("class A(dict[str, int]): ...", id="subclass of a dict"),
        pytest.param(
            "from typing import TypedDict\nA = TypedDict('A', {'a': int})",
            id="TypedDict by a call",
        ),
        pytest.param(
            "from typing import TypedDict\nclass A(TypedDict):\n    a: list[int]",
            id="TypedDict, reported once",
        ),
        pytest.param(
            "from typing import TypedDict\nclass A(TypedDict): ...\n"
            "class B(A):\n    b: list[int]",
            id="fields of a derived TypedDict",
        ),
        pytest.param(
            "from typing import NewType\nA = NewType('A', list[int])", id="NewType"
        ),
        pytest.param("class A:\n    a: dict[str, int] = {}", id="annotation and value"),
        pytest.param("A: dict[str, int] = {}", id="variable, annotation and value"),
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
def test_immutability_reports_mutable_container(report: Report, source: str):
    assert report(immutability, source) == ["IMM001"]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "def f(a: frozendict[str, int], b: frozenset[int]) -> tuple[int, ...]: ...",
            id="immutable containers",
        ),
        pytest.param(
            "from collections.abc import Iterable\ndef f() -> Iterable[int]: ...",
            id="return type of a generator",
        ),
        pytest.param(
            "from collections.abc import Iterable\ndef f() -> 'Iterable[int]': ...",
            id="the same in quotes",
        ),
        pytest.param(
            "from collections.abc import Mapping\nclass A(Mapping[str, int]): ...",
            id="class that implements a read-only mapping",
        ),
        pytest.param(
            "from typing import cast\ndef f(a):\n    return cast('list[int]', a)",
            id="cast to a mutable container",
        ),
        pytest.param(
            "class A:\n    def __deepcopy__(self, memo: dict[int, A]): ...",
            id="memo of a deep copy",
        ),
        pytest.param(
            "type A = (  # noqa: IMM001 - a reason\n    int\n    | dict[str, int]\n)",
            id="exception on the first line of a statement",
        ),
        pytest.param(
            "type A = (\n    int\n    | dict[str, int]  # noqa: IMM001 - a reason\n)",
            id="exception on the line itself",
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
def test_immutability_accepts(report: Report, source: str):
    assert report(immutability, source) == []


PROXY = "from types import MappingProxyType\nA: MappingProxyType[str, int]\n"


def _status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, pyproject: str) -> int:
    """The hook's exit status for a module with a `MappingProxyType`."""
    (tmp_path / "pyproject.toml").write_text(pyproject)
    (tmp_path / "module.py").write_text(PROXY)
    monkeypatch.chdir(tmp_path)
    return immutability.main(("module.py",))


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
def test_immutability_asks_for_the_minimum_python(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    pyproject: str,
):
    status = _status(tmp_path, monkeypatch, pyproject=pyproject)
    assert (status, "`>=3.14`" in capsys.readouterr().out) == (1, True)


def test_immutability_needs_a_pyproject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.chdir(tmp_path)
    status = immutability.main(("module.py",))
    assert (status, "`>=3.14`" in capsys.readouterr().out) == (1, True)


def test_dict_is_refused_whatever_the_minimum_python(report: Report):
    source = "def f(a: dict[str, int]): ..."
    assert report(immutability, source, python=">=3.12") == ["IMM001"]


def test_outdated_exemption_is_reported(report: Report):
    source = "def f(a: int): ...  # noqa: IMM001 - the caller fills it"
    assert report(immutability, source) == ["IMM010"]


BOUNDARY = '[tool.immutability]\nboundary = ["src/project/api.py"]\n'
ABC = "from collections.abc import Mapping\nfrom dataclasses import dataclass, field\n"


def _at_boundary(report: Report, source: str) -> list[str]:
    return report(
        immutability, ABC + source, settings=BOUNDARY, path="src/project/api.py"
    )


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("def f(a: Mapping[str, int]): ...", id="public function"),
        pytest.param(
            "class A:\n    def f(self, a: Mapping[str, int]): ...", id="public method"
        ),
        pytest.param(
            "class A:\n    def __init__(self, a: Mapping[str, int]): ...",
            id="constructor",
        ),
        pytest.param(
            "@dataclass(frozen=True)\nclass A:\n    a: Mapping[str, int]",
            id="dataclass field",
        ),
        pytest.param(
            "import numpy as np\n@dataclass(frozen=True)\nclass A:\n    a: np.ndarray",
            id="array in a dataclass field",
        ),
        pytest.param("type A = Mapping[str, int]", id="public alias"),
        pytest.param("Lookup = Mapping[str, int]", id="public alias by assignment"),
        pytest.param(
            "from typing import TypeAlias\nA: TypeAlias = Mapping[str, int]",
            id="public alias with TypeAlias",
        ),
    ],
)
def test_boundary_takes_abstract_containers(report: Report, source: str):
    assert _at_boundary(report, source) == []


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param("def f(a: dict[str, int]): ...", "IMM001", id="mutable"),
        pytest.param("def f() -> Mapping[str, int]: ...", "IMM001", id="return"),
        pytest.param("def _f(a: Mapping[str, int]): ...", "IMM001", id="private"),
        pytest.param(
            "class _A:\n    def f(self, a: Mapping[str, int]): ...",
            "IMM001",
            id="method of a private class",
        ),
        pytest.param(
            "def f():\n    def g(a: Mapping[str, int]): ...",
            "IMM001",
            id="nested function",
        ),
        pytest.param("class A:\n    a: Mapping[str, int]", "IMM001", id="plain class"),
        pytest.param(
            "@dataclass(frozen=True)\nclass A:\n"
            "    a: Mapping[str, int] = field(init=False)",
            "IMM001",
            id="field that is no constructor parameter",
        ),
        pytest.param("type _A = Mapping[str, int]", "IMM001", id="private alias"),
        pytest.param(
            "@dataclass(frozen=True)\nclass A:\n"
            "    a: Mapping[str, int] = field(default_factory=dict)",
            "IMM005",
            id="own default",
        ),
        pytest.param(
            "import pandas as pd\n@dataclass(frozen=True)\nclass A:\n"
            "    a: pd.DataFrame",
            "IMM003",
            id="pandas object",
        ),
    ],
)
def test_boundary_stays_strict_otherwise(report: Report, source: str, expected: str):
    assert _at_boundary(report, source) == [expected]


ARRAYS = (
    "import functools\nimport numpy as np\nimport pandas as pd\n"
    "from numpy.typing import NDArray\nfrom collections.abc import Callable\n"
)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param("class A:\n    a: np.ndarray", ["IMM002"], id="attribute"),
        pytest.param("A: NDArray[np.float64]", ["IMM002"], id="module variable"),
        pytest.param(
            "@functools.cache\ndef f() -> np.ndarray: ...", ["IMM002"], id="cache"
        ),
        pytest.param(
            "@functools.lru_cache(maxsize=1)\ndef f() -> tuple[np.ndarray, int]: ...",
            ["IMM002"],
            id="cache with arguments",
        ),
        pytest.param("class A:\n    a: pd.DataFrame", ["IMM003"], id="data frame"),
        pytest.param("class A:\n    a: pd.Series | None", ["IMM003"], id="series"),
        pytest.param("def f(a: np.ndarray) -> pd.Series: ...", [], id="passed around"),
        pytest.param("def f():\n    a: np.ndarray", [], id="local variable"),
        pytest.param(
            "class A:\n    a: Callable[[np.ndarray], np.ndarray]", [], id="function"
        ),
        pytest.param(
            "from project.typing import ReadOnlyArray\nclass A:\n    a: ReadOnlyArray",
            [],
            id="read-only type",
        ),
    ],
)
def test_stored_arrays(report: Report, source: str, expected: list[str]):
    assert report(immutability, ARRAYS + source) == expected


READ_ONLY = "from typing import Annotated\nfrom beartype.vale import Is\n"


@pytest.mark.parametrize(
    ("aliases", "expected"),
    [
        pytest.param("A = np.ndarray", ["IMM002"], id="assignment"),
        pytest.param("type A = np.ndarray", ["IMM002"], id="type statement"),
        pytest.param(
            "from typing import TypeAlias\nA: TypeAlias = np.ndarray",
            ["IMM002"],
            id="TypeAlias",
        ),
        pytest.param("A = NDArray[np.float64]", ["IMM002"], id="with arguments"),
        pytest.param("type A[T] = NDArray[T]", ["IMM002"], id="generic"),
        pytest.param("A = np.ndarray | np.floating", ["IMM002"], id="union"),
        pytest.param("type A = 'np.ndarray'", ["IMM002"], id="in quotes"),
        pytest.param("A = B\nB = np.ndarray", ["IMM002"], id="chain"),
        pytest.param(
            "type A = tuple[B, ...]\ntype B = NDArray[np.float64]",
            ["IMM002"],
            id="chain through a container",
        ),
        pytest.param(
            "type A = tuple[np.ndarray, np.ndarray]", ["IMM002"], id="reported once"
        ),
        pytest.param(
            "if CONDITION:\n    A = np.ndarray", ["IMM002"], id="in a condition"
        ),
        pytest.param("type A = tuple[A, ...] | np.ndarray", ["IMM002"], id="recursive"),
        pytest.param("type A = pd.DataFrame", ["IMM003"], id="data frame"),
        pytest.param("type A = tuple[A, ...] | int", [], id="recursive, no array"),
        pytest.param("type A = tuple[int, ...]", [], id="no array"),
        pytest.param("type A = Callable[[np.ndarray], np.ndarray]", [], id="function"),
        pytest.param(
            "type A = Annotated[NDArray[np.generic], Is[_is_read_only]]",
            [],
            id="read-only",
        ),
        pytest.param(
            "type A[T] = Annotated[NDArray[T], Is[_is_read_only]]",
            [],
            id="generic read-only",
        ),
        pytest.param(
            "type A = Annotated[NDArray, Is[lambda array: not array.flags.writeable]]",
            [],
            id="read-only by a lambda",
        ),
        pytest.param(
            "type A = tuple[B, ...]\nB = Annotated[NDArray, Is[_is_read_only]] | None",
            [],
            id="chain to read-only",
        ),
        pytest.param(
            "type A = Annotated[np.ndarray, Is[_is_sorted]]",
            ["IMM002"],
            id="validator that allows writing",
        ),
        pytest.param(
            "def f():\n    A = np.ndarray", [], id="local variable of the same name"
        ),
    ],
)
def test_stored_arrays_behind_an_alias(
    report: Report, aliases: str, expected: list[str]
):
    source = f"{ARRAYS}{READ_ONLY}{aliases}\nclass C:\n    a: A"
    assert report(immutability, source) == expected


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("from project.arrays import A", id="absolute"),
        pytest.param("from .arrays import A", id="relative"),
        pytest.param("from ..project.arrays import A", id="relative to a parent"),
        pytest.param("from project.arrays import B as A", id="renamed"),
        pytest.param("from project import A", id="passed on by the package"),
        pytest.param("from . import A", id="from the own package"),
        pytest.param("from . import arrays\ntype A = arrays.A", id="through a module"),
        pytest.param("import project.arrays\ntype A = project.arrays.A", id="dotted"),
        pytest.param("from .arrays import A as B\nA = B | None", id="chain"),
    ],
)
@pytest.mark.parametrize(
    ("definition", "expected"),
    [
        ("NDArray[np.float64]", ["IMM002"]),
        ("Annotated[NDArray[np.float64], Is[_is_read_only]]", []),
    ],
)
def test_stored_arrays_behind_an_imported_alias(
    tmp_path: Path, report: Report, statement: str, definition: str, expected: list[str]
):
    package = tmp_path / "src/project"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("from project.arrays import A")
    arrays = f"{ARRAYS}{READ_ONLY}type A = {definition}\ntype B = A"
    (package / "arrays.py").write_text(arrays)
    source = f"{statement}\nclass C:\n    a: A"
    assert report(immutability, source) == expected


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("from elsewhere.arrays import A", id="other project"),
        pytest.param("from .arrays import A", id="name the module does not define"),
        pytest.param("from .module import A", id="import of itself"),
        pytest.param("from ........arrays import A", id="above the project"),
    ],
)
def test_imported_name_without_a_definition_passes(
    tmp_path: Path, report: Report, statement: str
):
    package = tmp_path / "src/project"
    package.mkdir(parents=True)
    (package / "arrays.py").write_text("")
    source = f"{statement}\nclass C:\n    a: A"
    assert report(immutability, source) == []


def test_script_outside_a_package_may_name_its_own_folder(report: Report):
    source = "from . import A\nclass C:\n    a: A"
    assert report(immutability, source, path="module.py") == []


def test_alias_may_carry_arguments_where_it_is_used(report: Report):
    source = "type A[T] = NDArray[T]\nclass C:\n    a: tuple[A[np.float64], ...]"
    assert report(immutability, ARRAYS + source) == ["IMM002"]


def test_alias_is_named_with_what_it_means(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    (tmp_path / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.15"')
    source = "import numpy as np\ntype A = np.ndarray\nclass C:\n    a: A"
    (tmp_path / "module.py").write_text(source)
    monkeypatch.chdir(tmp_path)
    immutability.main(("module.py",))
    message = "4: IMM002 attribute stores a writable NumPy array: `A` (`ndarray`)"
    assert message in capsys.readouterr().out


def test_container_behind_an_alias_is_reported_where_the_alias_is_defined(
    report: Report,
):
    source = "type A = dict[str, int]\nclass C:\n    a: A"
    assert report(immutability, source) == ["IMM001"]


@pytest.mark.parametrize(
    ("decorator", "expected"),
    [
        ("@dataclass", ["IMM004"]),
        ("@dataclass()", ["IMM004"]),
        ("@dataclass(frozen=False)", ["IMM004"]),
        ("@dataclass(slots=True, frozen=True)", []),
        ("@final", []),
    ],
)
def test_dataclass_must_be_frozen(report: Report, decorator: str, expected: list[str]):
    source = f"from dataclasses import dataclass\n{decorator}\nclass A: ..."
    assert report(immutability, source) == expected


VALUES = "from collections import defaultdict\nfrom dataclasses import field\n"


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("CACHE = {}", id="module variable"),
        pytest.param("if CONDITION:\n    CACHE = []", id="in a condition"),
        pytest.param("CACHE = {key: 1 for key in KEYS}", id="comprehension"),
        pytest.param("CACHE = defaultdict(int)", id="constructor"),
        pytest.param("CACHE = {} if CONDITION else None", id="conditional value"),
        pytest.param("CACHE = [0] + OTHER", id="sum"),
        pytest.param("CACHE = 3 * [0]", id="repetition"),
        pytest.param("CACHE: frozendict[str, int] = {}", id="wrong annotation"),
        pytest.param("class A:\n    a = set()", id="class attribute"),
        pytest.param("class A:\n    a: B = field(default=[])", id="field default"),
        pytest.param(
            "class A:\n    a: B = field(kw_only=True, default_factory=dict)",
            id="field factory",
        ),
        pytest.param(
            "class A:\n    a: B = field(default_factory=lambda: {'a': 1})",
            id="field lambda",
        ),
        pytest.param(
            "class A:\n    def __init__(self):\n        self.a = []", id="attribute"
        ),
        pytest.param(
            "class A:\n    def __post_init__(self):\n"
            "        object.__setattr__(self, 'a', {})",
            id="attribute of a frozen class",
        ),
        pytest.param(
            "class A:\n    def __post_init__(self):\n"
            "        super().__setattr__('a', {})",
            id="attribute through super",
        ),
    ],
)
def test_reports_mutable_value_that_lasts(report: Report, source: str):
    assert report(immutability, VALUES + source) == ["IMM005"]


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ("", ["IMM001"]),
        ('ignore = ["IMM001"]', ["IMM005"]),
        ('per-file-ignores."src/*" = ["IMM001"]', ["IMM005"]),
        ('ignore = ["IMM001", "IMM005"]', []),
    ],
)
def test_mutable_value_is_reported_once_whichever_code_is_on(
    report: Report, settings: str, expected: list[str]
):
    source = "CACHE: dict[str, int] = {}"
    table = f"[tool.immutability]\n{settings}"
    assert report(immutability, source, settings=table) == expected


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("CACHE = frozendict({'a': 1})", id="immutable value"),
        pytest.param("CACHE = frozendict() | {'a': 1}", id="union with a frozendict"),
        pytest.param("def f():\n    a = {}", id="local variable"),
        pytest.param("__all__ = ['f']", id="__all__"),
        pytest.param("class A:\n    __slots__ = ['a']", id="__slots__"),
        pytest.param(
            "class A:\n    a: B = field(default_factory=tuple)", id="immutable factory"
        ),
        pytest.param("class A:\n    a: B = field(init=True)", id="no default"),
        pytest.param("class A:\n    a: int", id="no value"),
        pytest.param(
            "class A:\n    def __init__(self):\n        self.__annotations__ = {}",
            id="metadata",
        ),
        pytest.param(
            "class A:\n    def __init__(self):\n"
            "        object.__setattr__(self, '__annotations__', {})",
            id="metadata of a frozen class",
        ),
        pytest.param(
            "class A:\n    def __init__(self, b):\n"
            "        self.a, c = 1, []\n        c[0] = 1",
            id="local list in a constructor",
        ),
    ],
)
def test_accepts_value_that_is_immutable_or_local(report: Report, source: str):
    assert report(immutability, VALUES + source) == []


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("tuple[int, ...]", ["IMM006"]),
        ("frozendict[str, int]", ["IMM006"]),
        ("frozenset[int] | None", ["IMM006"]),
        ("int", []),
    ],
)
@pytest.mark.parametrize("call", ["cast({}, a)", "cast(typ={}, val=a)"])
def test_cast_to_immutable_container(
    report: Report, call: str, target: str, expected: list[str]
):
    source = f"from typing import cast\ndef f(a):\n    {call.format(repr(target))}"
    assert report(immutability, source) == expected


@pytest.mark.parametrize(
    "statement",
    [
        "self.a = 1",
        "self.a += 1",
        "self.a: int = 1",
        "self.a[0] = 1",
        "self.a.b = 1",
        "del self.a",
        "self.a, b = 1, 2",
        "for self.a in range(3): ...",
        "setattr(self, name, 1)",
        "delattr(self, 'a')",
        "object.__setattr__(self, 'a', 1)",
        "object.__delattr__(self, 'a')",
        "super().__setattr__('a', 1)",
        "self.__setattr__('a', 1)",
        "def g():\n            self.a = 1",
    ],
)
def test_method_must_not_change_its_object(report: Report, statement: str):
    source = f"class A:\n    def f(self):\n        {statement}"
    assert report(immutability, source) == ["IMM007"]


@pytest.mark.parametrize(
    "name", ["__init__", "__new__", "__post_init__", "__setstate__"]
)
def test_constructor_may_change_its_object(report: Report, name: str):
    source = f"class A:\n    def {name}(self):\n        self.a = 1"
    assert report(immutability, source) == []


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("def f(a):\n    a.b = 1", id="attribute of a parameter"),
        pytest.param("def f(a):\n    a['b'] = 1", id="item of a parameter"),
        pytest.param("def f(a):\n    a.loc[0, 'b'] = 1", id="data frame"),
        pytest.param("def f(a):\n    a[0] += 1", id="in place"),
        pytest.param("def f(a):\n    a += 1\n    a[0] = 1", id="after an addition"),
        pytest.param("def f(a):\n    del a['b']", id="deletion"),
        pytest.param("def f(a):\n    setattr(a, 'b', 1)", id="setattr"),
        pytest.param(
            "def f(a):\n    object.__setattr__(a, 'b', 1)", id="around a frozen class"
        ),
        pytest.param("def f():\n    CACHE['b'] = 1", id="module variable"),
        pytest.param(
            "def f():\n    global CACHE\n    CACHE = g()\n    CACHE['b'] = 1",
            id="global variable",
        ),
        pytest.param(
            "def f():\n    a = g()\n    def h():\n        a['b'] = 1",
            id="variable of the enclosing function",
        ),
        pytest.param(
            "class A:\n    def __init__(self, a):\n        a.b = 1",
            id="parameter of a constructor",
        ),
        pytest.param(
            "class A:\n    @staticmethod\n    def f(a):\n        a.b = 1",
            id="static method",
        ),
        pytest.param(
            "class A:\n    def f():\n        CACHE['b'] = 1", id="without parameters"
        ),
        pytest.param("async def f(a):\n    a.b = 1", id="coroutine"),
        pytest.param("def f(a):\n    a.flags.writeable = True", id="unlocked array"),
        pytest.param(
            "class A:\n    def __init__(self, b):\n"
            "        self.b = b\n        self.b.c = 1",
            id="object that a constructor keeps",
        ),
        pytest.param("def f(a):\n    a.b = 1\n    a = copy(a)", id="before the copy"),
        pytest.param(
            "def f(a):\n    if c:\n        a = copy(a)\n    a.b = 1",
            id="copy on one path",
        ),
        pytest.param(
            "def f(a, c):\n    a = copy(a) if c else a\n    a.b = 1",
            id="copy in a conditional expression",
        ),
        pytest.param(
            "def f(a):\n    a = g() or a\n    a.b = 1", id="fallback to the parameter"
        ),
        pytest.param(
            "def f(a, c):\n    a: A = (c := c or a)\n    a.b = 1",
            id="bound to another parameter",
        ),
        pytest.param(
            "def f(a):\n    a = CACHE\n    a.b = 1", id="bound to a module variable"
        ),
        pytest.param(
            "def f(a):\n    for a in g(a): ...\n    a.b = 1",
            id="loop that may not run",
        ),
        pytest.param(
            "def f(a):\n    while g():\n        a = copy(a)\n    a.b = 1",
            id="condition that may not hold",
        ),
        pytest.param(
            "def f(a):\n    try:\n        a = copy(a)\n    except E:\n        pass\n"
            "    a.b = 1",
            id="copy that may fail",
        ),
        pytest.param(
            "def f(a):\n    match g():\n        case 1:\n            a = copy(a)\n"
            "    a.b = 1",
            id="copy in one case",
        ),
        pytest.param(
            "def f(a):\n    [a for a in g()]\n    a.b = 1",
            id="same name in a comprehension",
        ),
        pytest.param(
            "def f(a):\n    [setattr(a, 'b', c) for c in g()]",
            id="within a comprehension",
        ),
        pytest.param(
            "def f(a):\n    if g(a.b(setattr(a, 'c', 1))): ...", id="condition"
        ),
        pytest.param(
            "def f(a):\n    a: A\n    a.b = 1",
            id="bare annotation of a parameter",
        ),
        pytest.param(
            "def f():\n    global CACHE\n    CACHE: dict\n    CACHE['b'] = 1",
            id="bare annotation of a global variable",
        ),
        pytest.param(
            "def f(a):\n    c = a\n    c.b = 1",
            id="second name",
        ),
        pytest.param(
            "def f(*, a):\n    c: A = a\n    c['b'] = 1",
            id="second name with an annotation",
        ),
        pytest.param(
            "def f(a):\n    c = d = a\n    d.b = 1",
            id="two second names",
        ),
        pytest.param(
            "def f(a):\n    c = a\n    d = c\n    d.b = 1",
            id="second name of a second name",
        ),
        pytest.param(
            "def f(a):\n    c = a or g()\n    c.b = 1",
            id="second name with a fallback",
        ),
        pytest.param(
            "def f():\n    c = CACHE\n    c['b'] = 1",
            id="second name of a module variable",
        ),
        pytest.param(
            "def f(a):\n    c = copy(a)\n    c = a\n    c.b = 1",
            id="second name after a copy",
        ),
        pytest.param(
            "def f(a):\n    if g():\n        c = a\n    else:\n"
            "        c = copy(a)\n    c.b = 1",
            id="second name on one path",
        ),
        pytest.param(
            "def f(a):\n    c = {}\n    for d in g():\n        c = a\n    c['b'] = 1",
            id="second name in a loop",
        ),
        pytest.param(
            "def f(a):\n    c = {}\n    try:\n        c = a\n    finally:\n"
            "        g()\n    c['b'] = 1",
            id="second name in a try",
        ),
        pytest.param(
            "def f(a):\n    c = {}\n    try:\n        g()\n    finally:\n"
            "        c = a\n    c['b'] = 1",
            id="second name in a finally",
        ),
        pytest.param(
            "class A:\n    def __init__(self, a):\n        c = a\n        c.b = 1",
            id="second name in a constructor",
        ),
    ],
)
def test_function_must_not_change_foreign_object(report: Report, source: str):
    assert report(immutability, source) == ["IMM008"]


@pytest.mark.parametrize(
    "body",
    [
        pytest.param("b = {}\n    b['c'] = 1", id="own container"),
        pytest.param("a = a.copy()\n    a['b'] = 1", id="copy of a parameter"),
        pytest.param(
            "a = copy(a) if g() else h(a)\n    a.b = 1", id="copy in either case"
        ),
        pytest.param(
            "b = copy(a)\n    a = b\n    a.b = 1", id="bound to an own object"
        ),
        pytest.param("a: A\n    a = copy(a)\n    a.b = 1", id="bare annotation"),
        pytest.param(
            "if g():\n        a = copy(a)\n        a.b = 1", id="copy on this path"
        ),
        pytest.param(
            "if g():\n        a = copy(a)\n    else:\n        a = h()\n    a.b = 1",
            id="copy on every path",
        ),
        pytest.param(
            "if g():\n        return a\n    else:\n        a = h()\n    a.b = 1",
            id="copy on every path that goes on",
        ),
        pytest.param(
            "if g():\n        return\n    else:\n        raise E\n    a.b = 1",
            id="never reached",
        ),
        pytest.param(
            "try:\n        a = g()\n    except E:\n        raise\n"
            "    else:\n        a.b = 1\n    a.b = 1",
            id="failure that ends the function",
        ),
        pytest.param(
            "try:\n        return\n    finally:\n        a = g()\n        a.b = 1",
            id="copy in a finally",
        ),
        pytest.param(
            "match a:\n        case [a] if g(a):\n            a.b = 1",
            id="captured under the same name",
        ),
        pytest.param("import a.b\n    a.b.c = 1", id="import"),
        pytest.param("a.flags.writeable = False", id="locked array"),
        pytest.param("[setattr(b, 'c', 1) for b in g()]", id="comprehension variable"),
        pytest.param("while g():\n        a = h()\n        a.b = 1", id="in a loop"),
        pytest.param("for b in g():\n        b.c = 1", id="loop variable"),
        pytest.param("with g() as b:\n        b.c = 1", id="context manager"),
        pytest.param("def b(): ...\n    b.c = 1", id="own function"),
        pytest.param("class B: ...\n    B.c = 1", id="own class"),
        pytest.param("try: ...\n    except E as b:\n        b.c = 1", id="exception"),
        pytest.param(
            "match a:\n        case [b, *c]:\n            b.d = c[0] = 1",
            id="match on a sequence",
        ),
        pytest.param(
            "match a:\n        case {'b': 1, **c}:\n            c['d'] = 1",
            id="match on a mapping",
        ),
        pytest.param("a.__signature__ = 1", id="metadata"),
        pytest.param("setattr(a, '__name__', 1)", id="metadata by setattr"),
        pytest.param("g(a).b = 1", id="result of a call"),
        pytest.param("a.b", id="reading only"),
        pytest.param("setattr(*a)", id="setattr with unknown arguments"),
        pytest.param("a.b(1)", id="another method"),
        pytest.param(
            "b = a\n    b = copy(a)\n    b.c = 1",
            id="copy after a second name",
        ),
        pytest.param(
            "b = a.copy()\n    c = b\n    c['d'] = 1",
            id="second name of an own object",
        ),
        pytest.param(
            "b = a\n    b += 1",
            id="number under a second name",
        ),
        pytest.param(
            "b: B\n    b = copy(a)\n    b.c = 1",
            id="bare annotation before a copy",
        ),
        pytest.param(
            "b = copy(a)\n    b: B\n    b.c = 1",
            id="bare annotation after a copy",
        ),
        pytest.param(
            "if g():\n        b = a\n        return b\n    else:\n        b = h()\n"
            "    b.c = 1",
            id="second name on a path that ends",
        ),
        pytest.param(
            "for c in g():\n        b = a\n        b = copy(b)\n        b.d = 1",
            id="copy in each round of a loop",
        ),
        pytest.param(
            "try:\n        b = a\n    finally:\n        b = g()\n    b.c = 1",
            id="copy in a finally after a second name",
        ),
    ],
)
def test_function_may_change_what_it_created(report: Report, body: str):
    assert report(immutability, f"def f(a):\n    {body}") == []


def test_constructor_may_use_a_second_name_for_its_object(report: Report):
    source = "class A:\n    def __init__(self):\n        a = self\n        a.b = 1"
    assert report(immutability, source) == []


def test_keyword_arguments_belong_to_the_function(report: Report):
    source = "def f(**kwargs: int):\n    kwargs['a'] = 1"
    assert report(immutability, source) == []


_HELPER = "    def _fill(self):\n        self.x = 1\n"
_BUILDS = "    def __init__(self):\n        self._fill()\n"


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("class A:\n" + _BUILDS + _HELPER, id="one constructor"),
        pytest.param(
            "class A:\n"
            + _BUILDS
            + "    def __setstate__(self, state):\n        self._fill()\n"
            + _HELPER,
            id="two constructors",
        ),
        pytest.param(
            "class A:\n    def __init__(self):\n        self._start()\n"
            "    def _start(self):\n        self._fill()\n" + _HELPER,
            id="through another helper",
        ),
        pytest.param(
            "class A:\n" + _BUILDS + "    def _fill(self):\n"
            "        self.x = 1\n        self._fill()",
            id="calls itself",
        ),
        pytest.param(
            "class A:\n" + _BUILDS + _HELPER + "class B:\n" + _BUILDS + _HELPER,
            id="same name in two classes",
        ),
    ],
)
def test_helper_of_constructors_may_change_its_object(report: Report, source: str):
    assert report(immutability, source) == []


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("class A:\n" + _HELPER, id="never called"),
        pytest.param(
            "class A:\n    def __init__(self):\n        self.fill()\n"
            "    def fill(self):\n        self.x = 1",
            id="public",
        ),
        *(
            pytest.param("class A:\n" + _BUILDS + _HELPER + more, id=name)
            for name, more in {
                "called by another method": (
                    "    def solve(self):\n        self._fill()"
                ),
                "not called but passed on": (
                    "    def solve(self):\n        return self._fill"
                ),
                "called on another object": (
                    "    def solve(self, other):\n        other._fill()"
                ),
                "called by a function": "def solve(a):\n    a._fill()",
                "called by a subclass": (
                    "class B(A):\n    def solve(self):\n        self._fill()"
                ),
                "second name": "    fill = _fill",
                "called by an unused method that calls itself": (
                    "    def _loop(self):\n        self._loop()\n        self._fill()"
                ),
                "same name in a class that uses it later": (
                    "class B:\n    def solve(self):\n        self._fill()\n" + _HELPER
                ),
            }.items()
        ),
        *(
            pytest.param(
                f"class A:\n    def __init__(self):\n{body}\n" + _HELPER, id=name
            )
            for name, body in {
                "called by a lambda": "        run(lambda: self._fill())",
                "called by a nested function": (
                    "        def later():\n            self._fill()\n        run(later)"
                ),
            }.items()
        ),
    ],
)
def test_other_method_must_not_change_its_object(report: Report, source: str):
    assert report(immutability, source) == ["IMM007"]


def test_helpers_that_only_call_each_other_are_no_construction(report: Report):
    source = (
        "class A:\n"
        "    def _a(self):\n        self.x = 1\n        self._b()\n"
        "    def _b(self):\n        self.y = 1\n        self._a()"
    )
    assert report(immutability, source) == ["IMM007", "IMM007"]


@pytest.mark.parametrize("parameters", ["self, memo", "self, memo, /"])
def test_deep_copy_may_fill_its_memo(report: Report, parameters: str):
    source = f"class A:\n    def __deepcopy__({parameters}):\n        memo[1] = self"
    assert report(immutability, source) == []


def test_constructor_may_write_to_its_dictionary(report: Report):
    source = "class A:\n    def __init__(self):\n        self.__dict__['a'] = 1"
    assert report(immutability, source) == []


def test_changes_at_module_level_are_configuration(report: Report):
    assert report(immutability, "import plotly.io as pio\npio.a.b = 1") == []


def test_nonlocal_is_refused(report: Report):
    source = "def f():\n    a = 1\n    def g():\n        nonlocal a\n        a = 2"
    assert report(immutability, source) == ["IMM009"]


def test_quoted_text_that_is_no_type_is_ignored(report: Report):
    assert report(immutability, "def f() -> 'a list of': ...") == []
