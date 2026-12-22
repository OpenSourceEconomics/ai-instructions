#!/usr/bin/env python3
"""Normalize notebook cell `source` and stream output `text` to arrays of lines.

Jupyter's schema allows either a single string or an array of lines, and editing
tools regularly emit the single-string form. It round-trips to an array as soon as
any standard tool touches the file, and until then the whole cell shows up as one
changed line in a diff — unreviewable. This rewrites the single-string form in
place and exits non-zero when it changed anything, the way a formatter hook does.
"""

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

type JsonObject = dict[str, Any]  # noqa: IMM001, PAN002 - what `json` reads and writes


def _with_lines(part: JsonObject, key: str) -> JsonObject:
    """Return `part` with a single string under `key` split into lines."""
    if not isinstance(part.get(key), str):
        return part
    return {**part, key: part[key].splitlines(keepends=True)}


def _with_each(
    part: JsonObject, key: str, change: Callable[[JsonObject], JsonObject]
) -> JsonObject:
    """Return `part` with `change` applied to every element of the list under `key`."""
    return {**part, key: [change(item) for item in part[key]]} if key in part else part


def _normalized_output(output: JsonObject) -> JsonObject:
    return _with_lines(output, "text")


def _normalized_cell(cell: JsonObject) -> JsonObject:
    return _with_each(_with_lines(cell, "source"), "outputs", _normalized_output)


def main(paths: tuple[str, ...]) -> int:
    """Normalize every notebook in `paths`; return 1 if any file was rewritten."""
    failed = False
    for name in paths:
        path = Path(name)
        try:
            notebook = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            print(f"{path}: could not parse as JSON: {error}")
            failed = True
            continue
        normalized = _with_each(notebook, "cells", _normalized_cell)
        if normalized != notebook:
            path.write_text(
                json.dumps(normalized, indent=1, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            print(f"{path}: rewrote single-string cell source/text as line arrays")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(tuple(sys.argv[1:])))
