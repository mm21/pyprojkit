"""
Insertion of managed settings between `pyprojkit-*` marker comments in sphinx's
`conf.py`.
"""

from __future__ import annotations

import json
import posixpath
from collections.abc import Callable
from functools import partial
from pathlib import Path

from ._assets import STATIC_DIR
from ._python_markers import render_blocks
from .config.base import ConfigError
from .config.project import ProjectConfig, SphinxConfig

__all__ = [
    "render_conf",
]


def render_conf(config: ProjectConfig, root: Path) -> dict[Path, tuple[str, str]]:
    """
    Get `(current_content, desired_content)` by path for `conf.py`, if sphinx is
    configured and it exists.
    """
    sphinx = config.tools.sphinx
    if sphinx is None:
        return {}
    path = root.resolve() / sphinx.source_dir / "conf.py"
    if not path.is_file():
        return {}

    file = posixpath.join(sphinx.source_dir, "conf.py")
    text = path.read_text()
    blocks = {
        name: partial(render, config, sphinx, file) for name, render in _BLOCKS.items()
    }
    return {path: (text, render_blocks(text, file, blocks, _LIST_BLOCKS))}


def _render_extensions(
    config: ProjectConfig, sphinx: SphinxConfig, file: str
) -> list[str]:
    extensions = [
        "myst_parser",
        *(["pyprojkit.sphinx"] if sphinx.builtin_extension else []),
        "sphinx.ext.githubpages",
        "sphinx.ext.intersphinx",
        "sphinx_better_fieldlist",
        "sphinx_copybutton",
    ]
    return [f"{json.dumps(extension)}," for extension in extensions]


def _render_autodoc2(
    config: ProjectConfig, sphinx: SphinxConfig, file: str
) -> list[str]:
    if not sphinx.builtin_extension:
        raise ConfigError(
            f"{file}: autodoc2 marker requires SphinxConfig.builtin_extension"
        )
    packages = [
        posixpath.relpath(package.path.as_posix(), sphinx.source_dir)
        for package in config.resolved_packages
    ]
    # formatted as ruff and black would, so formatting doesn't conflict with sync
    return [
        "autodoc2_packages = [",
        *(f"    {json.dumps(package)}," for package in packages),
        "]",
        'autodoc2_render_plugin = "pyprojkit.sphinx.MystRenderer"',
        'autodoc2_output_dir = "api"',
        "autodoc2_index_template = None",
        r'autodoc2_skip_module_regexes = [r".*\._.*"]',
        'autodoc2_hidden_objects = ["dunder", "private"]',
        "autodoc2_class_inheritance = True",
        'autodoc2_docstrings = "all"',
    ]


def _render_general(
    config: ProjectConfig, sphinx: SphinxConfig, file: str
) -> list[str]:
    return [
        'default_role = "any"',
        'toc_object_entries_show_parents = "hide"',
    ]


def _render_myst_extensions(
    config: ProjectConfig, sphinx: SphinxConfig, file: str
) -> list[str]:
    # fieldlist is needed by sphinx_better_fieldlist
    return ['"attrs_inline",', '"colon_fence",', '"fieldlist",']


def _render_html(config: ProjectConfig, sphinx: SphinxConfig, file: str) -> list[str]:
    url = config.resolved_documentation_url
    return [
        *([f"html_baseurl = {json.dumps(url)}"] if url is not None else []),
        'html_theme = "furo"',
        'html_title = f"{project} {release}"',
        # sphinx warns if the directory doesn't exist, which it does with the
        # extension's assets
        *(
            [f"html_static_path = [{json.dumps(STATIC_DIR)}]"]
            if sphinx.builtin_extension
            else []
        ),
    ]


_BLOCKS: dict[str, Callable[[ProjectConfig, SphinxConfig, str], list[str]]] = {
    "extensions": _render_extensions,
    "myst-extensions": _render_myst_extensions,
    "general": _render_general,
    "autodoc2": _render_autodoc2,
    "html": _render_html,
}

_LIST_BLOCKS = {"extensions", "myst-extensions"}
"""
Blocks whose markers must be inside of a list. Others must be outside of any brackets.
"""
