"""Settings, exemptions and output that the hooks on Python code share.

A hook reports codes such as `PAN001`. Its table in the project's `pyproject.toml` can
switch codes off, with the names and the meaning that ruff gives them:

    [tool.precise-annotations]
    ignore = [ "PAN003" ]
    per-file-ignores."src/project/old/*" = [ "PAN" ]

An entry is a code or the start of one. A pattern is matched against the whole path,
where `*` also matches `/`, and against the name of the file.

`# noqa: PAN001 - <reason>` exempts one line. On the first line of a statement without a
body, such as a type alias, it exempts the whole statement. An exemption that names a
code its line does not report is a finding itself, since ruff does not check the codes
of other tools.

The hooks refuse to run in a project whose `requires-python` allows Python below 3.12.
"""

import ast
import fnmatch
import functools
import io
import re
import tokenize
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

PYPROJECT = Path("pyproject.toml")
OLDEST_PYTHON = (3, 12)
"""The first version with the `type` statement."""
NOQA = re.compile(r"#\s*noqa:\s*(?P<codes>[A-Z]+\d+(?:[\s,]+[A-Z]+\d+)*)(?P<rest>.*)")

type Table = MappingProxyType[str, Any]  # noqa: PAN002 - TOML values of every type
"""A table of `pyproject.toml`."""


@dataclass(frozen=True)
class Finding:
    """One line that breaks a rule."""

    line: int
    code: str
    message: str


@dataclass(frozen=True)
class Hook:
    """What sets one hook apart from the others."""

    table: str
    """The name of its table under `tool` in `pyproject.toml`."""
    codes: tuple[str, ...]
    """The codes it reports."""
    outdated: str
    """The code for an exemption that exempts nothing."""
    find: Callable[[ast.Module, Path], Iterator[Finding]]
    """Returns the findings in the module at a path, before any exemption."""


@dataclass(frozen=True)
class Exemption:
    """One `# noqa` comment."""

    codes: frozenset[str]
    has_reason: bool


def run(paths: tuple[str, ...], hook: Hook, *, hint: str) -> int:
    """Print the findings in `paths`, then `hint`; return the exit status."""
    if (minimum_python() or OLDEST_PYTHON) < OLDEST_PYTHON:
        raise SystemExit(
            "`requires-python` in pyproject.toml must not allow Python < 3.12"
        )
    ignored = _ignored(hook)
    messages = []
    for path in map(Path, paths):
        try:
            found = check(path, hook)
        except (SyntaxError, UnicodeDecodeError) as error:
            messages.append(f"{path}: could not parse: {error}")
            continue
        messages += [
            f"{path}:{finding.line}: {finding.code} {finding.message}"
            for finding in found
            if not _is_ignored(path, finding.code, ignored)
        ]
    if messages:
        print(*messages, f"\n{len(messages)} finding(s). {hint}", sep="\n")
    return 1 if messages else 0


def check(path: Path, hook: Hook) -> tuple[Finding, ...]:
    """Return what `hook` finds in `path` and no comment exempts, in line order."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    exemptions = _exemptions(source)
    first_lines = _first_lines(tree)
    kept = []
    reported = set()
    for finding in hook.find(tree, path):
        lines = {finding.line, first_lines.get(finding.line, finding.line)}
        reported |= {(line, finding.code) for line in lines}
        if not any(
            finding.code in exemptions[line].codes and exemptions[line].has_reason
            for line in lines & exemptions.keys()
        ):
            kept.append(finding)
    family = hook.outdated.rstrip("0123456789")
    kept += [
        Finding(line, hook.outdated, f"`noqa` names {code}, not reported here")
        for line, exemption in exemptions.items()
        for code in sorted(exemption.codes)
        if code.startswith(family) and (line, code) not in reported
    ]
    return tuple(sorted(kept, key=lambda finding: (finding.line, finding.code)))


def settings(table: str) -> Table:
    """Return `[tool.<table>]` of the project, empty if there is none."""
    return MappingProxyType(_pyproject().get("tool", {}).get(table, {}))


def is_ignored(path: Path, code: str, hook: Hook) -> bool:
    """Whether the settings of `hook` switch `code` off for `path`."""
    return _is_ignored(path, code, _ignored(hook))


def minimum_python() -> tuple[int, int] | None:
    """Return the lower bound of `requires-python`, or None if it cannot be read."""
    bound = re.search(
        r"(?:>=|~=|==)\s*(\d+)\.(\d+)",
        _pyproject().get("project", {}).get("requires-python", ""),
    )
    return (int(bound[1]), int(bound[2])) if bound else None


def _pyproject() -> Table:
    if not PYPROJECT.is_file():
        return MappingProxyType({})
    return _parsed(PYPROJECT.read_text(encoding="utf-8"))


@functools.cache
def _parsed(toml: str) -> Table:
    """Parse `toml` once, however many annotations ask for a setting."""
    return MappingProxyType(tomllib.loads(toml))


def _first_lines(tree: ast.Module) -> MappingProxyType[int, int]:
    """Map each line of a statement without a body to the first line of it."""
    return MappingProxyType(
        {
            line: node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.stmt) and not hasattr(node, "body")
            for line in range(node.lineno, node.end_lineno + 1)
        }
    )


def _exemptions(source: str) -> MappingProxyType[int, Exemption]:
    """Return the `# noqa` comments that name codes, by line."""
    exemptions = {}
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and (noqa := NOQA.search(token.string)):
            exemptions[token.start[0]] = Exemption(
                codes=frozenset(re.findall(r"[A-Z]+\d+", noqa["codes"])),
                has_reason=re.match(r"\s+(?:--?|[\u2013\u2014])\s+\S", noqa["rest"])
                is not None,
            )
    return MappingProxyType(exemptions)


def _ignored(hook: Hook) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Return each pattern in the settings with the codes it switches off."""
    table = settings(hook.table)
    ignored = (
        ("*", tuple(table.get("ignore", ()))),
        *(
            (pattern, tuple(codes))
            for pattern, codes in table.get("per-file-ignores", {}).items()
        ),
    )
    for _, codes in ignored:
        for entry in codes:
            if not any(code.startswith(entry) for code in hook.codes):
                raise SystemExit(f"[tool.{hook.table}] ignores unknown code {entry!r}")
    return ignored


def _is_ignored(
    path: Path, code: str, ignored: tuple[tuple[str, tuple[str, ...]], ...]
) -> bool:
    return any(
        code.startswith(codes) and matches(path, pattern) for pattern, codes in ignored
    )


def matches(path: Path, pattern: str) -> bool:
    """Whether `pattern` from the settings means `path`."""
    return fnmatch.fnmatchcase(path.as_posix(), pattern) or fnmatch.fnmatchcase(
        path.name, pattern
    )
