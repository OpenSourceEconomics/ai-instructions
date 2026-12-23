"""Find where the functions of a module change objects.

The analysis stays inside one function and goes by names: whatever the function binds to
a name itself counts as its own, also if that is an element of a parameter. A name for
what may be a foreign object is foreign, though, be it a second name as in `b = a` or
the same one as in `a = a.copy() if condition else a`. The local variables of an
enclosing function are not its own: a nested function that fills one keeps hidden state,
just as with `nonlocal`.
"""

import ast
import functools
from collections.abc import Generator, Iterator
from dataclasses import dataclass
from types import MappingProxyType

_COMPREHENSIONS = (ast.DictComp, ast.GeneratorExp, ast.ListComp, ast.SetComp)
CONSTRUCTORS = frozenset({"__init__", "__new__", "__post_init__", "__setstate__"})


@dataclass(frozen=True)
class Function:
    """A function with what it takes to judge its assignments."""

    node: ast.FunctionDef | ast.AsyncFunctionDef
    instance: str | None
    """The name of the object whose method this is, or is nested in, if any."""
    is_constructor: bool

    @functools.cached_property
    def elsewhere(self) -> frozenset[str]:
        """The names it assigns outside itself, by `global` or `nonlocal`."""
        return frozenset(
            name
            for node in own_nodes(self.node)
            if isinstance(node, ast.Global | ast.Nonlocal)
            for name in node.names
        )


@dataclass(frozen=True)
class Change:
    """One statement or call that changes an object the function did not create."""

    line: int
    target: str
    on_instance: bool
    """Whether a method changes its own object."""


def functions(tree: ast.Module) -> Iterator[Function]:
    """Yield every function in `tree`, the nested ones included."""
    constructors = _constructors(tree)
    pending: list[tuple[ast.AST, ast.ClassDef | None, str | None]] = [
        (tree, None, None)
    ]
    while pending:
        node, owner, instance = pending.pop()
        if isinstance(node, ast.ClassDef):
            owner, instance = node, None
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if owner is not None:
                instance = _first_parameter(node)
            is_constructor = owner is not None and node.name in constructors[owner]
            yield Function(node, instance, is_constructor=is_constructor)
            owner = None
        pending += [(child, owner, instance) for child in ast.iter_child_nodes(node)]


type _Callers = MappingProxyType[str, frozenset[str | None]]
"""The callers of each method of a class, None for a use that may run at any time."""


def _constructors(
    tree: ast.Module,
) -> MappingProxyType[ast.ClassDef, frozenset[str]]:
    """Return the methods of each class that run only while an object is built.

    Next to the constructors, these are the private methods that only they, or other
    such methods, call. Any other use of the name in the module rules a method out.
    """
    nodes = tuple(ast.walk(tree))
    callers = {}
    seen: set[ast.AST] = set()
    for owner in nodes:
        if isinstance(owner, ast.ClassDef):
            callers[owner], uses = _callers(owner)
            seen |= uses
    elsewhere = frozenset(
        node.attr
        for node in nodes
        if isinstance(node, ast.Attribute) and node not in seen
    )
    return MappingProxyType(
        {
            owner: _only_building(by_name, elsewhere)
            for owner, by_name in callers.items()
        }
    )


def _callers(owner: ast.ClassDef) -> tuple[_Callers, frozenset[ast.AST]]:
    """Return who calls each method of `owner` on its own object, and those uses.

    None stands for a use that may run at any time, such as a call in a lambda.
    """
    body = list(own_nodes(owner))
    methods = [
        node
        for node in body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    ]
    callers: dict[str, set[str | None]] = {method.name: set() for method in methods}
    uses: set[ast.AST] = set()
    for node in body:
        if isinstance(node, ast.Name):
            callers.get(node.id, set()).add(None)
    for method in methods:
        instance = _first_parameter(method)
        own = list(own_nodes(method))
        lambdas = [node for node in own if isinstance(node, ast.Lambda)]
        later = {inner for node in lambdas for inner in ast.walk(node)}
        called = {
            node.func
            for node in own
            if isinstance(node, ast.Call) and node not in later
        }
        for node in ast.walk(method):
            match node:
                case ast.Attribute(value=ast.Name(id=name), attr=attribute) if (
                    name == instance and attribute in callers
                ):
                    uses.add(node)
                    callers[attribute].add(method.name if node in called else None)
    frozen = {name: frozenset(by) for name, by in callers.items()}
    return MappingProxyType(frozen), frozenset(uses)


def _only_building(callers: _Callers, elsewhere: frozenset[str]) -> frozenset[str]:
    """Return the constructors and the private methods that run only within them.

    A method whose name is in `elsewhere` may be called from outside its class.
    """
    private = {
        name
        for name in callers.keys() - elsewhere
        if name.startswith("_") and not is_dunder(name)
    }
    while True:
        reached: set[str] = set(CONSTRUCTORS)
        while more := {n for n in private - reached if callers[n] & reached}:
            reached |= more
        kept = {name for name in private & reached if callers[name] <= reached}
        if kept == private:
            return CONSTRUCTORS | private
        private = kept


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
    own = _stored(*function.node.body) - _parameters(function.node)
    own |= _fresh(function.node)
    for line, target in _block(function.node.body, own, function):
        on_instance = _root(target) == function.instance
        if on_instance and function.is_constructor:
            if isinstance(_without_dict(target), ast.Name):
                continue
            on_instance = False
        yield Change(line, ast.unparse(target), on_instance)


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


type _Changes = Generator[tuple[int, ast.expr], None, frozenset[str] | None]
"""Yields line and object of each change; returns the names that are the function's own
afterwards, or None if execution never gets there."""


def _block(
    statements: list[ast.stmt],  # noqa: IMM001 - `ast` keeps statements in lists
    own: frozenset[str],
    function: Function,
) -> _Changes:
    """Yield the changes in `statements` to objects behind names not in `own`.

    The names are followed in the order of execution: a parameter becomes the function's
    own once it is bound to something else, on the paths on which that happens, and a
    local variable is foreign while it is a second name for a foreign object.
    """
    for statement in statements:
        after = yield from _statement(statement, own, function)
        if after is None:
            return None
        own = after
    return own


def _statement(node: ast.stmt, own: frozenset[str], function: Function) -> _Changes:
    match node:
        case ast.If():
            follow = _if
        case ast.For() | ast.AsyncFor() | ast.While():
            follow = _loop
        case ast.With() | ast.AsyncWith():
            follow = _with
        case ast.Try() | ast.TryStar():
            follow = _try
        case ast.Match():
            follow = _match
        case _:
            follow = _simple
    return (yield from follow(node, own, function))


def _simple(node: ast.stmt, own: frozenset[str], function: Function) -> _Changes:
    """Follow a statement without a body, or the definition of a function or class."""
    is_definition = isinstance(
        node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
    )
    if not is_definition and not _is_freezing(node):
        yield from _expression(node, own, function)
    if isinstance(node, ast.Return | ast.Raise | ast.Break | ast.Continue):
        return None
    if function.is_constructor and function.instance is not None:
        return (own | _stored(node)) - _foreign(node, own | {function.instance})
    return (own | _stored(node)) - _foreign(node, own)


def _foreign(node: ast.stmt, own: frozenset[str]) -> frozenset[str]:
    """Return the names that `node` binds to what may be an object not in `own`."""
    if not isinstance(node, ast.Assign | ast.AnnAssign) or node.value is None:
        return frozenset()
    if _possible_names(node.value) <= own:
        return frozenset()
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    return frozenset(target.id for target in targets if isinstance(target, ast.Name))


def _possible_names(value: ast.expr) -> frozenset[str]:
    """Return the names whose object `value` may be, such as `a` in `a or b.copy()`."""
    match value:
        case ast.Name(id=name):
            return frozenset({name})
        case ast.IfExp(body=body, orelse=orelse):
            parts = (body, orelse)
        case ast.BoolOp(values=values):
            parts = tuple(values)
        case ast.NamedExpr(value=inner):
            parts = (inner,)
        case _:
            parts = ()
    return frozenset().union(*map(_possible_names, parts))


def _if(node: ast.If, own: frozenset[str], function: Function) -> _Changes:
    yield from _expression(node.test, own, function)
    end = yield from _block(node.body, own, function)
    other_end = yield from _block(node.orelse, own, function)
    return _on_every_path(end, other_end)


def _with(
    node: ast.With | ast.AsyncWith, own: frozenset[str], function: Function
) -> _Changes:
    for item in node.items:
        yield from _expression(item, own, function)
    return (yield from _block(node.body, own | _stored(*node.items), function))


def _loop(
    node: ast.For | ast.AsyncFor | ast.While, own: frozenset[str], function: Function
) -> _Changes:
    """Follow a loop, whose body may not run at all."""
    in_body = own
    if isinstance(node, ast.While):
        yield from _expression(node.test, own, function)
    else:
        yield from _expression(node.iter, own, function)
        yield from _expression(node.target, own, function)
        in_body = own | _stored(node.target)
    end = yield from _block(node.body, in_body, function)
    after = own if end is None else own & end
    yield from _block(node.orelse, after, function)
    return after


def _try(
    node: ast.Try | ast.TryStar, own: frozenset[str], function: Function
) -> _Changes:
    """Follow a `try`; its handlers may start before anything in it happened."""
    end = yield from _block(node.body, own, function)
    before = own if end is None else own & end
    if end is not None:
        end = yield from _block(node.orelse, end, function)
    ends = [end]
    for handler in node.handlers:
        caught = before | ({handler.name} if handler.name else set())
        ends.append((yield from _block(handler.body, caught, function)))
    final = yield from _block(node.finalbody, before, function)
    end = _on_every_path(*ends)
    if final is None or end is None:
        return None
    return (end - (before - final)) | (final - before)


def _match(node: ast.Match, own: frozenset[str], function: Function) -> _Changes:
    """Follow a `match`, of which no case may apply."""
    yield from _expression(node.subject, own, function)
    ends = [own]
    for case in node.cases:
        in_case = own | _stored(case.pattern)
        if case.guard is not None:
            yield from _expression(case.guard, in_case, function)
        ends.append((yield from _block(case.body, in_case, function)))
    return _on_every_path(*ends)


def _on_every_path(*ends: frozenset[str] | None) -> frozenset[str] | None:
    """Return the names that are the function's own whichever path was taken."""
    reached = [end for end in ends if end is not None]
    return frozenset.intersection(*reached) if reached else None


def _expression(
    node: ast.AST, own: frozenset[str], function: Function
) -> Iterator[tuple[int, ast.expr]]:
    """Yield line and object of each change in a statement without a body."""
    if isinstance(node, ast.AnnAssign) and node.value is None:
        return
    if isinstance(node, _COMPREHENSIONS):
        own |= _stored(*(part.target for part in node.generators))
    for target in _changed(node, function):
        root = _root(target)
        if root is not None and (root not in own or root in function.elsewhere):
            yield node.lineno, target
    for child in ast.iter_child_nodes(node):
        yield from _expression(child, own, function)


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


def _is_freezing(node: ast.stmt) -> bool:
    """Whether `node` is `x.flags.writeable = False`, which only locks an array."""
    return (
        isinstance(node, ast.Assign)
        and ast.unparse(node.targets[0]).endswith(".flags.writeable")
        and ast.unparse(node.value) == "False"
    )


def _stored(*nodes: ast.AST) -> frozenset[str]:
    """Return the names that `nodes` bind in their own function.

    A comprehension has a scope of its own, `x += 1` changes a mutable `x` in place, and
    the bare annotation `x: int` binds nothing.
    """
    names: set[str] = set()
    pending = list(nodes)
    while pending:
        node = pending.pop()
        match node:
            case ast.FunctionDef() | ast.AsyncFunctionDef() | ast.ClassDef():
                names.add(node.name)
                continue
            case ast.comprehension() | ast.AnnAssign(value=None):
                continue
            case ast.AugAssign():
                pending.append(node.value)
                continue
            case ast.Name(id=name, ctx=ast.Store()):
                names.add(name)
            case ast.MatchAs(name=str(name)) | ast.MatchStar(name=str(name)):
                names.add(name)
            case ast.ExceptHandler(name=str(name)) | ast.MatchMapping(rest=str(name)):
                names.add(name)
            case ast.alias():
                names.add((node.asname or node.name).partition(".")[0])
        pending += ast.iter_child_nodes(node)
    return frozenset(names)


def _parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> frozenset[str]:
    return frozenset(
        part.arg for part in ast.walk(node.args) if isinstance(part, ast.arg)
    )


def _fresh(node: ast.FunctionDef | ast.AsyncFunctionDef) -> frozenset[str]:
    """Return the parameters that a function may change.

    Python builds the dictionary of `**kwargs` anew for each call, and the `memo` of
    `__deepcopy__` is there to be filled.
    """
    if node.name == "__deepcopy__":
        return frozenset(
            argument.arg for argument in [*node.args.posonlyargs, *node.args.args][1:]
        )
    return frozenset({node.args.kwarg.arg} if node.args.kwarg else ())


def _without_dict(node: ast.expr) -> ast.expr:
    """Return `x` for `x.__dict__`, whose items are the attributes of `x`."""
    is_dict = isinstance(node, ast.Attribute) and node.attr == "__dict__"
    return node.value if is_dict else node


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
