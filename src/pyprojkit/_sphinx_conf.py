"""
Insertion of managed settings between `pyprojkit-*` marker comments in sphinx's
`conf.py`.
"""

from __future__ import annotations

import io
import json
import posixpath
import re
import tokenize
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ._assets import STATIC_DIR
from .config.base import ConfigError
from .config.project import ProjectConfig, SphinxConfig

__all__ = [
    "render_conf",
]

_MARKER_RE = re.compile(r"#\s*pyprojkit-(?P<name>[\w-]+)-(?P<kind>start|end)")
_MARKER_PREFIX_RE = re.compile(r"#\s*pyprojkit-")


@dataclass(frozen=True)
class _Marker:
    text: str
    name: str
    is_start: bool
    row: int
    """
    Zero-based line number.
    """
    indent: str
    bracket: str | None
    """
    Innermost opening bracket which the marker is inside of, if any.
    """
    follows_item: bool
    """
    Whether the preceding code is a list item without a trailing comma; only meaningful
    inside of brackets.
    """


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
    lines = text.splitlines(keepends=True)
    # replace from the end, so that line numbers of earlier blocks remain valid
    for start, end in reversed(_pair_markers(text, file)):
        content = _BLOCKS[start.name](config, sphinx, file)
        lines[start.row + 1 : end.row] = [f"{start.indent}{line}\n" for line in content]
    return {path: (text, "".join(lines))}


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


def _pair_markers(text: str, file: str) -> list[tuple[_Marker, _Marker]]:
    pairs: list[tuple[_Marker, _Marker]] = []
    current: _Marker | None = None

    for marker in _find_markers(text, file):
        if marker.is_start:
            if current:
                raise ConfigError(
                    f"{file}: '{current.text}' has no end marker before '{marker.text}'"
                )
            if any(start.name == marker.name for start, _ in pairs):
                raise ConfigError(f"{file}: '{marker.text}' can only be used once")
            _check_position(marker, file)
            current = marker
        else:
            if current is None or current.name != marker.name:
                raise ConfigError(f"{file}: '{marker.text}' has no start marker")
            pairs.append((current, marker))
            current = None

    if current:
        raise ConfigError(f"{file}: '{current.text}' has no end marker")
    return pairs


def _check_position(marker: _Marker, file: str):
    """
    Check that inserting content at a start marker has the intended effect, as some
    mistakes would otherwise result in valid code which silently does something else.
    """
    if marker.name not in _LIST_BLOCKS:
        if marker.bracket:
            raise ConfigError(f"{file}: '{marker.text}' can't be inside of brackets")
        return
    if marker.bracket != "[":
        raise ConfigError(f"{file}: '{marker.text}' must be inside of a list")
    if marker.follows_item:
        raise ConfigError(f"{file}: missing comma before '{marker.text}'")


def _find_markers(text: str, file: str) -> list[_Marker]:
    """
    Find and validate markers, ignoring those in strings.
    """
    markers: list[_Marker] = []
    brackets: list[str] = []
    previous = ""
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.OP:
                if token.string in ("(", "[", "{"):
                    brackets.append(token.string)
                elif token.string in (")", "]", "}") and brackets:
                    brackets.pop()
            if token.type != tokenize.COMMENT:
                if token.type != tokenize.NL:
                    previous = token.string
                continue
            if not _MARKER_PREFIX_RE.match(token.string):
                continue

            marker = token.string.rstrip()
            match = _MARKER_RE.fullmatch(marker)
            if not match or match["name"] not in _BLOCKS:
                raise ConfigError(f"{file}: invalid marker '{marker}'")
            indent = token.line[: token.start[1]]
            if indent.strip():
                raise ConfigError(f"{file}: '{marker}' must be on its own line")
            markers.append(
                _Marker(
                    text=marker,
                    name=match["name"],
                    is_start=match["kind"] == "start",
                    row=token.start[0] - 1,
                    indent=indent,
                    bracket=brackets[-1] if brackets else None,
                    follows_item=previous not in ("[", ","),
                )
            )
    except (tokenize.TokenError, SyntaxError) as e:
        raise ConfigError(f"{file}: failed to parse: {e}") from e
    return markers
