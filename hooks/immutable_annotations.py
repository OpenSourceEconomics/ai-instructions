#!/usr/bin/env python3
"""Refuse mutable containers in annotations that others rely on.

`IMM001` reports `dict`, `list`, `set` and the other mutable containers in the
annotation of a parameter, a return, a class or instance attribute, a module-level
variable, a type alias or the bound of a type parameter. Use `tuple`, `frozenset` and,
for mappings, what the oldest Python version the project supports offers:

- `frozendict`, a builtin from 3.15 on. `MappingProxyType` is then refused too: it is
  only a view, and whoever holds the underlying `dict` can still change it;
- `MappingProxyType` before that.

That version is the lower bound of `requires-python` in the project's `pyproject.toml`,
written as `>=3.14`, `~=3.14` or `==3.14.*`, also with a patch version or next to other
constraints (`>=3.12,<4`). Other valid forms, such as `>3.14` or `>=3`, are not read;
the hook then stops with an error.

Local variables may be mutable. Abstract types such as `Mapping` and `Sequence` pass,
since they offer no way to change the value.

Exempt a line with `# noqa: IMM001 - <reason>`.
"""

import functools
import re
import sys
import tomllib
from pathlib import Path

from _annotations import Annotation, Violation, report
from _annotations import find_violations as find

MUTABLE = frozenset(
    {
        "builtins.bytearray",
        "builtins.dict",
        "builtins.list",
        "builtins.set",
        "collections.ChainMap",
        "collections.Counter",
        "collections.OrderedDict",
        "collections.defaultdict",
        "collections.deque",
        "collections.abc.MutableMapping",
        "collections.abc.MutableSequence",
        "collections.abc.MutableSet",
        "typing.DefaultDict",
        "typing.Deque",
        "typing.Dict",
        "typing.List",
        "typing.MutableMapping",
        "typing.MutableSequence",
        "typing.MutableSet",
        "typing.OrderedDict",
        "typing.Set",
    }
)


PROXY = "types.MappingProxyType"
FROZENDICT_SINCE = (3, 15)
PYPROJECT = Path("pyproject.toml")


def find_violations(path: Path, *, has_frozendict: bool = True) -> list[Violation]:
    """Return the annotations in `path` that name a mutable container.

    `has_frozendict`: whether every supported Python version has `frozendict`, so that
    `MappingProxyType` is refused as well.
    """
    refused = MUTABLE | {PROXY} if has_frozendict else MUTABLE
    return find(path, functools.partial(_check, refused=refused))


def _check(
    annotation: Annotation, name: str, *, refused: frozenset[str]
) -> tuple[str, str] | None:
    if annotation.kind == "local variable" or name not in refused:
        return None
    short = name.rpartition(".")[2]
    return "IMM001", f"{annotation.kind} names a mutable container: `{short}`"


def _minimum_python(pyproject: Path) -> tuple[int, int] | None:
    """Return the lower bound of `requires-python`, or None if it cannot be read."""
    if not pyproject.is_file():
        return None
    project = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})
    bound = re.search(
        r"(?:>=|~=|==)\s*(\d+)\.(\d+)", project.get("requires-python", "")
    )
    return (int(bound[1]), int(bound[2])) if bound else None


def main(paths: list[str]) -> int:
    """Check every file in `paths`; return 1 if anything was found."""
    minimum = _minimum_python(PYPROJECT)
    if minimum is None:
        print(
            f"{PYPROJECT} needs a `requires-python` with a lower bound written as "
            "`>=3.14`, `~=3.14` or `==3.14.*`: it decides between `frozendict` (3.15 "
            "and later) and `MappingProxyType`."
        )
        return 1
    has_frozendict = minimum >= FROZENDICT_SINCE
    mapping = "frozendict" if has_frozendict else "MappingProxyType"
    return report(
        paths,
        functools.partial(find_violations, has_frozendict=has_frozendict),
        hint=f"Use `tuple`, `frozenset` or `{mapping}`, or end the line with "
        "`# noqa: IMM001 - <reason>`.",
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
