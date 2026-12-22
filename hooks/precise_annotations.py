#!/usr/bin/env python3
"""Refuse annotations that say less than they could, or that break when evaluated.

- `PAN001`: `object`, except in a parameter whose type Python's data model fixes, such
  as `other` in `__eq__`;
- `PAN002`: `Any`;
- `PAN003`: a type alias not written as `type X = ...`, where every supported Python
  version has that statement (3.12 and later). ruff's UP040 sees only `X: TypeAlias`;
- `PAN004`: a jaxtyping shape that ruff's UP037 unquotes, or has unquoted already:
  `Float[Array, "n"]` becomes `Float[Array, n]`, which fails when it is evaluated
  (https://github.com/astral-sh/ruff/issues/12082). Start the shape with a space,
  `Float[Array, " n"]`, or name the type in a `type` statement;
- `PAN005`: a `# noqa` that names a `PAN` code its line does not report.

`object` and `Any` are found at every depth (`dict[str, Any]`) and in every position:
parameters, returns, attributes, variables, type aliases, type parameters, class bases
and the target of a `cast`. ruff's ANN401 sees only a bare `Any` in a signature. For
generics without arguments (`dict` for `dict[str, int]`), turn on ty's
`missing-type-argument`; it also covers the project's own generic classes, which can
make for many findings at first.

`object` is right for a function that accepts every value, but the hook cannot tell that
from `object` written for want of the real type, so it asks for a reason there as well.
With a validator, as in `Annotated[object, Is[...]]`, it passes.

Exempt a line with `# noqa: PAN001 - <reason>` for `object` and
`# noqa: PAN002 - <reason>` for `Any`. A bare `Any` in a signature needs
`# noqa: ANN401, PAN002 - <reason>` where ruff's ANN401 is on. Switch codes off with
`ignore` and `per-file-ignores` in `[tool.precise-annotations]`, as for ruff.
"""

import ast
import sys
from collections.abc import Iterator
from pathlib import Path

from _annotations import (
    Annotation,
    annotations,
    full_name,
    imported_names,
    named_types,
    unquoted,
)
from _findings import Finding, Hook, minimum_python, run

DATA_MODEL = frozenset(
    {
        "__contains__",
        "__deepcopy__",
        "__eq__",
        "__ge__",
        "__gt__",
        "__le__",
        "__lt__",
        "__ne__",
        "__setattr__",
    }
)
IMPRECISE = {
    "builtins.object": "PAN001",
    "typing.Any": "PAN002",
    "typing_extensions.Any": "PAN002",
}
ALIAS_STATEMENT_SINCE = (3, 12)
LAZY_ANNOTATIONS_SINCE = (3, 14)
"""From here on ruff takes quotes in annotations to be superfluous."""
UNQUOTED = frozenset(
    {
        "TypedDict field",
        "attribute",
        "local variable",
        "module variable",
        "parameter",
        "return",
    }
)
"""The positions in which ruff removes quotes."""


def find(tree: ast.Module, _path: Path) -> Iterator[Finding]:
    """Yield the findings in `tree`, before any exemption."""
    imports = imported_names(tree)
    known = {*imports, *_module_names(tree)}
    are_lazy = (
        imports.get("annotations") == "__future__.annotations"
        or (minimum_python() or LAZY_ANNOTATIONS_SINCE) >= LAZY_ANNOTATIONS_SINCE
    )
    has_statement = (minimum_python() or ALIAS_STATEMENT_SINCE) >= ALIAS_STATEMENT_SINCE
    for annotation in annotations(tree, imports):
        yield from _imprecise(annotation, imports)
        ruff_unquotes = are_lazy and annotation.kind in UNQUOTED
        for shape in _shapes(annotation, imports):
            text = ast.unparse(shape)
            if _is_unquoted(shape, known):
                message = f"jaxtyping shape lost its quotes: {text}"
                yield Finding(shape.lineno, "PAN004", message)
            elif ruff_unquotes and _reads_as_expression(shape):
                message = f"ruff unquotes the jaxtyping shape {text}"
                yield Finding(shape.lineno, "PAN004", message)
        if (alias := annotation.old_alias) is not None and has_statement:
            target = (
                alias.target if isinstance(alias, ast.AnnAssign) else alias.targets[0]
            )
            message = f"write the alias as `type {ast.unparse(target)} = ...`"
            yield Finding(alias.lineno, "PAN003", message)


HOOK = Hook(
    table="precise-annotations",
    codes=("PAN001", "PAN002", "PAN003", "PAN004", "PAN005"),
    outdated="PAN005",
    find=find,
)


def _imprecise(annotation: Annotation, imports: dict[str, str]) -> Iterator[Finding]:
    for line, name in named_types(annotation.node, imports):
        code = IMPRECISE.get(name)
        fixed_by_python = code == "PAN001" and (
            (
                annotation.kind == "parameter"
                and annotation.function is not None
                and annotation.function.name in DATA_MODEL
            )
            or (
                annotation.kind == "class base"
                and isinstance(annotation.node, ast.Name)
            )
        )
        if code is not None and not fixed_by_python:
            short = name.rpartition(".")[2]
            yield Finding(line, code, f"{annotation.kind} names `{short}`")


def _shapes(annotation: Annotation, imports: dict[str, str]) -> Iterator[ast.expr]:
    """Yield what stands where a jaxtyping type expects its shape."""
    for node in ast.walk(unquoted(annotation.node)):
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Tuple):
            name = full_name(node.value, imports)
            if name.startswith("jaxtyping.") and name != "jaxtyping.PyTree":
                yield from node.slice.elts[1:]


def _is_unquoted(shape: ast.expr, known: set[str]) -> bool:
    """Whether `shape` is what is left of a string, not a constant of the module."""
    if _is_text(shape):
        return False
    names = {node.id for node in ast.walk(shape) if isinstance(node, ast.Name)}
    return not names or not names <= known


def _reads_as_expression(shape: ast.expr) -> bool:
    """Whether ruff would unquote `shape`.

    It does so for whatever Python can parse, which a leading space prevents.
    """
    if not isinstance(shape, ast.Constant):
        return False
    try:
        ast.parse(shape.value, mode="eval")
    except SyntaxError:
        return False
    return True


def _is_text(node: ast.expr) -> bool:
    is_string = isinstance(node, ast.Constant) and isinstance(node.value, str)
    return is_string or isinstance(node, ast.JoinedStr)


def _module_names(tree: ast.Module) -> set[str]:
    """Return the names that assignments at module level bind."""
    return {
        node.id
        for statement in tree.body
        if isinstance(statement, ast.Assign | ast.AnnAssign)
        for node in ast.walk(statement)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    }


def main(paths: list[str]) -> int:
    """Check every file in `paths`; return 1 if anything was found."""
    return run(
        paths,
        HOOK,
        hint="Name the precise type, or end the line with `# noqa: <code> - <reason>` "
        "(`# noqa: ANN401, PAN002 - <reason>` for a bare `Any` in a signature).",
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
