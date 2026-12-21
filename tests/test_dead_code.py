from pathlib import Path

import dead_code
import pytest

CONFIG = """[tool.dead-code]
consumers = ["src"]
internal = ["src/_project/"]
public = ["src/project/"]
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project whose one internal function is called by its public one."""
    for name, text in {
        "pyproject.toml": CONFIG,
        "src/_project/core.py": "def compute():\n    return 1\n",
        "src/project/api.py": (
            "from _project.core import compute\n\ndef solve():\n    return compute()\n"
        ),
        "tests/test_api.py": (
            "from project.api import solve\n\n\ndef test_solve():\n    solve()\n"
        ),
    }.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.usefixtures("project")
def test_main_accepts_code_that_is_used():
    assert dead_code.main() == 0


def test_main_refuses_internal_function_that_only_tests_call(project: Path):
    core = project / "src/_project/core.py"
    core.write_text(core.read_text() + "\n\ndef leftover():\n    return 2\n")
    (project / "tests/test_core.py").write_text(
        "from _project.core import leftover\n\n\ndef test_leftover():\n    leftover()\n"
    )
    assert dead_code.main() == 1
