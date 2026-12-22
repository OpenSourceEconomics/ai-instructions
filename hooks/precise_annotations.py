#!/usr/bin/env python3
"""Refuse `object` and `Any` anywhere in an annotation.

- `PAN001`: `object`, except in a parameter whose type Python's data model fixes, such
  as `other` in `__eq__`;
- `PAN002`: `Any`.

Both are found at every depth (`dict[str, Any]`) and in every position: parameters,
returns, attributes, variables, type aliases and the bounds of type parameters. ruff's
ANN401 sees only a bare `Any` in a signature. For generics without arguments (`dict`
for `dict[str, int]`), turn on ty's `missing-type-argument`.

`object` is right for a function that accepts every value, but the hook cannot tell that
from `object` written for want of the real type, so it asks for a reason there as well.

Exempt a line with `# noqa: PAN001 - <reason>` for `object` and
`# noqa: PAN002 - <reason>` for `Any`. A bare `Any` in a signature needs
`# noqa: ANN401, PAN002 - <reason>` where ruff's ANN401 is on.
"""

import sys
from pathlib import Path

from _annotations import Annotation, Violation, report
from _annotations import find_violations as find

DATA_MODEL = frozenset(
    {
        "__contains__",
        "__eq__",
        "__ge__",
        "__gt__",
        "__le__",
        "__lt__",
        "__ne__",
        "__setattr__",
    }
)
CODES = {
    "builtins.object": "PAN001",
    "typing.Any": "PAN002",
    "typing_extensions.Any": "PAN002",
}


def find_violations(path: Path) -> list[Violation]:
    """Return the annotations in `path` that name `object` or `Any`."""
    return find(path, _check)


def _check(annotation: Annotation, name: str) -> tuple[str, str] | None:
    code = CODES.get(name)
    if code is None or (
        code == "PAN001"
        and annotation.kind == "parameter"
        and annotation.function in DATA_MODEL
    ):
        return None
    return code, f"{annotation.kind} names `{name.rpartition('.')[2]}`"


def main(paths: list[str]) -> int:
    """Check every file in `paths`; return 1 if anything was found."""
    return report(
        paths,
        find_violations,
        hint="Name the precise type, or end the line with `# noqa: <code> - <reason>` "
        "(`# noqa: ANN401, PAN002 - <reason>` for a bare `Any` in a signature).",
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
