#!/usr/bin/env python3
"""Refuse mutable values where others rely on them, and changes to existing objects.

What the types promise:

- `IMM001`: a mutable container (`dict`, `list`, `set`, ...) or an abstract one that a
  mutable value satisfies (`Mapping`, `Sequence`, ...), in a parameter, a return, an
  attribute, a module variable, a type parameter or a type alias; and a class that is
  such a container (`TypedDict`, a subclass of `dict`). Use `tuple`, `frozenset` and,
  for mappings, `frozendict`, a builtin from Python 3.15 on. A project that supports
  older versions uses `MappingProxyType`; afterwards that is refused too, since whoever
  holds the underlying `dict` can still change it. `Iterable` passes as the type a
  generator returns;
- `IMM002`: a NumPy array that is stored: in an attribute, a module variable or the
  result of a cached function. Name a read-only type and use that:
  `type ReadOnlyArray = Annotated[NDArray[np.generic], Is[_is_read_only]]`. The hook
  knows a read-only type by `read_only` or `writeable` in its validator;
- `IMM003`: a pandas `DataFrame` or `Series` that is stored. pandas has no read-only
  version, so exempt the line or switch the code off;
- `IMM004`: a `@dataclass` without `frozen=True`.

Whether the values keep it:

- `IMM005`: a mutable value bound to a module variable, a class attribute, the default
  of a dataclass field (`default_factory=dict`) or an attribute of `self`;
- `IMM006`: a `cast` to `tuple`, `frozenset`, `frozendict` or `MappingProxyType`, which
  makes nothing immutable.

Whether anything changes later:

- `IMM007`: a method that changes its own object, other than `__init__`, `__new__`,
  `__post_init__` and `__setstate__`. A private method counts as part of these if the
  file calls it on `self` in one of them, or in another such method, and uses it nowhere
  else;
- `IMM008`: a function that changes an object it did not create: a parameter or a name
  from outside, by `x.a = ...`, `x[...] = ...`, `del`, `setattr` or
  `object.__setattr__`. A parameter becomes the function's own once it is bound to
  something else, such as a copy. A local variable of an enclosing function stays
  foreign, since filling it is hidden state, as with `nonlocal`. Locking an array by
  `x.flags.writeable = False` passes;
- `IMM009`: `nonlocal`. ruff's PLW0603 reports `global`.

- `IMM010`: a `# noqa` that names an `IMM` code its line does not report.

Local variables may be mutable, and so may the objects a function creates itself.

A project can name the files in which it takes input from its users:

    [tool.immutability]
    boundary = [ "src/project/api.py" ]

There, the parameters of public functions and methods, the constructor fields of public
dataclasses and public type aliases may name abstract containers, and such fields NumPy
arrays. Convert the input to an immutable value before passing it on.

Which mapping is right depends on the lower bound of `requires-python` in the project's
`pyproject.toml`, written as `>=3.14`, `~=3.14` or `==3.14.*`, also with a patch version
or next to other constraints (`>=3.12,<4`). Other valid forms, such as `>3.14` or `>=3`,
are not read; the hook then stops with an error.

The hook goes by names and sees one file at a time, except for type aliases. It reports
a container where its alias is defined, and an array or a pandas object where a value of
that type is stored, also if another file of the project defines the alias. Changing an
alias can thus lead to findings in files that did not change.

The hook misses an alias from outside the project or from `import *`, a `NewType` of an
array, a container renamed by `Table = dict`, a change through a name for a part of a
foreign object (`x = a.b`) or by a method such as `x.sort()`, an array stored without an
annotation, and changes at module level.

Exempt a line with `# noqa: IMM001 - <reason>`. Switch codes off with `ignore` and
`per-file-ignores` in `[tool.immutability]`, as for ruff.
"""

import ast
import functools
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from types import MappingProxyType

from _annotations import (
    TYPED_DICT,
    Annotation,
    Imports,
    annotations,
    full_name,
    imported_names,
    named_types,
    unquoted,
)
from _changes import (
    Function,
    attribute_call,
    changes,
    functions,
    is_dunder,
    own_nodes,
)
from _findings import (
    Finding,
    Hook,
    is_ignored,
    matches,
    minimum_python,
    run,
    settings,
)

MUTABLE = frozenset(
    {
        "builtins.bytearray",
        "builtins.dict",
        "builtins.list",
        "builtins.set",
        "collections.ChainMap",
        "collections.Counter",
        "collections.OrderedDict",
        "collections.UserDict",
        "collections.UserList",
        "collections.defaultdict",
        "collections.deque",
        "collections.abc.MutableMapping",
        "collections.abc.MutableSequence",
        "collections.abc.MutableSet",
        "typing.ChainMap",
        "typing.Counter",
        "typing.DefaultDict",
        "typing.Deque",
        "typing.Dict",
        "typing.List",
        "typing.MutableMapping",
        "typing.MutableSequence",
        "typing.MutableSet",
        "typing.OrderedDict",
        "typing.Set",
        "weakref.WeakKeyDictionary",
        "weakref.WeakSet",
        "weakref.WeakValueDictionary",
    }
)
ITERABLE = frozenset({"collections.abc.Iterable", "typing.Iterable"})
ABSTRACT = ITERABLE | {
    "collections.abc.Collection",
    "collections.abc.Mapping",
    "collections.abc.Sequence",
    "collections.abc.Set",
    "typing.AbstractSet",
    "typing.Collection",
    "typing.Mapping",
    "typing.Sequence",
}
PROXY = "types.MappingProxyType"
IMMUTABLE = frozenset(
    {
        PROXY,
        "builtins.frozendict",
        "builtins.frozenset",
        "builtins.tuple",
        "typing.FrozenSet",
        "typing.Tuple",
    }
)
STORED = MappingProxyType(
    {
        "numpy.ndarray": ("IMM002", "a writable NumPy array"),
        "numpy.typing.NDArray": ("IMM002", "a writable NumPy array"),
        "pandas.DataFrame": ("IMM003", "a pandas object"),
        "pandas.Series": ("IMM003", "a pandas object"),
    }
)
READ_ONLY = re.compile(r"read_only|writeable")
"""What the validator of a read-only type names."""
CACHES = frozenset(
    {"functools.cache", "functools.cached_property", "functools.lru_cache"}
)
FROZENDICT_SINCE = (3, 15)
CONVENTIONS = frozenset({"__all__", "__slots__"})
"""Names that Python reads as a list by convention."""

type Aliases = MappingProxyType[str, ast.expr]
"""What each name that a module binds at its top level stands for."""


def find(tree: ast.Module, path: Path) -> Iterator[Finding]:
    """Yield the findings in `tree`, before any exemption."""
    imports = imported_names(tree)
    boundary = settings(HOOK.table).get("boundary", ())
    takes_input = any(matches(path, pattern) for pattern in boundary)
    reports_types = not is_ignored(path, "IMM001", HOOK)
    already = set()
    for annotation in annotations(tree, imports):
        is_input = takes_input and annotation.takes_input
        for finding in _containers(annotation, imports, is_input=is_input):
            if reports_types:
                already.add(id(annotation.node))
            yield finding
        yield from _stored(annotation, imports, path, is_input=is_input)
        yield from _casts(annotation, imports)
    for node, value in _lasting_values(tree, imports):
        annotated = isinstance(node, ast.AnnAssign) and id(node.annotation) in already
        if not annotated and _is_mutable(value, imports):
            yield Finding(
                value.lineno, "IMM005", "a mutable value outlives its function"
            )
    yield from _unfrozen_dataclasses(tree, imports)
    yield from _changes(tree)


HOOK = Hook(
    table="immutability",
    codes=tuple(f"IMM{number:03}" for number in range(1, 11)),
    outdated="IMM010",
    find=find,
)


def _containers(
    annotation: Annotation, imports: Imports, *, is_input: bool
) -> Iterator[Finding]:
    function = annotation.function
    if annotation.kind in {"local variable", "cast", "TypedDict field"} or (
        # the copy protocol fixes the type of `memo`
        annotation.kind == "parameter" and function.name == "__deepcopy__"
    ):
        return
    names = list(named_types(annotation.node, imports))
    if annotation.kind == "class base":
        base = _outermost(annotation.node, imports)
        if base in MUTABLE | TYPED_DICT:
            message = f"the class is a mutable container: `{_short(base)}`"
            yield Finding(annotation.node.lineno, "IMM001", message)
        names = names[1:]
    elif annotation.kind == "return" and (
        _outermost(annotation.node, imports) in ITERABLE
    ):
        names = names[1:]
    has_frozendict = (minimum_python() or FROZENDICT_SINCE) >= FROZENDICT_SINCE
    for line, name in names:
        if name in MUTABLE or (name == PROXY and has_frozendict):
            what = "a mutable container"
        elif name in ABSTRACT and not is_input:
            what = "a container that may be mutable"
        else:
            continue
        message = f"{annotation.kind} names {what}: `{_short(name)}`"
        yield Finding(line, "IMM001", message)


def _stored(
    annotation: Annotation, imports: Imports, path: Path, *, is_input: bool
) -> Iterator[Finding]:
    function = annotation.function
    is_cached = annotation.kind == "return" and any(
        full_name(item.func if isinstance(item, ast.Call) else item, imports) in CACHES
        for item in function.decorator_list
    )
    if not is_cached and annotation.kind not in {"attribute", "module variable"}:
        return
    kind = "cached return" if is_cached else annotation.kind
    for line, name in named_types(annotation.node, imports, is_opaque=_holds_no_array):
        for meaning in dict.fromkeys(_meanings(name, path)):
            if meaning in STORED:
                code, what = STORED[meaning]
                source = "" if meaning == name else f" (`{_short(meaning)}`)"
                message = f"{kind} stores {what}: `{_short(name)}`{source}"
                if not (is_input and code == "IMM002"):
                    yield Finding(line, code, message)


def _meanings(
    name: str, path: Path, seen: frozenset[tuple[str, Path]] = frozenset()
) -> Iterator[str]:
    """Yield the types that `name` stands for in the file at `path`.

    That is `name` itself, unless the project defines it as an alias.
    """
    source, _, own_name = name.rpartition(".")
    file = path if source == "builtins" else _project_file(name, path)
    if file is None or (name, path) in seen:
        yield name
        return
    seen |= {(name, path)}
    imports, aliases = _definitions(file.read_text(encoding="utf-8"))
    if own_name in aliases:
        value = aliases[own_name]
        for _, inner in named_types(value, imports, is_opaque=_holds_no_array):
            yield from _meanings(inner, file, seen)
    elif own_name in imports:
        yield from _meanings(imports[own_name], file, seen)
    else:
        yield name


def _project_file(name: str, path: Path) -> Path | None:
    """Return the file of the project from which the file at `path` imports `name`."""
    *module, _ = name.lstrip(".").split(".")
    level = len(name) - len(name.lstrip("."))
    for folder in path.parents[level - 1 : level] if level else path.parents:
        target = folder / "/".join(module)
        for file in (Path(f"{target}.py"), target / "__init__.py"):
            if file.is_file():
                return file
    return None


@functools.cache
def _definitions(source: str) -> tuple[Imports, Aliases]:
    """Return what the names in a module stand for: the imported and its own."""
    tree = ast.parse(source)
    aliases = {}
    for node in own_nodes(tree):
        match node:
            case (
                ast.TypeAlias(name=ast.Name(id=name), value=value)
                | ast.Assign(targets=[ast.Name(id=name)], value=value)
                | ast.AnnAssign(target=ast.Name(id=name), value=value)
            ):
                aliases[name] = value
    return imported_names(tree), MappingProxyType(aliases)


def _holds_no_array(node: ast.Subscript) -> bool:
    """Whether the arguments of a type say nothing about writable arrays in it.

    They do not for a function, nor for `Annotated[NDArray[...], Is[_is_read_only]]`.
    """
    head = ast.unparse(node.value).rpartition(".")[2]
    return head == "Callable" or (
        head == "Annotated"
        and isinstance(node.slice, ast.Tuple)
        and any(READ_ONLY.search(ast.unparse(item)) for item in node.slice.elts[1:])
    )


def _casts(annotation: Annotation, imports: Imports) -> Iterator[Finding]:
    if annotation.kind != "cast":
        return
    claimed = [n for _, n in named_types(annotation.node, imports) if n in IMMUTABLE]
    if claimed:
        message = f"the cast names `{_short(claimed[0])}` but makes nothing immutable"
        yield Finding(annotation.node.lineno, "IMM006", message)


def _unfrozen_dataclasses(tree: ast.Module, imports: Imports) -> Iterator[Finding]:
    for node in ast.walk(tree):
        for item in getattr(node, "decorator_list", ()):
            is_call = isinstance(item, ast.Call)
            name = full_name(item.func if is_call else item, imports)
            is_frozen = is_call and any(
                keyword.arg == "frozen" and ast.unparse(keyword.value) == "True"
                for keyword in item.keywords
            )
            if name == "dataclasses.dataclass" and not is_frozen:
                yield Finding(item.lineno, "IMM004", "dataclass without `frozen=True`")


def _lasting_values(
    tree: ast.Module, imports: Imports
) -> Iterator[tuple[ast.stmt | ast.expr, ast.expr]]:
    """Yield the values that outlive a function, each with what binds it."""
    bodies = [
        tree,
        *(node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)),
    ]
    for body in bodies:
        for node in own_nodes(body):
            if isinstance(node, ast.Assign | ast.AnnAssign):
                targets = (
                    node.targets if isinstance(node, ast.Assign) else [node.target]
                )
                if not {ast.unparse(target) for target in targets} <= CONVENTIONS:
                    yield node, _field_default(node.value, imports)
    for function in functions(tree):
        for node in own_nodes(function.node):
            yield from _instance_values(node, function)


def _instance_values(
    node: ast.AST, function: Function
) -> Iterator[tuple[ast.stmt | ast.expr, ast.expr]]:
    """Yield the value that `node` binds to an attribute of the method's object."""
    if isinstance(node, ast.Assign | ast.AnnAssign):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        attributes = (target for target in targets if isinstance(target, ast.Attribute))
        for target in attributes:
            if _is_instance(target.value, function) and not is_dunder(target.attr):
                yield node, node.value
    elif (call := attribute_call(node, function)) is not None:
        target, name, value = call
        is_metadata = isinstance(name, ast.Constant) and is_dunder(str(name.value))
        if value is not None and _is_instance(target, function) and not is_metadata:
            yield node, value


def _is_instance(node: ast.expr, function: Function) -> bool:
    return isinstance(node, ast.Name) and node.id == function.instance


def _field_default(value: ast.expr, imports: Imports) -> ast.expr:
    """Return the default that a dataclass `field(...)` sets, else `value` itself."""
    if isinstance(value, ast.Call) and (
        full_name(value.func, imports) == "dataclasses.field"
    ):
        for keyword in value.keywords:
            if keyword.arg == "default":
                return keyword.value
            if keyword.arg == "default_factory":
                if isinstance(keyword.value, ast.Lambda):
                    return keyword.value.body
                return ast.copy_location(
                    ast.Call(func=keyword.value, args=[], keywords=[]), keyword.value
                )
    return value


def _is_mutable(node: ast.expr, imports: Imports) -> bool:
    """Whether `node` builds a mutable container, as far as its form tells."""
    match node:
        case ast.Dict() | ast.List() | ast.Set():
            return True
        case ast.DictComp() | ast.ListComp() | ast.SetComp():
            return True
        case ast.Call(func=function):
            return _outermost(function, imports) in MUTABLE
        case ast.BinOp(left=left, op=operator, right=right):
            # `frozendict | dict` is a `frozendict`: the left side decides
            is_repeated = isinstance(operator, ast.Mult) and _is_mutable(right, imports)
            return _is_mutable(left, imports) or is_repeated
        case ast.IfExp(body=body, orelse=orelse):
            return _is_mutable(body, imports) or _is_mutable(orelse, imports)
    return False


def _changes(tree: ast.Module) -> Iterator[Finding]:
    for function in functions(tree):
        for change in changes(function):
            if change.on_instance:
                message = f"`{function.node.name}` changes its own object"
                yield Finding(change.line, "IMM007", message)
            else:
                message = f"`{change.target}` was not created by this function"
                yield Finding(change.line, "IMM008", message)
        for node in own_nodes(function.node):
            if isinstance(node, ast.Nonlocal):
                message = "`nonlocal` changes a variable of another function"
                yield Finding(node.lineno, "IMM009", message)


def _outermost(node: ast.expr, imports: Imports) -> str:
    """Return the full name of a type without its arguments."""
    node = unquoted(node)
    return full_name(node.value if isinstance(node, ast.Subscript) else node, imports)


def _short(name: str) -> str:
    return name.rpartition(".")[2]


def main(paths: tuple[str, ...]) -> int:
    """Check every file in `paths`; return 1 if anything was found."""
    minimum = minimum_python()
    if minimum is None:
        print(
            "pyproject.toml needs a `requires-python` with a lower bound written as "
            "`>=3.14`, `~=3.14` or `==3.14.*`: it decides between `frozendict` (3.15 "
            "and later) and `MappingProxyType`."
        )
        return 1
    mapping = "frozendict" if minimum >= FROZENDICT_SINCE else "MappingProxyType"
    return run(
        paths,
        HOOK,
        hint=f"Use `tuple`, `frozenset` or `{mapping}` and return new objects, or end "
        "the line with `# noqa: <code> - <reason>`.",
    )


if __name__ == "__main__":
    sys.exit(main(tuple(sys.argv[1:])))
