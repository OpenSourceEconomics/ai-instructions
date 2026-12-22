"""What a project sees when it runs the dead-code hook."""

from collections.abc import Callable
from pathlib import Path

import dead_code
import pytest

CONFIG = """[tool.dead-code]
consumers = ["src"]
internal = ["src/_project/"]
public = ["src/project/"]
"""
ALLOW = """
[[tool.dead-code.allow]]
path = "src/_project/*.py"
name = "left*"
"""
REASON = 'reason = "Called by name from the command line."\n'
LEFTOVER = "\n\ndef leftover():\n    return 2\n"
CORE = "src/_project/core.py"
API = "src/project/api.py"
FILES = {
    "pyproject.toml": CONFIG,
    CORE: "def compute():\n    return 1\n",
    API: "from _project.core import compute\n\n\ndef solve():\n    return compute()\n",
    "tests/test_api.py": (
        "import pytest\nfrom project.api import solve\n\n\n"
        "@pytest.fixture\ndef case():\n    return 1\n\n\n"
        "def test_solve(case):\n    assert solve() == case\n"
    ),
}

type Run = Callable[..., tuple[int, str]]


@pytest.fixture
def run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Run:
    """Run the hook in a clean project to which `more` text is added, by file."""

    def _run(more: dict[str, str] | None = None) -> tuple[int, str]:
        for name in FILES | (more or {}):
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(FILES.get(name, "") + (more or {}).get(name, ""))
        monkeypatch.chdir(tmp_path)
        status = dead_code.main()
        return status, capsys.readouterr().out

    return _run


@pytest.mark.parametrize(
    "more",
    [
        pytest.param({}, id="everything is used"),
        pytest.param({API: LEFTOVER}, id="unused public function is the API"),
        pytest.param(
            {
                CORE: "\n\nclass Box:\n    size = 1\n\n    def __len__(self):\n"
                "        return 1\n\n\nBOX = Box()\n"
            },
            id="data-model method and class attribute",
        ),
        pytest.param(
            {
                "tests/test_core.py": "import pytest\n\n\ndef test_raises():\n"
                "    with pytest.raises(TypeError):\n\n        def broken():\n"
                "            return 1\n"
            },
            id="definition that is meant to fail",
        ),
        pytest.param(
            {
                "pyproject.toml": 'registering-decorators = ["@register"]\n',
                CORE: "\n\ndef register(func):\n    return func\n\n\n"
                "@register\ndef rule():\n    return 1\n",
            },
            id="function that a decorator registers",
        ),
        pytest.param(
            {"pyproject.toml": ALLOW + REASON, CORE: LEFTOVER},
            id="allowed with a reason",
        ),
    ],
)
def test_main_accepts(run: Run, more: dict[str, str]):
    assert run(more) == (0, "")


@pytest.mark.parametrize(
    ("more", "message"),
    [
        pytest.param(
            {CORE: LEFTOVER}, f"{CORE}:5: unused function 'leftover'\n", id="unused"
        ),
        pytest.param(
            {
                CORE: LEFTOVER,
                "tests/test_core.py": "from _project.core import leftover\n\n\n"
                "def test_leftover():\n    leftover()\n",
            },
            f"{CORE}:5: unused function 'leftover' (used only by tests)",
            id="used only by tests",
        ),
        pytest.param(
            {API: "\n\ndef _helper():\n    return 2\n"},
            f"{API}:8: unused function '_helper'",
            id="private function of the public package",
        ),
        pytest.param(
            {CORE: "\n\nclass Leftover:\n    pass\n"},
            f"{CORE}:5: unused class 'Leftover'",
            id="class",
        ),
        pytest.param(
            {"tests/test_api.py": "\n\ndef helper():\n    return 1\n"},
            "tests/test_api.py:14: unused function 'helper'",
            id="helper in the tests",
        ),
        pytest.param(
            {
                "tests/test_core.py": "import contextlib\n\n\ndef test_plain_with():\n"
                "    with contextlib.suppress(TypeError):\n\n        def unused():\n"
                "            return 1\n"
            },
            "unused function 'unused'",
            id="definition in another with block",
        ),
        pytest.param(
            {"pyproject.toml": ALLOW + REASON},
            "allow entry src/_project/*.py::left* matches nothing; remove it.",
            id="outdated allow entry",
        ),
    ],
)
def test_main_refuses_and_says_what(run: Run, more: dict[str, str], message: str):
    status, output = run(more)
    assert (status, message in output) == (1, True)


TWO_REPOSITORIES = {
    "pyproject.toml": """[tool.dead-code]
consumers = ["model/src", "post/src"]
internal = ["model/src", "post/src"]
tests = ["model/tests", "post/tests"]

[[tool.dead-code.allow]]
path = "*/task_*.py"
name = "task_*"
reason = "pytask collects these functions by name."
""",
    "model/src/model/core.py": "def solve():\n    return 1\n",
    "post/src/post/figures/task_plot.py": (
        "from model.core import solve\n\n\ndef task_plot():\n    solve()\n"
    ),
    "model/tests/test_core.py": "def test_solve():\n    pass\n",
    "post/tests/test_plot.py": "def test_plot():\n    pass\n",
}


@pytest.mark.parametrize(
    ("more", "expected"),
    [
        pytest.param({}, (0, ""), id="used by the other repository"),
        pytest.param(
            {
                "model/src/model/core.py": LEFTOVER,
                "post/tests/test_plot.py": "\n\ndef helper():\n    pass\n",
            },
            (
                1,
                (
                    "model/src/model/core.py:5: unused function 'leftover'\n"
                    "post/tests/test_plot.py:5: unused function 'helper'\n"
                ),
            ),
            id="unused in a package and in the second test directory",
        ),
    ],
)
def test_workspace_of_several_repositories(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    more: dict[str, str],
    expected: tuple[int, str],
):
    for name, text in TWO_REPOSITORIES.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + more.get(name, ""))
    monkeypatch.chdir(tmp_path)
    status = dead_code.main()
    assert (status, capsys.readouterr().out.partition("\n\n")[0]) == (
        expected[0],
        expected[1].rstrip("\n"),
    )


@pytest.mark.parametrize(
    ("more", "message"),
    [
        pytest.param({"pyproject.toml": ALLOW}, "has no reason", id="allow, no reason"),
        pytest.param({CORE: "\ndef broken(:\n"}, "could not read", id="syntax error"),
    ],
)
def test_main_stops_when_it_cannot_judge(run: Run, more: dict[str, str], message: str):
    with pytest.raises(SystemExit, match=message):
        run(more)


@pytest.mark.parametrize(
    ("config", "message"),
    [
        pytest.param("", r"no \[tool.dead-code\] table", id="no table"),
        pytest.param(
            '[tool.dead-code]\nconsumers = ["src"]\n',
            "neither `internal` nor `public`",
            id="nothing in scope",
        ),
        pytest.param(
            '[tool.dead-code]\nconsumers = ["scr"]\ninternal = ["scr"]\n',
            "do not exist: scr",
            id="misspelled path",
        ),
        pytest.param(
            '[tool.dead-code]\nconsumers = ["src"]\ninternal = ["src"]\n'
            'tests = "test"\n',
            "do not exist: test",
            id="misspelled test directory",
        ),
        pytest.param(
            '[tool.dead-code]\nconsumers = ["src"]\ninternal = ["src", "tools"]\n',
            "inside `consumers`; add there: tools",
            id="checked path outside the consumers",
        ),
    ],
)
def test_main_stops_on_unusable_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config: str, message: str
):
    (tmp_path / "src").mkdir()
    (tmp_path / "tools").mkdir()
    (tmp_path / "pyproject.toml").write_text(config)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match=message):
        dead_code.main()


@pytest.fixture
def linked_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project whose `src/linked` is a symlink to a package outside it."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "core.py").write_text(LEFTOVER)
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "src/linked").symlink_to(outside)
    monkeypatch.chdir(project)
    return project


def test_listed_symlink_out_of_the_repository_is_checked(
    linked_project: Path, capsys: pytest.CaptureFixture[str]
):
    (linked_project / "pyproject.toml").write_text(
        '[tool.dead-code]\nconsumers = ["src", "src/linked"]\ninternal = ["src"]\n'
    )
    assert dead_code.main() == 1
    assert "src/linked/core.py:3: unused function 'leftover'" in capsys.readouterr().out


@pytest.mark.parametrize("consumers", ['"src", "src/linked"', '"src/linked", "src"'])
@pytest.mark.parametrize("internal", ["src/linked", "src/real", "src"])
def test_order_of_consumers_changes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    consumers: str,
    internal: str,
):
    (tmp_path / "src/real").mkdir(parents=True)
    (tmp_path / "src/real/core.py").write_text(LEFTOVER)
    (tmp_path / "src/linked").symlink_to(tmp_path / "src/real")
    (tmp_path / "pyproject.toml").write_text(
        f'[tool.dead-code]\nconsumers = [{consumers}]\ninternal = ["{internal}"]\n'
    )
    monkeypatch.chdir(tmp_path)
    status = dead_code.main()
    assert (status, capsys.readouterr().out.partition("\n")[0]) == (
        1,
        "src/linked/core.py:3: unused function 'leftover'",
    )


@pytest.mark.parametrize("folder", [".", "package"])
def test_main_stops_at_a_symlink_it_would_skip(linked_project: Path, folder: str):
    outside = linked_project.parent / "outside"
    (outside / folder).mkdir(exist_ok=True)
    (outside / "core.py").rename(outside / folder / "core.py")
    (linked_project / "pyproject.toml").write_text(
        '[tool.dead-code]\nconsumers = ["src"]\ninternal = ["src"]\n'
    )
    with pytest.raises(SystemExit, match=r"does not follow symlinks.*src/linked"):
        dead_code.main()


def test_trailing_slash_on_the_test_directory_changes_nothing(run: Run):
    status, out = run(
        {
            "pyproject.toml": 'tests = "tests/"\n',
            "tests/test_api.py": "\n\ndef helper():\n    pass\n",
        }
    )
    assert status == 1
    assert "unused function 'helper'" in out
