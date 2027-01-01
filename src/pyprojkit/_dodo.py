"""
Insertion of tasks enabled by the configuration between `pyprojkit-*` marker comments in
`dodo.py`.
"""

from __future__ import annotations

import json
from pathlib import Path

from ._python_markers import render_blocks
from .config.project import ProjectConfig

__all__ = [
    "get_task_names",
    "render_dodo",
]


def get_task_names(config: ProjectConfig) -> list[str]:
    """
    Get the names of all tasks enabled by the configuration, each of which is created by
    `TaskFactory.create_<name>_task()`.
    """
    tools = config.tools
    tasks = {
        "sync": True,
        "init": tools.mkinit,
        "format": tools.formatting,
        "analysis": tools.analysis,
        "examples": tools.examples and tools.test,
        "doc": tools.sphinx,
        "test": tools.test,
        "badges": tools.test,
        "preflight": True,
        "publish": tools.publish,
        "release": tools.release,
    }
    return [name for name, enabled in tasks.items() if enabled]


def render_dodo(config: ProjectConfig, root: Path) -> dict[Path, tuple[str, str]]:
    """
    Get `(current_content, desired_content)` by path for `dodo.py`, if it exists.
    """
    path = root.resolve() / "dodo.py"
    if not path.is_file():
        return {}

    names = get_task_names(config)
    blocks = {
        "all": lambda: [f"{json.dumps(f'task_{name}')}," for name in names],
        "tasks": lambda: [
            "factory = pyprojkit.TaskFactory()",
            *(f"task_{name} = factory.create_{name}_task()" for name in names),
        ],
    }
    text = path.read_text()
    return {path: (text, render_blocks(text, path.name, blocks, {"all"}))}
