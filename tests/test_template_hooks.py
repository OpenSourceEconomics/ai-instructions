"""The hooks of the template's `.pre-commit-config.yaml`, which projects copy."""

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[1]
CASES = yaml.safe_load((ROOT / "tests/template_hooks.yml").read_text(encoding="utf-8"))


def _local_hooks(config: str) -> dict[str, dict]:
    """The hooks under `repo: local`, by id."""
    return {
        hook["id"]: hook
        for repo in yaml.safe_load(config)["repos"]
        if repo["repo"] == "local"
        for hook in repo["hooks"]
    }


def _template() -> str:
    """The template's full configuration, as a project copies it."""
    text = (ROOT / "boilerplate/README.md").read_text(encoding="utf-8")
    section = text.split("\n## .pre-commit-config.yaml\n")[1]
    return re.findall(r"```yaml\n(.*?)```", section, flags=re.DOTALL)[0]


HOOKS = _local_hooks(_template())
REGEX_HOOKS = {name for name, hook in HOOKS.items() if hook["language"] == "pygrep"}
SCRIPTS = {
    name: re.search(r"\.ai-instructions/(\S+)", hook["entry"])[1]
    for name, hook in HOOKS.items()
    if ".ai-instructions/" in hook["entry"]
}


def _run(tmp_path: Path, name: str, line: str) -> int:
    """The exit status of `prek run <name>` in a project with `line` in a module."""
    config = {"repos": [{"repo": "local", "hooks": [HOOKS[name]]}]}
    (tmp_path / ".pre-commit-config.yaml").write_text(
        yaml.safe_dump(config, allow_unicode=True), encoding="utf-8"
    )
    (tmp_path / "module.py").write_text(f"{line}\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)  # noqa: S607
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)  # noqa: S607
    done = subprocess.run(  # noqa: S603
        ["prek", "run", name, "--all-files"],  # noqa: S607
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )
    assert name in done.stdout or HOOKS[name]["name"] in done.stdout, done.stderr
    return done.returncode


def _cases(kind: str) -> list[tuple[str, str]]:
    return [(name, line) for name, lines in CASES.items() for line in lines[kind]]


@pytest.mark.parametrize(("name", "line"), _cases("refused"))
def test_regex_hook_refuses(tmp_path: Path, name: str, line: str):
    assert _run(tmp_path, name, line) == 1


@pytest.mark.parametrize(("name", "line"), _cases("accepted"))
def test_regex_hook_accepts(tmp_path: Path, name: str, line: str):
    assert _run(tmp_path, name, line) == 0


def test_every_regex_hook_has_cases():
    assert set(CASES) == REGEX_HOOKS


@pytest.mark.parametrize("name", sorted(REGEX_HOOKS))
def test_this_repository_runs_the_same_regex_as_the_template(name: str):
    own = _local_hooks((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    assert own[name]["entry"] == HOOKS[name]["entry"]


@pytest.mark.parametrize("script", SCRIPTS.values(), ids=SCRIPTS)
def test_script_named_in_the_template_exists(script: str):
    assert (ROOT / script).is_file()


@pytest.mark.parametrize(
    "name", [name for name in SCRIPTS if HOOKS[name]["language"] == "script"]
)
def test_script_that_is_started_directly_is_executable(name: str):
    assert os.access(ROOT / SCRIPTS[name], os.X_OK)
