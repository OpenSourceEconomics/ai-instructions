# AI Coding Standards

Guidelines for AI agents, mostly derived from
[Effective Programming Practices for Economists](https://effective-programming-practices.vercel.app/).
These capture *deltas from a capable agent's defaults* — ecosystem-specific tool choices
and opinionated rules. Generic best practice a strong model already follows is omitted.

______________________________________________________________________

# Core Rules

## Type Hints

Type hints are **mandatory** in every function signature.

- Name the precise type: no `Any`, no `object`, no generic without its arguments
  (`dict[str, int]`, not `dict`). Where nothing narrower is true, such as `object` for a
  function that accepts every value, end the line with an exemption and its reason:
  - `object`: `# noqa: PAN001 - <reason>`
  - `Any` inside another type (`dict[str, Any]`): `# noqa: PAN002 - <reason>`
  - bare `Any` in a signature: `# noqa: ANN401, PAN002 - <reason>`, since ruff reports
    it too
- Write type aliases as `type X = ...`.
- Do NOT use `from __future__ import annotations` in Python 3.14+ projects — PEP 649
  deferred evaluation makes it unnecessary and changes runtime annotation semantics. For
  projects supporting < 3.14, use it for forward references.

## Immutability

No object changes after it is built: a function returns a new value, and its signature
says what it takes and gives. Only local variables, and objects a function creates
itself, may be mutable.

- `@dataclass(frozen=True)` for all config/state objects, with PEP 257 inline field
  docstrings (an `attr: int` line followed by its own `"""..."""` line).
- `tuple` / `frozendict` / `frozenset` in every signature, attribute and module
  variable. Not `list` / `dict` / `set`, and not `Mapping` / `Sequence` either, since a
  mutable value satisfies them. `frozendict` is a builtin from Python 3.15 on; in a
  project that supports older versions, use `MappingProxyType`.
- A function that takes input from users may accept `Mapping` or `Sequence`. List its
  file under `boundary` in `[tool.immutability]`, and convert the input to an immutable
  value before passing it on.
- Store NumPy arrays read-only (`modules/beartype.md`, "Read-only arrays"). pandas has
  no read-only objects, so storing one needs a reason.
- Create modified copies via `dataclasses.replace()` or `with_*` methods. Never change a
  parameter, `params.loc[...] = ...` included: copy it first.
- The `immutability` hook checks these rules. Where one cannot hold, end the line with
  `# noqa: IMM<number> - <reason>`.
- A project may switch rules off, in `[tool.immutability]` for this section and in
  `[tool.precise-annotations]` for the type hints above (`ignore`, `per-file-ignores`).
  Where a rule is off, follow the surrounding code: no conversions or copies just to
  satisfy it.
- `NewType` to distinguish same-typed domain values (`Period`, `Age`); `Enum` for
  categorical values instead of string-literal or boolean flags.

## File Paths & Numerics

- **Paths:** always `pathlib.Path`, never strings; join with the `/` operator; no
  hardcoded absolute paths outside the project.
- **Float comparison:** never `==`; use `np.isclose` / `math.isclose` with an explicit
  tolerance.
- **Random numbers:** `np.random.default_rng(seed=...)`; never the legacy
  `np.random.seed` / `np.random.rand` / `np.random.randn`.

______________________________________________________________________

# Evidence and Claims

A claim ships with its evidence or with its limit. State what was measured and what was
inferred, so a reader can see the edge of the evidence: "eight call expressions;
reachability per mode not traced" is a usable claim, the same sentence without its limit
is a guess. This covers numbers, counts, mechanisms, negative results and "that cannot
happen" alike.

The rest of this section lists the places where this toolchain hands back evidence that
looks complete and is not. They are facts about the tools, not reminders to be careful.

## Instrument traps

- **Truncated views.** `head`, `tail` and `grep -m` return output indistinguishable from
  the full thing. Quote a number from something complete by construction: a count, a
  summary line, an exit code, a checksum.
- **`grep -c` counts matching lines**, not occurrences. Use `grep -o … | wc -l` when two
  matches can share a line.
- **A complete predicate can still aim at a proxy.** `grep -o "s'"` over a paper counts
  the possessives too. Say what the pattern also matches and what it cannot match.
- **pytest exits 5 when it collects nothing**, and a filter or glob that selects nothing
  exits 0 elsewhere. On the command line `-m` replaces the configured marker expression
  instead of intersecting with it. Zero collected is not zero failures.
- **`--junitxml` is written when the run ends.** A run killed part-way leaves no report,
  and under `-q` only bare `F` markers. Use `-v` together with `--junitxml`: the report
  is the count for a run that finishes, the `-v` stream the record of one that does not.
- **A pipeline reports its last command's status.** `pytest … | tail` hands back
  `tail`'s status and a truncated log at once. When a status decides whether you commit,
  push or continue, capture that command's own status and branch on it.
- **zsh reserves `status`** as a read-only synonym for `$?`. Use `rc=$?`.
- **A trailing `[ "$rc" -eq 5 ] && echo …`** exits non-zero whenever the test is false,
  so a script ending on it fails on the healthy run. Use `if`, and exit on `rc`.
- **A ref name is not a pin.** State a baseline by commit hash, and check an assumed
  ancestry with `git merge-base --is-ancestor`.
- **Editable installs resolve silently to a sibling checkout.** Print `module.__file__`
  inside a run whose result depends on which installation was imported.
- **A negative result needs a positive control in the same run**: a seeded defect or a
  known-bad input the probe demonstrably catches. Assert in code that constructed inputs
  survived in the dtype that is used (`assert jnp.isfinite(x).all()`), since an operand
  that underflowed or was silently cast answers an easier question truthfully.

Where one of these can become an artefact that fires at the point of use, make it one: a
task default (`pixi run tests` carrying `-v --junitxml=…`), a hook, a guard in the
script. Give any gate an explicit override that leaves a reason in the transcript; a
gate without one gets disabled.

## Claims

- **An inherited figure is a citation with a date.** Name the commit, round or message
  it came from and confirm that is still its latest form, or mark it
  inherited-unverified. A stored baseline or calibration constant records the commit and
  the numerical precision it was produced under.
- **Say what a sweep holds fixed.** Varying one input usually moves several quantities;
  if you cannot say what it leaves unchanged, the sweep does not separate causes.
- **Two results corroborate only if they differ in what they hold fixed.** Re-running
  your own route, or two recollections of one run, is one measurement. Name the second
  route or call the claim single-route.
- **When you revise a claim, search the whole document for the old framing** and resolve
  placeholders such as "see below" or "TBD".
- **When you contradict someone who read the same code**, produce the observation on
  which the two accounts differ, or concede.

______________________________________________________________________

# Python Environment

## Python Version

Minimum Python version is **3.14** unless a project specifies otherwise. Use 3.14+
features freely, including:

- `except ValueError, TypeError:` without parentheses (PEP 758) — this is **not** Python
  2 syntax. It is valid when there is no `as` clause.

## Pixi Package Manager

Pixi is the required package and environment manager.

- Run everything through it: `pixi run python`, `pixi run pytest`, `pixi run pytask`.
- Add deps with `pixi add` (conda-forge) or `pixi add --pypi` (PyPI-only); commit
  `pixi.lock` for reproducibility.
- Never use `pip`, `conda`, or `uv` directly, never run bare `python script.py`, never
  use the `defaults` conda channel.

### Always re-lock before committing — and especially before pushing

**Whenever `pyproject.toml` changes in any way — a dependency added, removed, or
version-bumped, a git/URL pin updated, an environment or feature edited — run
`pixi lock` and commit the regenerated `pixi.lock` in the same commit.**

A stale `pixi.lock` passes locally but breaks CI, and the failure surfaces *only* after
you push:

- `pixi install --frozen` / `pixi list --frozen` (the locked CI jobs) fail outright.
- `pixi install` silently regenerates the lock and dirties the worktree, which blocks
  any task that refuses to run on a dirty tree (e.g. benchmarks).

The `pixi-lock-check` pre-push hook from the boilerplate (`pixi lock --check`) catches a
stale lock before it reaches CI; install it in every pixi project.

Migrating feature-level `system-requirements = { cuda = … }` to named platform variants
has several traps; see `modules/pixi-cuda.md` before touching it.

## Package Structure

Use `src` layout — package code under `src/<package>/`, tests in a top-level `tests/`.

______________________________________________________________________

# Code Quality

## Naming Conventions

Standard PEP 8 casing is assumed. Beyond it:

- Function names start with verb: `create_`, `calculate_`, `convert_`, `get_`
- Private functions: `_underscore` prefix
- Use `func`, not `fn`, when abbreviating "function" (e.g., `apply_func`)
- Avoid: abbreviations, single letters (`n`, `c`, `s`, `u` conflict with debugger),
  built-in names (`list`, `dict`, `type`)
- Avoid vague action nouns like "sweep", "pass", "handler" in identifiers, comments, and
  docstrings unless paired with a concrete qualifier (e.g., "annotation-stripping
  pass"). Prefer the verb form (`resolve_*`) or a specific noun (`resolver`,
  `validator`) that says what the thing actually does.

## Module Layout

Write "deep" modules: important public function(s) at the top, private helpers below.
Readers should see the API first without scrolling past implementation details. Code
structure should be self-evident from function names and ordering, so never add
decorative section-separator comments — the `no-section-separator-comments` pre-commit
hook rejects them.

## Docstrings

Use **Google convention** (`pydocstyle.convention = "google"`). Use **MyST** syntax (not
reStructuredText) for markup inside docstrings: `` `code` ``, `$math$`, markdown links.

- Imperative mood in summary lines ("Calculate utility", not "Calculates utility")
- Use inline field docstrings (PEP 257) for dataclass attributes (see Frozen Dataclasses
  example above)

## Docstring Style

Docstrings and inline comments describe the code's *current* state in user-facing terms.
The 9-month-without-PR-context reader is the audience: a docstring that survives that
test stays useful; one that rehearses the diff or the prior implementation rots
immediately.

This applies to **all** docstrings and comments — source and tests. For tests
specifically, see also the "Test docstrings — describe behavior, not history" subsection
in the Testing section.

### Describe state, not history

State what is true now. Don't reference prior designs, removed code, or what was
changed. Words like "earlier", "previously", "now", "formerly", "the old", "before the
fix" are red flags.

```python
class _CacheEntry:
    """One cached download.

    Holds the file's path and checksum, never its bytes, so the cache
    index stays small however large the files are.
    """
```

### No internal references, no model-specific magic numbers

**A comment may not name anything a reader cannot look up.** PR and issue numbers can be
looked up, so they are fine as pointers (`see pylcm #409`), as long as the comment makes
sense without opening them. Labels that exist only in a review or a conversation cannot.
Banned in comments, docstrings, and test names:

- **Audit and review finding labels** — `(E4, F7 guard)`, `the F1 bug`. `F7` resolves
  only to a conversation that is over.
- **Review round numbers** — `round-3 audit F2`.
- **Diff-relative vocabulary** — `pre-fix`, `the fix`, `no longer reads`.
- **Internal design-document filenames** — not in the repository, not a reference.

**Delete the label and see whether the sentence still teaches anything.** If not,
rewrite it to say why the invariant holds.

Magic numbers tied to a specific model size or hardware (`~2 MB at full size`,
`fits on a 16 GB device`) imply a fixed scale that's only true on whichever model/box
the comment was written against. State the qualitative dependency instead.

```python
# Frees each batch's buffers once the batch is written, so memory
# stays at one batch however many batches run.
```

The `no-internal-references` hook catches the review labels; unlabelled history stays a
review responsibility.

### Bulleted lists for enumerated cases

When describing a fixed set of cases (log levels, file formats, parameter types,
dispatch strategies), use one bullet per case rather than running prose. Bullets scan;
prose hides cases.

```python
# Output falls out of the verbosity setting:
# - `"quiet"` ⇒ errors only
# - `"normal"` ⇒ adds warnings
# - `"verbose"` ⇒ adds per-step timings
```

## Error Handling

Raise early, with the offending value named in the message. Factor validation into
`_fail_if_...` helpers.

## Testing

### Test-driven development

Write the test first and watch it fail before implementing new behavior or a bug fix.
The failing run is what shows the test can detect the defect: a test first seen green
may be passing for an unrelated reason.

1. **Red.** Write a test that asserts the desired behavior in user-facing terms and run
   it. Confirm it fails for the right reason: the missing behavior, not a typo, an
   import error, or a flaw in the test's own setup.
1. **Green.** Write the smallest amount of code that makes the test pass.
1. **Refactor.** Clean up while keeping the test green.

- **Bug fix**: reproduce the bug as a failing test before writing the fix.
- **Refactor without behavior change**: the existing tests are the spec. If you find a
  behavior gap, fill it with a new test before refactoring.
- **When the red run is expensive** (a long solve, a remote battery): get the red from
  the smallest reproducer that still exercises the defect, such as a coarser model or
  the single function. If no cheap reproducer exists, state in the report that the test
  was not seen red and why, instead of spending the run or claiming it.

### Test docstrings — describe behavior, not history

Test docstrings state what *should* be true, in user-facing terms. Pretend the reader
has never seen the PR. They should not need to.

```python
def test_parse_date_accepts_iso_week_format():
    """`parse_date("2024-W05-2")` returns 30 January 2024."""
```

Rule of thumb: **would the docstring still make sense in 9 months without the PR
context?** If not, rewrite it.

### Concrete-value assertions

Assert *what* the result is, not just that it didn't crash.

```python
np.testing.assert_allclose(result["balance"], expected_balance, atol=1e-6)
```

An assertion that only checks for no NaN or no exception passes whether the math is
right or not; it belongs in a CI smoke test, not in the unit tests for the feature.

### Mechanics

Name tests `test_<function>_<behavior>` in `test_<module>.py`, and keep **one assertion
per test** — parametrize rather than stacking assertions in one body.

## Type Checking

Use **ty** (not mypy, not pyright). ty runs as a pre-commit hook
([`astral-sh/ty-pre-commit`](https://github.com/astral-sh/ty-pre-commit)) — part of
`prek run --all-files` — resolving third-party imports from the pixi environment named
in `[tool.ty] environment.python`. Run `pixi install` once so that environment exists.

For pixi-managed projects, override the hook with `entry: ty check` and install
`ty==<version>` through `additional_dependencies`, matching the hook's `rev` exactly.
Update both pins together. The direct entry leaves environment selection to ty's
configuration; the `uv check` wrapper can select its own environment even with
`--no-project`. Keep the upstream whole-project checking behavior.

- Suppress with `# ty: ignore[rule-name]` (never `# type: ignore`); always name the
  rule.

## Verification After Changes

Run these checks after making code changes. Skip any that don't apply to the project.

1. **Lockfile**: If `pyproject.toml` changed, run `pixi lock` and stage the updated
   `pixi.lock`. Never commit or push a `pyproject.toml` change without re-locking — a
   stale lock breaks CI (see "Always re-lock before committing").
1. **Pre-commit (incl. type checking)**: Stage new files, then `prek run --all-files`
   (or `pixi run prek run --all-files`). This runs ruff, formatting, and the `ty` hook.
   Fix any failures.
1. **Tests**: `pixi run tests` (or the project's test task).
1. **Notebook diffs**: If `.ipynb` files changed
   1. verify the diff looks like clean cell-content changes, not JSON noise (cell
      metadata, execution counts, output blobs). If the diff is bloated, the notebook
      was not properly stripped — run nbstripout before committing
   1. Make sure notebook cells are properly formatted (each line in a cell is a new json
      line, not one cell=one line).
   1. Use actual UTF-8 characters everywhere — in markdown cells, Python strings, and
      f-strings. Never write unicode escape sequences; write the actual characters (`—`,
      `μ`) directly.
