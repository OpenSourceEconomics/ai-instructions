"""Find the annotations of a module and the types they name.

Shared by the annotation hooks. The analysis is syntactic: a name counts as the type
it is imported as at any level of the file, and a name that is not imported counts as
the builtin. The target type of a `cast` is not an annotation and is not checked.
"""

import ast
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


@dataclass(frozen=True)
class Annotation:
    """One annotated position."""

    node: ast.expr
    """The annotation."""
    kind: str
    """`parameter`, `return`, `attribute`, `module variable`, `local variable`,
    `type alias` or `type parameter`."""
    function: str = ""
    """The function whose parameter or return this is."""


@dataclass(frozen=True)
class Violation:
    """One annotation that names a refused type."""

    path: Path
    line: int
    code: str
    message: str

    def __str__(self) -> str:
        """Return the finding as one line of hook output."""
        return f"{self.path}:{self.line}: {self.code} {self.message}"


def find_violations(
    path: Path, check: Callable[[Annotation, str], tuple[str, str] | None]
) -> list[Violation]:
    """Return what `check` refuses in `path`.

    `check` gets an annotation and the full name of one type in it, such as
    `builtins.dict` or `typing.Any`, and returns a code and a message to refuse it.
    A line ending in `# noqa: <code> - <reason>` is exempt.
    """
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines()
    tree = ast.parse(source)
    imports = _imports(tree)
    violations = []
    for annotation in _annotations(tree):
        for line, name in _types(annotation.node, imports):
            refused = check(annotation, name)
            if refused is None:
                continue
            code, message = refused
            if not re.search(
                rf"#\s*noqa:[^#]*\b{code}\b[^#]*\s-\s+\S", lines[line - 1]
            ):
                violations.append(Violation(path, line, code, message))
    return sorted(violations, key=lambda violation: violation.line)


def report(
    paths: list[str], find: Callable[[Path], list[Violation]], *, hint: str
) -> int:
    """Print the findings in `paths`, then `hint`; return the exit status."""
    messages = []
    for path in map(Path, paths):
        try:
            messages += map(str, find(path))
        except (SyntaxError, UnicodeDecodeError) as error:
            messages.append(f"{path}: could not parse: {error}")
    if messages:
        print(*messages, f"\n{len(messages)} finding(s). {hint}", sep="\n")
    return 1 if messages else 0


def _annotations(tree: ast.Module) -> Iterator[Annotation]:
    """Yield every annotation in `tree`."""
    pending: list[tuple[ast.AST, str]] = [(tree, "module variable")]
    while pending:
        node, scope = pending.pop()
        if isinstance(node, _FUNCTIONS):
            yield from _signature(node)
            scope = "local variable"
        elif isinstance(node, ast.ClassDef):
            scope = "attribute"
        elif isinstance(node, ast.AnnAssign):
            head = _full_name(node.annotation, {}).rpartition(".")[2]
            if head == "TypeAlias" and node.value is not None:
                yield Annotation(node.value, "type alias")
            else:
                is_attribute = isinstance(node.target, ast.Attribute)
                kind = "attribute" if is_attribute else scope
                yield Annotation(node.annotation, kind)
        elif isinstance(node, ast.Assign) and scope == "module variable":
            if _is_alias(node):
                yield Annotation(node.value, "type alias")
        elif isinstance(node, ast.TypeAlias):
            yield Annotation(node.value, "type alias")
        elif isinstance(node, ast.TypeVar) and node.bound is not None:
            yield Annotation(node.bound, "type parameter")
        pending += [(child, scope) for child in ast.iter_child_nodes(node)]


def _is_alias(node: ast.Assign) -> bool:
    """Whether a module-level assignment defines a type alias: `Name = dict[...]`."""
    target = node.targets[0]
    return (
        isinstance(target, ast.Name)
        and re.fullmatch(r"_*[A-Z]\w*[a-z]\w*", target.id) is not None
        and isinstance(node.value, ast.Subscript | ast.BinOp)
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


def _imports(tree: ast.Module) -> dict[str, str]:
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


def _types(node: ast.expr, imports: dict[str, str]) -> Iterator[tuple[int, str]]:
    """Yield the line and full name of every type that `node` names."""
    if isinstance(node, ast.Name | ast.Attribute):
        yield node.lineno, _full_name(node, imports)
    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            inner = ast.parse(node.value.strip(), mode="eval").body
        except SyntaxError:
            return  # a jaxtyping shape such as "n_obs n_states"
        for _, name in _types(inner, imports):
            yield node.lineno, name
    elif isinstance(node, ast.Subscript):
        yield from _types(node.value, imports)
        head = _full_name(node.value, imports).rpartition(".")[2]
        arguments = (
            node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        )
        if head in {"Literal", "type", "Type"}:
            return  # values, or a class rather than its instances
        for argument in arguments[:1] if head == "Annotated" else arguments:
            yield from _types(argument, imports)
    else:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                yield from _types(child, imports)


def _full_name(node: ast.expr, imports: dict[str, str]) -> str:
    """Return the dotted name `node` spells, with its first part resolved."""
    if isinstance(node, ast.Attribute):
        return f"{_full_name(node.value, imports)}.{node.attr}"
    if isinstance(node, ast.Name):
        return imports.get(node.id, f"builtins.{node.id}")
    return ""
