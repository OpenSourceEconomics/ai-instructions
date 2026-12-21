#!/usr/bin/env python3
"""Refuse mutable containers in annotations that others rely on. Python 3.15+ only.

`IMM001` reports `dict`, `list`, `set`, `MappingProxyType` and the other mutable
containers in the annotation of a parameter, a return, a class or instance attribute,
a module-level variable, a type alias or the bound of a type parameter. Use `tuple`,
`frozenset` or `frozendict`. `MappingProxyType` is refused because it is only a view:
whoever holds the underlying `dict` can still change it.

Local variables may be mutable. Abstract types such as `Mapping` and `Sequence` pass,
since they offer no way to change the value.

`frozendict` is a builtin from Python 3.15 on, so the hook refuses to run on an older
version. Exempt a line with `# noqa: IMM001 - <reason>`.
"""

import sys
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
        "types.MappingProxyType",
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


def find_violations(path: Path) -> list[Violation]:
    """Return the annotations in `path` that name a mutable container."""
    return find(path, _check)


def _check(annotation: Annotation, name: str) -> tuple[str, str] | None:
    if annotation.kind == "local variable" or name not in MUTABLE:
        return None
    short = name.rpartition(".")[2]
    return "IMM001", f"{annotation.kind} names a mutable container: `{short}`"


def main(paths: list[str]) -> int:
    """Check every file in `paths`; return 1 if anything was found."""
    if sys.version_info < (3, 15):
        print("immutable-annotations needs Python 3.15 or newer, for `frozendict`.")
        return 1
    return report(
        paths,
        find_violations,
        hint="Use `tuple`, `frozenset` or `frozendict`, or end the line with "
        "`# noqa: IMM001 - <reason>`.",
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
