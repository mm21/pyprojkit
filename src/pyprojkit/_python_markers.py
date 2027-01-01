"""
Replacement of content between `pyprojkit-*` marker comments in python files.
"""

from __future__ import annotations

import io
import re
import tokenize
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass

from .config.base import ConfigError

__all__ = [
    "render_blocks",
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


def render_blocks(
    text: str,
    file: str,
    blocks: Mapping[str, Callable[[], list[str]]],
    list_blocks: Collection[str],
) -> str:
    """
    Replace the content between each pair of markers.

    :param text: Current content of the file
    :param file: Name of the file to use in errors
    :param blocks: Functions to get the lines to insert, by marker name
    :param list_blocks: Names of blocks whose markers must be inside of a list; others
        must be outside of any brackets
    """
    lines = text.splitlines(keepends=True)
    # replace from the end, so that line numbers of earlier blocks remain valid
    for start, end in reversed(_pair_markers(text, file, blocks, list_blocks)):
        content = blocks[start.name]()
        lines[start.row + 1 : end.row] = [f"{start.indent}{line}\n" for line in content]
    return "".join(lines)


def _pair_markers(
    text: str, file: str, names: Collection[str], list_names: Collection[str]
) -> list[tuple[_Marker, _Marker]]:
    pairs: list[tuple[_Marker, _Marker]] = []
    current: _Marker | None = None

    for marker in _find_markers(text, file, names):
        if marker.is_start:
            if current:
                raise ConfigError(
                    f"{file}: '{current.text}' has no end marker before '{marker.text}'"
                )
            if any(start.name == marker.name for start, _ in pairs):
                raise ConfigError(f"{file}: '{marker.text}' can only be used once")
            _check_position(marker, file, list_names)
            current = marker
        else:
            if current is None or current.name != marker.name:
                raise ConfigError(f"{file}: '{marker.text}' has no start marker")
            pairs.append((current, marker))
            current = None

    if current:
        raise ConfigError(f"{file}: '{current.text}' has no end marker")
    return pairs


def _check_position(marker: _Marker, file: str, list_names: Collection[str]):
    """
    Check that inserting content at a start marker has the intended effect, as some
    mistakes would otherwise result in valid code which silently does something else.
    """
    if marker.name not in list_names:
        if marker.bracket:
            raise ConfigError(f"{file}: '{marker.text}' can't be inside of brackets")
        return
    if marker.bracket != "[":
        raise ConfigError(f"{file}: '{marker.text}' must be inside of a list")
    if marker.follows_item:
        raise ConfigError(f"{file}: missing comma before '{marker.text}'")


def _find_markers(text: str, file: str, names: Collection[str]) -> list[_Marker]:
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
            if not match or match["name"] not in names:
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
