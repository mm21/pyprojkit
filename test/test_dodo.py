import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from pyprojkit import (
    AnalysisConfig,
    ConfigError,
    ProjectConfig,
    SphinxConfig,
    TaskFactory,
    ToolsConfig,
    sync,
)
from pyprojkit._dodo import get_task_names
from pyprojkit.skill import render_skill

DODO = """\
from pyprojkit import TaskFactory

__all__ = [
    "task_first",
    # pyprojkit-all-start
    "task_stale",
    # pyprojkit-all-end
    "task_last",
]

factory = TaskFactory()

# pyprojkit-tasks-start
# pyprojkit-tasks-end


def task_first():
    return {"actions": []}


task_last = task_first
"""

MINIMAL = """\
from pyprojkit import TaskFactory

__all__ = [
    "task_first",
    # pyprojkit-all-start
    "task_sync",
    "task_preflight",
    # pyprojkit-all-end
    "task_last",
]

factory = TaskFactory()

# pyprojkit-tasks-start
task_sync = factory.create_sync_task()
task_preflight = factory.create_preflight_task()
# pyprojkit-tasks-end


def task_first():
    return {"actions": []}


task_last = task_first
"""


@pytest.fixture
def dodo(project: Path) -> Path:
    path = project / "dodo.py"
    path.write_text(DODO)
    return path


def test_sync(
    project: Path,
    dodo: Path,
    config: ProjectConfig,
    capsys: pytest.CaptureFixture[str],
):
    minimal = replace(config, tools=ToolsConfig())
    assert sync(minimal, project, check=True) is False
    assert "dodo.py (synced)" in capsys.readouterr().out
    assert dodo.read_text() == DODO

    sync(minimal, project)
    assert dodo.read_text() == MINIMAL
    assert sync(minimal, project, check=True) is True

    # tasks are added and removed along with their tools
    sync(config, project)
    assert "task_format = factory.create_format_task()\n" in dodo.read_text()
    sync(minimal, project)
    assert dodo.read_text() == MINIMAL

    # nothing to do without markers or the file
    dodo.write_text("x = 1\n")
    sync(config, project)
    assert dodo.read_text() == "x = 1\n"
    dodo.unlink()
    sync(config, project)
    assert not dodo.exists()


def test_task_names(project: Path, config: ProjectConfig):
    """
    Every task which the factory can create is included if enabled, and can be created.
    """
    tools = replace(config.tools, analysis=AnalysisConfig(), sphinx=SphinxConfig())
    config = replace(config, tools=tools)
    factory = TaskFactory(config=config)

    creators = {
        name.removeprefix("create_").removesuffix("_task")
        for name in dir(factory)
        if name.startswith("create_")
    }
    names = get_task_names(config)
    assert set(names) == creators
    for name in names:
        assert callable(getattr(factory, f"create_{name}_task")())


def test_doit_list(project: Path, dodo: Path, config: ProjectConfig):
    """
    End-to-end: doit discovers inserted tasks in a real dodo.py.
    """
    sync(config, project)

    env = os.environ.copy()
    src = Path(__file__).parent.parent / "src"
    env["PYTHONPATH"] = os.pathsep.join(
        [str(src), *sys.path]  # make pyprojkit + deps importable
    )
    result = subprocess.run(
        [sys.executable, "-m", "doit", "list"],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    listed = {line.split()[0] for line in result.stdout.splitlines() if line.strip()}
    assert listed == {*get_task_names(config), "first", "last"}


@pytest.mark.parametrize(
    "text, error",
    [
        ("# pyprojkit-all-start\n# pyprojkit-all-end\n", "must be inside of a list"),
        (
            "x = [\n# pyprojkit-tasks-start\n# pyprojkit-tasks-end\n]\n",
            "can't be inside of brackets",
        ),
        ("# pyprojkit-html-start\n# pyprojkit-html-end\n", "invalid marker"),
    ],
)
def test_invalid(
    project: Path, dodo: Path, config: ProjectConfig, text: str, error: str
):
    pyproject = (project / "pyproject.toml").read_text()
    dodo.write_text(text)
    with pytest.raises(ConfigError, match=f"dodo.py: .*{error}"):
        sync(config, project)
    # nothing is written
    assert dodo.read_text() == text
    assert (project / "pyproject.toml").read_text() == pyproject


def test_skill(config: ProjectConfig):
    assert "`dodo.py`" in render_skill(config)
    tools = replace(config.tools, doit=None)
    assert "`dodo.py`" not in render_skill(replace(config, tools=tools))
