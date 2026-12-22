---
description: Compare project config against boilerplate templates and propose updates
allowed-tools: Read, Grep, Glob, Bash(pixi:*), Bash(git:*)
---

# Boilerplate Update

Compare this project's configuration files against the latest boilerplate templates and
propose targeted updates. Preserve all project-specific customizations.

**Always execute every step from scratch.** Do not skip steps based on prior conversation
context. Do not reuse answers from previous runs. Each invocation is independent.

## Steps

1. **Update .ai-instructions submodule.** Check if `.ai-instructions/` exists and is a
   git submodule. If not, add it as a submodule from
   `https://github.com/OpenSourceEconomics/ai-instructions` (always this URL, HTTPS —
   never ask the user for the path, this is the standing default):

   ```bash
   git submodule add https://github.com/OpenSourceEconomics/ai-instructions .ai-instructions
   ```

   If it exists, run a **single** bash command to gather all info at once:

   ```bash
   git submodule update --init .ai-instructions 2>/dev/null; \
   git -C .ai-instructions fetch --all 2>/dev/null; \
   git -C .ai-instructions remote prune origin 2>/dev/null; \
   echo "---CURRENT---"; \
   git -C .ai-instructions log --oneline -1; \
   echo "---BRANCH---"; \
   git -C .ai-instructions branch --show-current; \
   echo "---REMOTE-BRANCHES---"; \
   git -C .ai-instructions branch -r; \
   echo "---HAS-MODULES---"; \
   ls .ai-instructions/modules/ .ai-instructions/profiles/ 2>/dev/null || echo "MISSING"
   ```

   Then show the user the current branch/commit and all remote branches. If there is
   only **one** remote branch (typically `main`), skip the branch selection question and
   use it automatically. If there are 2-4 branches, use AskUserQuestion with
   single-select. If there are > 4 branches, list them as plain text and ask the user
   to type their choice (AskUserQuestion has a 4-option limit).

   After the branch is selected, switch to it if needed. **Always use `git -C`** to
   operate on the submodule — never `cd` into it:

   ```bash
   git -C .ai-instructions checkout <branch> && git -C .ai-instructions pull
   ```

   Then verify `.ai-instructions/modules/` and `.ai-instructions/profiles/` exist. If
   they don't, warn the user that the submodule may be on an old commit.

   **Submodule URL must use HTTPS.** Check the submodule URL in `.gitmodules`. If it
   uses SSH (`git@github.com:...`), flag it for replacement with HTTPS
   (`https://github.com/...`). SSH URLs fail on CI runners and ReadTheDocs which don't
   have SSH keys configured.

   Do not proceed until the submodule is confirmed ready with modules/ and profiles/.

2. **Interview: project tier.** First, check if `AGENTS.md` (or a legacy `CLAUDE.md`)
   already contains a `Project tier:` line or a `@.ai-instructions/profiles/` include
   line. If so, take the tier from there and skip this question — just confirm to the user what tier was detected.

   If no tier is stored, use AskUserQuestion with a single-select question. Options:

   - **A: Full** — Installable packages, complex research
   - **B: Standard** — Research with pytask, courses with notebooks
   - **C: Minimal** — Documentation, simple LaTeX projects, notes

   Do not guess. Do not proceed until the user answers. Do not combine this question
   with any other question.

3. **Interview: additional modules.** First, check if `AGENTS.md` already names
   modules, in a "Shared standards" table or in `@.ai-instructions/modules/` include
   lines. If so, show the user the currently named modules and ask if they want to change anything. If they're happy, skip
   ahead.

   If no modules are stored (or the user wants to change), read the tier profile to see
   which modules are already included. Then list ALL available modules from
   `.ai-instructions/modules/` as plain text, marking which ones the tier profile already
   includes. Ask the user to type which additional modules they want. Do NOT use
   AskUserQuestion for this — the option list is too long for its 4-option limit.

   Do not skip this step. Do not proceed until the user answers. Do not combine this
   question with any other question.

4. **Read the boilerplate templates.** Step 1 guarantees `.ai-instructions/` exists by
   now. Read `.ai-instructions/boilerplate/README.md` in full to understand the expected
   configuration for the determined tier.

5. **Read the project's current configuration.** Read these files:
   - `pyproject.toml`
   - `.pre-commit-config.yaml`
   - `.gitignore`
   - `.yamllint.yml` (if exists)
   - `AGENTS.md` (if exists)
   - `CLAUDE.md` (if exists)
   - `GEMINI.md` (if exists)
   - Any GitHub Actions workflow files in `.github/workflows/`

6. **Compare and report deviations.** For each file, compare against the tier-appropriate
   boilerplate template. Report:

   - **Hook version mismatches**: run `prek autoupdate` and diff
     `.pre-commit-config.yaml`; every `rev:` it moves is a mismatch. pre-commit.ci's
     autoupdate bumps `rev:` only, so re-sync every `additional_dependencies` pin
     tied to a rev (the ty pin below) in the same change. Report template hook
     versions that lag the autoupdated ones as a fix needed in `ai-instructions`.
   - **Tool version floors**: `pixi lock` keeps a locked version for as long as it
     satisfies the spec, so `"*"` or an old floor never upgrades. Check the locked
     versions, not just the specs, and raise the floor where an old one breaks:
     `prek >= 0.5.9` (older prek installs a uv that cannot build the ty hook); for
     Jupyter Book projects, `jupyter-book >= 2.1.7` and `mystmd >= 1.13.0` (the build
     fetches the newest MyST theme, and an older engine hangs on it, so Read the
     Docs kills the build).
   - **Missing hooks**: hooks in the template but not in the project
   - **Extra hooks**: hooks in the project but not in the template (note these, don't
     remove — they may be intentional)
   - **Incompatible hooks**: flag `forbid-submodules` for removal — projects use
     `.ai-instructions` as a git submodule
   - **Legacy section comments in pyproject.toml**: Remove decorative banner comments
     like `# ====... \n # Ruff configuration \n # ====...`. These add no value — the
     `[tool.ruff]` headers are self-documenting. Flag all such banners for removal.
   - **Ruff ignore rule descriptions**: Every rule code in `extend-ignore`,
     `per-file-ignores`, and `extend-per-file-ignores` (in ALL sections including
     `[tool.ruff.lint]` and any `[tool.pixi.feature.*.dependencies]`-adjacent overrides)
     must have a brief inline comment explaining what it does. Example:
     ```toml
     extend-ignore = [
       "COM812",  # Avoid conflicts with ruff-format
       "D100",    # TEMPORARY: Missing docstring in public module
       "EM101",   # Exception must not use a string literal
       "F722",    # https://docs.kidger.site/jaxtyping/faq/#flake8-or-ruff-are-throwing-an-error
     ]
     ```
     Flag any rule codes missing descriptions. For `TEMPORARY` suppressions, keep the
     `TEMPORARY:` prefix so they're easy to grep for.
   - **GitHub Actions schema validation**: If the project has `.github/workflows/`,
     ensure `.pre-commit-config.yaml` includes the `check-github-workflows` hook from
     `python-jsonschema/check-jsonschema`. Flag if missing.
   - **`pixi-lock-check` hook**: If the project uses pixi, ensure the `repo: local`
     `pixi-lock-check` hook is present, is on `stages: [pre-push]`, and is listed under
     `ci.skip` (pre-commit.ci has no pixi binary, so it would fail there). Whenever any
     hook uses `stages: [pre-push]`, the `pre-push-hooks-installed` hook must also be
     present — it is what turns "someone forgot `prek install -t pre-push`" from a silent
     no-op into a visible failure.
   - **Bibliography CI**: If the project tracks any `.bib` files, ensure
     `.github/workflows/bibliography.yml` exists per the template, and that the
     `CROSSREF_MAILTO` repository variable is set. Do not move this check into
     pre-commit: it needs network access, and DOIs decay after merge, which is why it
     also runs on a schedule.
   - **Notebook/path/separator hooks**: If the project has `.ipynb` files, ensure the
     `notebook-cell-source-format` local hook is present. For projects with Python code,
     check for `no-hardcoded-user-paths` and `no-section-separator-comments`. These fire
     heavily on older code — if a project has many pre-existing violations, propose an
     `exclude:` for the legacy paths rather than omitting the hook.
   - **`dead-code` hook**: For projects with Python code under `src/`, ensure the
     `dead-code` local hook (`.ai-instructions/hooks/dead_code.py`, vulture), its
     `[tool.dead-code]` table in `pyproject.toml`, its `ci.skip` entry, and the
     `run-ty` workflow step with `submodules: true` on checkout are present, and that
     `[tool.ty] src.exclude` lists `.ai-instructions` (ty otherwise fails to resolve
     the hook's `vulture` import). Choose
     `public` for a library's package and `internal` for code with no public API. If
     the project has no hook yet, run it once and report the violation count before
     proposing it; on a large first report, propose working the list down rather than
     a wholesale allowlist. If most reports are functions that a decorator registers
     or a loader collects (rules, DAG nodes, CLI commands), name those decorators in
     `registering-decorators` instead of writing allow entries.
   - **Annotation and immutability hooks**: For projects with Python code under `src/`, ensure the
     `precise-annotations` and `immutability` hooks, their `ci.skip` entries,
     their `run-ty` workflow steps, `lint.external = [ "IMM", "PAN" ]` in `[tool.ruff]`
     and ty's `missing-type-argument` rule are present. `immutability` needs a
     lower bound in `requires-python`. If a hook is new to the project, run it once and
     report the count per code before proposing it; on a large first report, propose
     switching off codes under `ignore` or `per-file-ignores` in
     `[tool.precise-annotations]` and `[tool.immutability]`, not leaving out the hook.
     For a library, propose the files with its user-facing functions as `boundary`.
     A leftover `immutable-annotations` hook is now called `immutability`.
   - **codespell**: ensure the hook and a `[tool.codespell]` section exist. Standard
     econ/numerics jargon is not flagged, so an over-long `ignore-words-list` is a smell;
     German-language projects legitimately need more entries.
   - **GitHub Actions file extensions**: Workflow files in `.github/workflows/` should
     use `.yml` (not `.yaml`), matching GitHub's own convention. Flag any `.yaml` files
     for renaming.
   - **Configuration gaps**: missing ruff rules, ty config, etc.
   - **Structural issues**: wrong build backend, missing hatch-vcs, etc.
   - **Pixi environment names**: should follow the standard set
     (`py3XX`, `numpy`, `jax`, `cpu`, `cuda`, `cuda12`, `cuda13`, `tests`, `docs`),
     combined like `py314-jax`, `tests-cuda13`. Flag non-standard
     names (e.g., `test-cpu` should be `tests-cpu`, `default` should be `py3XX`).
   - **nbstripout kernelspec**: Check if `pyproject.toml` has `jupyter-book` or `mystmd`
     as a dependency anywhere (including `[project.dependencies]`,
     `[tool.pixi.dependencies]`, `[tool.pixi.pypi-dependencies]`, and any
     `[tool.pixi.feature.*.dependencies]` or `[tool.pixi.feature.*.pypi-dependencies]`
     sections). If so, flag that `metadata.kernelspec` should NOT
     be in nbstripout's `--extra-keys`. If the project doesn't use JB2, ensure
     `metadata.kernelspec` IS being stripped.
   - **GitHub Actions versions**: For each `.github/workflows/*.yml`, check ALL versioned
     references: `uses: <action>@<version>` tags (e.g., `actions/checkout`,
     `prefix-dev/setup-pixi`, `codecov/codecov-action`, `actions/setup-python`,
     `pypa/gh-action-pypi-publish`) and pinned tool versions (e.g., `pixi-version:`).
     Resolve the latest versions as `.ai-instructions/boilerplate/README.md` describes
     under "To find the latest versions for GitHub Actions" (highest version, not newest
     release).

     **Never take a CI version from `boilerplate/README.md`.** Its workflow blocks are
     illustrative and are refreshed by different commits than the pre-commit hook versions,
     so the submodule can sit at `origin/main` while its CI block is weeks old. A project
     is frequently *ahead* of the template here, and copying the template's number would
     **downgrade** it. Compare project ↔ resolved-latest, never project ↔ template.
   - **`pixi-version:` must match the local pixi that writes `pixi.lock`.** This is a
     correctness check, not a currency check: the lock is generated by whatever pixi the
     developer runs, and CI then validates it with the pinned binary. If local is *newer*
     than the pin, CI is relying on an older pixi reading a newer lock — which often works
     (pixi is forward-tolerant), so it fails quietly or not at all until it doesn't. Run
     `pixi --version`, compare, and flag any gap. The reverse direction (CI newer than
     local) is safe, since pixi reads older lock formats. Pinning both to latest satisfies
     this and currency at once.
   - **Report back on the templates themselves.** This command only ever flags the
     *project*, so a stale template silently seeds every newly bootstrapped project at the
     same stale versions and nothing in the loop catches it. Once you have resolved the
     latest versions above, compare them against the workflow blocks in
     `boilerplate/README.md` too, and if those are behind, say so explicitly in the report
     as a fix needed in `ai-instructions` (not in the project). Same for hook versions in
     the template's `.pre-commit-config.yaml` examples.
   - **mdformat for mystmd projects**: If the project uses `mystmd` (detected via
     dependencies, see nbstripout check above) and has a `docs/` and/or `documents/`
     directory, the project needs **two** mdformat hooks under the same repo entry —
     one for GFM (root-level markdown) and one for MyST (docs). Do NOT replace the
     existing GFM hook; add a second hook alongside it. The expected config:
     ```yaml
     - repo: https://github.com/executablebooks/mdformat
       rev: 1.0.0
       hooks:
         - id: mdformat
           additional_dependencies:
             - mdformat-gfm
             - mdformat-gfm-alerts
             - mdformat-ruff
           args:
             - --wrap
             - "88"
           files: (AGENTS\.md|README\.md)
         - id: mdformat
           additional_dependencies:
             - mdformat-myst
             - mdformat-ruff
           args:
             - --wrap
             - "88"
           files: (docs/.|documents/.)
           exclude: (documents/presentation.md)
     ```
     The first hook uses `mdformat-gfm` for root-level files only (AGENTS.md,
     README.md). The second hook uses `mdformat-myst` for docs directories. These MUST
     be separate hooks because `mdformat-gfm` and `mdformat-myst` are incompatible
     parsers.
     Adjust the second hook's `files:` pattern to cover whichever of `docs/`/`documents/`
     exist. Only include the `exclude: (documents/presentation.md)` line if
     `documents/presentation.md` exists and is a Slidev presentation (look for
     `theme:`, `---` slide separators, or Slidev frontmatter). Flag if the project has
     only a single mdformat hook trying to cover both GFM and MyST files.
   - **TEMPORARY ruff ignores**: Grep for `TEMPORARY` in `extend-ignore` and
     `per-file-ignores`. For each, ask the user whether it is still needed.
   - **jaxtyping F722**: If the project uses `jaxtyping` (check dependencies), ensure
     `"F722"` is in `extend-ignore` with comment linking to the jaxtyping FAQ.
   - **jaxtyping version floor**: If the project uses `jaxtyping`, require
     `jaxtyping>=0.3.11` in `[project].dependencies`. Flag a lower floor or a missing
     one — below 0.3.10 the module-level sentinels do not survive a cloudpickle round
     trip, which breaks pickled DAG-built functions silently. Also flag any leftover
     git/fork override in `[tool.pixi.pypi-dependencies]` pointing at a `jaxtyping`
     branch: the fix is released, so the override must be removed.
   - **Pixi task names**: should follow the standard set
     (`tests`, `tests-with-cov`, `tests-jax`, `build-docs`, `view-docs`,
     `view-paper`, `view-pres`). Type checking is **not** a pixi task — ty runs as the
     `ty` pre-commit hook (`astral-sh/ty-pre-commit`), resolving imports from
     `[tool.ty] environment.python`. Flag non-standard names, a leftover `ty` /
     `type-checking` pixi task or environment, and a missing ty hook.
   - **ty hook entry for pixi projects**: Require `entry: ty check` and an exact
     `ty==<version>` in `additional_dependencies`, matching the hook `rev` without
     its `v` prefix. Update both pins together and remove `uv check` arguments such
     as `--no-project`. The wrapper can select the hook environment instead of the
     pixi environment. Preserve upstream whole-project checking; do not override
     `pass_filenames: false` or `always_run: true`.
   - **Legacy `CLAUDE.md` / `GEMINI.md` wrappers**: `AGENTS.md` is the only agent
     instruction file. Flag `CLAUDE.md`, `.claude/CLAUDE.md`, `CLAUDE.local.md` and
     `GEMINI.md` at the project root for removal, whether tracked or not
     (`CLAUDE.local.md` is usually gitignored). If any holds anything beyond
     `@AGENTS.md`, migrate that content into `AGENTS.md` before deleting it. Also
     check every directory above the project root: Claude Code reads `AGENTS.md`
     only when none of `CLAUDE.md`, `.claude/CLAUDE.md` or `CLAUDE.local.md` exists
     in the working directory or above it, so such a file in a parent directory
     (e.g. a workspace that holds several projects) silently stops the project's own
     `AGENTS.md` from loading. Flag such parent files too.
     Drop `CLAUDE\.md` from mdformat `files:` patterns once the file is gone.

7. **Generate or update AGENTS.md.** Generate or update the project's `AGENTS.md`.
   Structure:

   ```markdown
   @.ai-instructions/AGENTS.md

   # Project Name

   ## Shared standards

   Project tier: <tier>.

   <intro and table from the AGENTS.md section of `boilerplate/README.md`, with only the
   rows for the tier's modules and the extra modules>

   ## Overview

   <brief project description>

   ## Build & Test

   <pixi run commands for this project>

   ## Architecture

   <project-specific structure, key directories, conventions>
   ```

   If an AGENTS.md already exists, preserve existing project-specific content. Keep an
   existing table and any modules imported next to it; add a missing tier line or row.
   If the file imports a profile instead, propose replacing that import by the table.

8. **Propose changes.** Show each proposed change as a before/after diff. Group by file.
    For environment/task renames, also check and update:
    - `AGENTS.md` command references
    - `.github/workflows/` CI environment references
    - Any `Makefile` or scripts referencing old names

9. **Run prek.** After applying approved changes, run:

    ```bash
    pixi run prek run --all-files
    ```

    If any hooks fail on files that don't exist or don't apply to this project (e.g., a
    hook targeting `.md` files in a project with none), list those hooks and ask the user
    to confirm removal. Remove confirmed hooks from `.pre-commit-config.yaml`.

## Rules

- **Never overwrite** existing ruff exclusions, ty ignore rules, or per-file-ignores
  unless explicitly asked
- **Preserve project-specific ty suppressions**: When updating `[tool.ty]` rules, keep
  any rules set to `"ignore"` or `"warn"` — these are intentional project overrides
  (e.g., `rules.empty-body = "ignore"` for decorator patterns). Only replace the
  standard promoted-to-error rules from the boilerplate template
- **Never add pixi** if the project already uses `uv` — flag this and skip
- **Never remove** project-specific hooks (nbstripout, codespell, custom validators)
- **Preserve** custom pytest markers, filterwarnings, and test paths
- **Preserve** custom pixi environments and platform-specific tasks
- **Do not auto-apply changes** — present them for review, then apply only what the user
  approves
- **Update GitHub Actions** workflow references if task/environment names change
- **Migrate `CLAUDE.md` / `GEMINI.md` content** to `AGENTS.md` before removing the
  wrappers, so no project-specific instruction is lost
