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

Exempt a line with `# noqa: IMM001 - <reason>`; `IMM010` reports such a comment where
the line has no finding. Switch codes off with `ignore` and `per-file-ignores` in
`[tool.immutable-annotations]`, as for ruff.
"""

import ast
import sys
from collections.abc import Iterator

from _annotations import annotations, imported_names, named_types
from _findings import Finding, Hook, minimum_python, run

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


def find(tree: ast.Module) -> Iterator[Finding]:
    """Yield the findings in `tree`, before any exemption."""
    has_frozendict = (minimum_python() or FROZENDICT_SINCE) >= FROZENDICT_SINCE
    refused = MUTABLE | {PROXY} if has_frozendict else MUTABLE
    imports = imported_names(tree)
    for annotation in annotations(tree, imports):
        if annotation.kind in {"local variable", "class base", "cast"}:
            continue
        for line, name in named_types(annotation.node, imports):
            if name in refused:
                short = name.rpartition(".")[2]
                message = f"{annotation.kind} names a mutable container: `{short}`"
                yield Finding(line, "IMM001", message)


HOOK = Hook(
    table="immutable-annotations",
    codes=("IMM001", "IMM010"),
    outdated="IMM010",
    find=find,
)


def main(paths: list[str]) -> int:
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
        hint=f"Use `tuple`, `frozenset` or `{mapping}`, or end the line with "
        "`# noqa: IMM001 - <reason>`.",
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
