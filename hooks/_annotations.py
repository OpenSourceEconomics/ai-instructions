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


TYPED_DICT = frozenset({"typing.TypedDict", "typing_extensions.TypedDict"})


@dataclass(frozen=True)
class Annotation:
    """One annotated position."""

    node: ast.expr
    """The annotation."""
    kind: str
    """`parameter`, `return`, `attribute`, `module variable`, `local variable`,
    `type alias`, `type parameter`, `class base`, `cast` or `TypedDict field`."""
    function: ast.FunctionDef | ast.AsyncFunctionDef | None = None
    """The function whose parameter or return this is."""
    old_alias: ast.Assign | ast.AnnAssign | None = None
    """The statement, if this defines a type alias without the `type` keyword."""
    takes_input: bool = False
    """Whether users of the module fill this position: a parameter of a public function
    or method, a constructor field of a public dataclass, or a public type alias."""


@dataclass(frozen=True)
class _Scope:
    """Where a statement stands."""

    kind: str
    """The kind of a variable that is annotated here."""
    is_public: bool
    """Whether no name on the way here starts with an underscore."""
    is_dataclass: bool = False


def annotations(tree: ast.Module, imports: dict[str, str]) -> Iterator[Annotation]:
    """Yield every annotation in `tree`."""
    typed_dicts = _typed_dicts(tree, imports)
    module = _Scope("module variable", is_public=True)
    pending: list[tuple[ast.AST, _Scope]] = [(tree, module)]
    while pending:
        node, scope = pending.pop()
        yield from _annotations_of(node, scope, imports)
        if isinstance(node, _FUNCTIONS):
            scope = _Scope("local variable", is_public=False)
        elif isinstance(node, ast.ClassDef):
            scope = _Scope(
                "TypedDict field" if node.name in typed_dicts else "attribute",
                is_public=scope.is_public and _is_public(node.name),
                is_dataclass=any(
                    _decorator_name(decorator).endswith("dataclass")
                    for decorator in node.decorator_list
                ),
            )
        pending += [(child, scope) for child in ast.iter_child_nodes(node)]


def _annotations_of(
    node: ast.AST, scope: _Scope, imports: dict[str, str]
) -> Iterator[Annotation]:
    """Yield the annotations of `node` itself, not of what it contains."""
    match node:
        case ast.FunctionDef() | ast.AsyncFunctionDef():
            yield from _signature(node, scope)
        case ast.ClassDef():
            types = (ast.Name, ast.Attribute, ast.Subscript)
            bases = (base for base in node.bases if isinstance(base, types))
            yield from (Annotation(base, "class base") for base in bases)
        case ast.AnnAssign():
            yield _variable(node, scope)
        case ast.Assign() if scope.kind == "module variable" and _is_alias(node):
            is_public = _is_public(ast.unparse(node.targets[0]))
            yield Annotation(
                node.value, "type alias", old_alias=node, takes_input=is_public
            )
        case ast.TypeAlias():
            is_public = scope.is_public and _is_public(node.name.id)
            yield Annotation(node.value, "type alias", takes_input=is_public)
        case ast.TypeVar() | ast.ParamSpec() | ast.TypeVarTuple():
            parts = (getattr(node, "bound", None), node.default_value)
            yield from (Annotation(part, "type parameter") for part in parts if part)
        case ast.Call():
            yield from _call(node, imports)


def _variable(node: ast.AnnAssign, scope: _Scope) -> Annotation:
    """Return the annotation of an annotated variable, attribute or alias."""
    head = full_name(node.annotation, {}).rpartition(".")[2]
    if head == "TypeAlias" and node.value is not None:
        is_public = scope.is_public and _is_public(ast.unparse(node.target))
        return Annotation(
            node.value, "type alias", old_alias=node, takes_input=is_public
        )
    is_constructor_field = (
        scope.is_public
        and scope.is_dataclass
        and not (
            isinstance(node.value, ast.Call)
            and any(
                keyword.arg == "init" and ast.unparse(keyword.value) == "False"
                for keyword in node.value.keywords
            )
        )
    )
    is_attribute = isinstance(node.target, ast.Attribute)
    return Annotation(
        node.annotation,
        "attribute" if is_attribute else scope.kind,
        takes_input=is_constructor_field,
    )


def _typed_dicts(tree: ast.Module, imports: dict[str, str]) -> frozenset[str]:
    """Return the names of the classes in `tree` that are a `TypedDict`."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            bases = {full_name(base, imports) for base in node.bases}
            if bases & (TYPED_DICT | {f"builtins.{name}" for name in names}):
                names.add(node.name)
    return frozenset(names)


def _decorator_name(node: ast.expr) -> str:
    """Return the name of a decorator without its arguments."""
    return ast.unparse(node.func if isinstance(node, ast.Call) else node)


def _is_public(name: str) -> bool:
    is_dunder = name.startswith("__") and name.endswith("__")
    return is_dunder or not name.startswith("_")


def _call(node: ast.Call, imports: dict[str, str]) -> Iterator[Annotation]:
    """Yield the types that a call of `cast`, `TypeVar` or `NewType` names."""
    function = full_name(node.func, imports)
    if function in {"typing.cast", "typing_extensions.cast"} and node.args:
        yield Annotation(node.args[0], "cast")
    elif function in {"typing.TypeVar", "typing_extensions.TypeVar"}:
        for part in node.args[1:]:
            yield Annotation(part, "type parameter")
        for keyword in node.keywords:
            if keyword.arg in {"bound", "default"}:
                yield Annotation(keyword.value, "type parameter")
    elif function in {"typing.NewType", "typing_extensions.NewType"}:
        yield from (Annotation(part, "type alias") for part in node.args[1:])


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


def _signature(
    node: ast.FunctionDef | ast.AsyncFunctionDef, scope: _Scope
) -> Iterator[Annotation]:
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
            yield Annotation(
                argument.annotation,
                "parameter",
                function=node,
                takes_input=scope.is_public and _is_public(node.name),
            )
    if node.returns is not None:
        yield Annotation(node.returns, "return", function=node)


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


def named_types(
    node: ast.expr, imports: dict[str, str], *, opaque: frozenset[str] = frozenset()
) -> Iterator[tuple[int, str]]:
    """Yield the line and full name of every type that `node` names.

    The arguments of the types in `opaque`, such as `Callable`, are left out.
    """
    if isinstance(node, ast.Name | ast.Attribute):
        yield node.lineno, full_name(node, imports)
    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            inner = ast.parse(node.value.strip(), mode="eval").body
        except SyntaxError:
            return  # a jaxtyping shape such as "n_obs n_states"
        for _, name in named_types(inner, imports, opaque=opaque):
            yield node.lineno, name
    elif isinstance(node, ast.Subscript):
        yield from named_types(node.value, imports)
        head = full_name(node.value, imports).rpartition(".")[2]
        arguments = (
            node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        )
        if head in {"Literal", "type", "Type"} | opaque:
            return  # values, or a class rather than its instances
        for argument in arguments[:1] if head == "Annotated" else arguments:
            yield from named_types(argument, imports, opaque=opaque)
    else:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                yield from named_types(child, imports, opaque=opaque)


def full_name(node: ast.expr, imports: dict[str, str]) -> str:
    """Return the dotted name `node` spells, with its first part resolved."""
    if isinstance(node, ast.Attribute):
        return f"{full_name(node.value, imports)}.{node.attr}"
    if isinstance(node, ast.Name):
        return imports.get(node.id, f"builtins.{node.id}")
    return ""
