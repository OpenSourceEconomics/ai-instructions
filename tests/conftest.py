import re
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "hooks"))

type Report = Callable[..., list[str]]


@pytest.fixture
def report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Report:
    """Run a hook in a project with one module and return the codes it reports."""

    def _report(
        hook: ModuleType,
        source: str,
        *,
        python: str = ">=3.15",
        settings: str = "",
        path: str = "src/project/module.py",
    ) -> list[str]:
        (tmp_path / "pyproject.toml").write_text(
            f'[project]\nrequires-python = "{python}"\n{settings}'
        )
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(source)
        monkeypatch.chdir(tmp_path)
        status = hook.main((path,))
        codes = re.findall(
            rf"^{path}:\d+: (\w+)", capsys.readouterr().out, re.MULTILINE
        )
        assert status == (1 if codes else 0)
        return codes

    return _report
