"""Find where the functions of a module change objects.

The analysis stays inside one function and goes by names: an object that the function
binds to a name itself counts as its own, also if that is a second name for a parameter
or an element of one.
"""

import ast
from collections.abc import Iterator
from dataclasses import dataclass

CONSTRUCTORS = frozenset({"__init__", "__new__", "__post_init__", "__setstate__"})


@dataclass(frozen=True)
class Function:
    """A function with what it takes to judge its assignments."""

    node: ast.FunctionDef | ast.AsyncFunctionDef
    instance: str | None
    """The name of the object whose method this is, or is nested in, if any."""
    is_constructor: bool


@dataclass(frozen=True)
class Change:
    """One statement or call that changes an object the function did not create."""

    line: int
    target: str
    on_instance: bool
    """Whether a method changes its own object."""


def functions(tree: ast.Module) -> Iterator[Function]:
    """Yield every function in `tree`, the nested ones included."""
    pending: list[tuple[ast.AST, bool, str | None]] = [(tree, False, None)]
    while pending:
        node, is_class_body, instance = pending.pop()
        if isinstance(node, ast.ClassDef):
            is_class_body, instance = True, None
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if is_class_body:
                instance = _first_parameter(node)
            is_constructor = is_class_body and node.name in CONSTRUCTORS
            yield Function(node, instance, is_constructor=is_constructor)
            is_class_body = False
        pending += [
            (child, is_class_body, instance) for child in ast.iter_child_nodes(node)
        ]


def own_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """Yield what `node` contains, without the inside of functions and classes.

    A bare annotation such as `self.x: int` is left out, since it assigns nothing.
    """
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.AnnAssign) and child.value is None:
            continue
        yield child
        if not isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            yield from own_nodes(child)


def changes(function: Function) -> Iterator[Change]:
    """Yield the changes that `function` makes to objects it did not create.

    What a constructor does to the object it builds is left out, and so is metadata such
    as `__signature__`, which Python keeps in attributes with such names.
    """
    nodes = tuple(own_nodes(function.node))
    own = _bound_names(nodes)
    for node in nodes:
        for target in _changed(node, function):
            root = _root(target)
            if root is None or root in own:
                continue
            on_instance = root == function.instance
            if not (on_instance and function.is_constructor):
                yield Change(node.lineno, ast.unparse(target), on_instance)


def attribute_call(
    node: ast.AST, function: Function
) -> tuple[ast.expr, ast.expr, ast.expr | None] | None:
    """Return object, name and value of a call that sets or deletes an attribute."""
    if not isinstance(node, ast.Call):
        return None
    arguments = list(node.args)
    if isinstance(node.func, ast.Attribute):
        if node.func.attr not in {"__setattr__", "__delattr__"}:
            return None
        n_expected = 3 if node.func.attr == "__setattr__" else 2
        if ast.unparse(node.func.value) == "super()":
            arguments.insert(0, ast.Name(function.instance or ""))
        elif len(arguments) < n_expected:
            arguments.insert(0, node.func.value)
    elif ast.unparse(node.func) not in {"setattr", "delattr"}:
        return None
    match arguments:
        case [target, name]:
            return target, name, None
        case [target, name, value]:
            return target, name, value
    return None


def _changed(node: ast.AST, function: Function) -> Iterator[ast.expr]:
    """Yield the object that `node` itself changes, if any."""
    if isinstance(node, ast.Attribute | ast.Subscript):
        is_metadata = isinstance(node, ast.Attribute) and is_dunder(node.attr)
        if not isinstance(node.ctx, ast.Load) and not is_metadata:
            yield node.value
    elif (call := attribute_call(node, function)) is not None:
        target, name, _ = call
        if not (isinstance(name, ast.Constant) and is_dunder(str(name.value))):
            yield target


def _bound_names(nodes: tuple[ast.AST, ...]) -> frozenset[str]:
    """Return the names that the statements `nodes` bind in their own function.

    `x += 1` does not count: it changes a mutable `x` in place.
    """
    augmented = {id(node.target) for node in nodes if isinstance(node, ast.AugAssign)}
    bound: set[str] = set()
    elsewhere: set[str] = set()
    for node in nodes:
        match node:
            case ast.Name(id=name, ctx=ast.Store()) if id(node) not in augmented:
                bound.add(name)
            case ast.Global(names=names) | ast.Nonlocal(names=names):
                elsewhere.update(names)
            case ast.FunctionDef(name=name) | ast.ClassDef(name=name):
                bound.add(name)
            case ast.MatchAs(name=str(name)) | ast.MatchStar(name=str(name)):
                bound.add(name)
            case ast.ExceptHandler(name=str(name)) | ast.MatchMapping(rest=str(name)):
                bound.add(name)
    return frozenset(bound - elsewhere)


def _root(node: ast.expr) -> str | None:
    """Return the name at the start of `a.b[c].d`, None if it starts otherwise."""
    while isinstance(node, ast.Attribute | ast.Subscript):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _first_parameter(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    """Return the name a method gives to its object, None for a static method."""
    if any(ast.unparse(item) == "staticmethod" for item in node.decorator_list):
        return None
    parameters = [*node.args.posonlyargs, *node.args.args]
    return parameters[0].arg if parameters else None


def is_dunder(name: str) -> bool:
    return name.startswith("__") and name.endswith("__")
