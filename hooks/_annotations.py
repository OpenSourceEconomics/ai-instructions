"""Find the annotations of a module and the types they name.

Shared by the hooks on annotations. The analysis is syntactic: a name counts as the type
it is imported as at any level of the file, and a name that is not imported counts as
the builtin.
"""

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


@dataclass(frozen=True)
class Annotation:
    """One annotated position."""

    node: ast.expr
    """The annotation."""
    kind: str
    """`parameter`, `return`, `attribute`, `module variable`, `local variable`,
    `type alias`, `type parameter`, `class base` or `cast`."""
    function: str = ""
    """The function whose parameter or return this is."""
    old_alias: ast.Assign | ast.AnnAssign | None = None
    """The statement, if this defines a type alias without the `type` keyword."""


def annotations(tree: ast.Module, imports: dict[str, str]) -> Iterator[Annotation]:
    """Yield every annotation in `tree`."""
    pending: list[tuple[ast.AST, str]] = [(tree, "module variable")]
    while pending:
        node, scope = pending.pop()
        yield from _annotations_of(node, scope, imports)
        if isinstance(node, _FUNCTIONS):
            scope = "local variable"
        elif isinstance(node, ast.ClassDef):
            scope = "attribute"
        pending += [(child, scope) for child in ast.iter_child_nodes(node)]


def _annotations_of(
    node: ast.AST, scope: str, imports: dict[str, str]
) -> Iterator[Annotation]:
    """Yield the annotations of `node` itself, not of what it contains."""
    match node:
        case ast.FunctionDef() | ast.AsyncFunctionDef():
            yield from _signature(node)
        case ast.ClassDef():
            types = (ast.Name, ast.Attribute, ast.Subscript)
            bases = (base for base in node.bases if isinstance(base, types))
            yield from (Annotation(base, "class base") for base in bases)
        case ast.AnnAssign():
            yield _variable(node, scope)
        case ast.Assign() if scope == "module variable" and _is_alias(node):
            yield Annotation(node.value, "type alias", old_alias=node)
        case ast.TypeAlias():
            yield Annotation(node.value, "type alias")
        case ast.TypeVar() | ast.ParamSpec() | ast.TypeVarTuple():
            parts = (getattr(node, "bound", None), node.default_value)
            yield from (Annotation(part, "type parameter") for part in parts if part)
        case ast.Call():
            yield from _call(node, imports)


def _variable(node: ast.AnnAssign, scope: str) -> Annotation:
    """Return the annotation of an annotated variable, attribute or alias."""
    head = full_name(node.annotation, {}).rpartition(".")[2]
    if head == "TypeAlias" and node.value is not None:
        return Annotation(node.value, "type alias", old_alias=node)
    is_attribute = isinstance(node.target, ast.Attribute)
    return Annotation(node.annotation, "attribute" if is_attribute else scope)


def _call(node: ast.Call, imports: dict[str, str]) -> Iterator[Annotation]:
    """Yield the types that a call of `cast` or `TypeVar` names."""
    function = full_name(node.func, imports)
    if function in {"typing.cast", "typing_extensions.cast"} and node.args:
        yield Annotation(node.args[0], "cast")
    elif function in {"typing.TypeVar", "typing_extensions.TypeVar"}:
        for part in node.args[1:]:
            yield Annotation(part, "type parameter")
        for keyword in node.keywords:
            if keyword.arg in {"bound", "default"}:
                yield Annotation(keyword.value, "type parameter")


def _is_alias(node: ast.Assign) -> bool:
    """Whether a module-level assignment defines a type alias: `Name = dict[...]`."""
    target = node.targets[0]
    return (
        isinstance(target, ast.Name)
        and re.fullmatch(r"_*[A-Z]\w*[a-z]\w*", target.id) is not None
        and (
            isinstance(node.value, ast.Subscript)
            or (
                isinstance(node.value, ast.BinOp)
                and isinstance(node.value.op, ast.BitOr)
            )
        )
    )


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> Iterator[Annotation]:
    """Yield the annotations of a function's parameters and return."""
    arguments = node.args
    for argument in (
        *arguments.posonlyargs,
        *arguments.args,
        *arguments.kwonlyargs,
        arguments.vararg,
        arguments.kwarg,
    ):
        if argument is not None and argument.annotation is not None:
            yield Annotation(argument.annotation, "parameter", node.name)
    if node.returns is not None:
        yield Annotation(node.returns, "return", node.name)


def imported_names(tree: ast.Module) -> dict[str, str]:
    """Map each imported name to the full name of what it binds."""
    names = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = "." * node.level + (node.module or "")
            for alias in node.names:
                names[alias.asname or alias.name] = f"{module}.{alias.name}"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    names[alias.asname] = alias.name
                else:
                    top = alias.name.partition(".")[0]
                    names[top] = top
    return names


def named_types(node: ast.expr, imports: dict[str, str]) -> Iterator[tuple[int, str]]:
    """Yield the line and full name of every type that `node` names."""
    if isinstance(node, ast.Name | ast.Attribute):
        yield node.lineno, full_name(node, imports)
    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            inner = ast.parse(node.value.strip(), mode="eval").body
        except SyntaxError:
            return  # a jaxtyping shape such as "n_obs n_states"
        for _, name in named_types(inner, imports):
            yield node.lineno, name
    elif isinstance(node, ast.Subscript):
        yield from named_types(node.value, imports)
        head = full_name(node.value, imports).rpartition(".")[2]
        arguments = (
            node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        )
        if head in {"Literal", "type", "Type"}:
            return  # values, or a class rather than its instances
        for argument in arguments[:1] if head == "Annotated" else arguments:
            yield from named_types(argument, imports)
    else:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                yield from named_types(child, imports)


def full_name(node: ast.expr, imports: dict[str, str]) -> str:
    """Return the dotted name `node` spells, with its first part resolved."""
    if isinstance(node, ast.Attribute):
        return f"{full_name(node.value, imports)}.{node.attr}"
    if isinstance(node, ast.Name):
        return imports.get(node.id, f"builtins.{node.id}")
    return ""
