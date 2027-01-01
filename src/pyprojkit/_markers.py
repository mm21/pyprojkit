"""
Parsing of `pyprojkit-*` marker comments in markdown files, ignoring those in code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Collection

from .config.base import ConfigError

EXAMPLE_NAME = "example"
"""
Name of example blocks, which are only updated by the `examples` task.
"""

DESCRIPTION_NAME = "description"
"""
Name of blocks with the project's description.
"""

PAGE_NAMES = frozenset({EXAMPLE_NAME, DESCRIPTION_NAME})
"""
Names of blocks which can be used in documentation pages.
"""

MARKER_RE = re.compile(r"<!--\s*pyprojkit-(?P<body>.*?)\s*-->", re.DOTALL)
# fences may be nested in block quotes and list items
FENCE_RE = re.compile(
    r"(?:[ \t>]|[-*+][ \t]|\d+[.)][ \t])*(?P<fence>`{3,}(?=[^`]*$)|~{3,})(?P<info>.*)"
)
INLINE_CODE_RE = re.compile(
    r"(?<!`)(?P<ticks>`+)(?!`)(?P<code>(?:(?!\n[ \t]*\n).)+?)(?<!`)(?P=ticks)(?!`)",
    re.DOTALL,
)

_MARKER_BODY_RE = re.compile(
    r"(?P<name>[\w-]+)-(?P<kind>start|end)(?P<params>(?:\s+\w+=(?:\"[^\"]*\"|[^\s\"]+))*)"
)
_PARAM_RE = re.compile(r"(\w+)=(?:\"([^\"]*)\"|([^\s\"]+))")


@dataclass(frozen=True)
class Marker:
    text: str
    name: str
    is_start: bool
    params: dict[str, str]
    start: int
    end: int


def pair_markers(
    text: str, file: str, names: Collection[str]
) -> list[tuple[Marker, Marker]]:
    pairs: list[tuple[Marker, Marker]] = []
    current: Marker | None = None

    for marker in _find_markers(text, file, names):
        if marker.is_start:
            if current:
                raise ConfigError(
                    f"{file}: '{current.text}' has no end marker before "
                    f"'{marker.text}'"
                )
            current = marker
        else:
            if current is None or current.name != marker.name:
                raise ConfigError(f"{file}: '{marker.text}' has no start marker")
            pairs.append((current, marker))
            current = None

    if current:
        raise ConfigError(f"{file}: '{current.text}' has no end marker")
    found = [start.name for start, _ in pairs]
    if found.count("badges") > 1:
        raise ConfigError(f"{file}: badges can only be inserted once")
    if found.count("toc") > 1:
        raise ConfigError(f"{file}: toc can only be inserted once")
    return pairs


def mask_fences(text: str) -> tuple[str, bool]:
    """
    Blank out the content of fenced code blocks, preserving offsets. Also get whether
    all of them are closed.
    """
    output: list[str] = []
    fence: str | None = None
    for line in text.splitlines(keepends=True):
        content = line.rstrip("\n")
        if fence is None:
            if match := FENCE_RE.fullmatch(content):
                fence = match["fence"]
        else:
            closing = content.strip(" \t>")
            if len(closing) >= len(fence) and not closing.strip(fence[0]):
                fence = None
            else:
                line = blank(line)
        output.append(line)
    return "".join(output), fence is None


def mask_inline_code(text: str) -> str:
    return INLINE_CODE_RE.sub(
        lambda m: m["ticks"] + blank(m["code"]) + m["ticks"], text
    )


def blank(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


def _find_markers(text: str, file: str, names: Collection[str]) -> list[Marker]:
    """
    Find and validate markers outside of code.
    """
    markers: list[Marker] = []
    for match in MARKER_RE.finditer(_mask_code(text)):
        marker = match.group()
        body = _MARKER_BODY_RE.fullmatch(match["body"])
        if not body or body["name"] not in names:
            raise ConfigError(f"{file}: invalid marker '{marker}'")

        name, is_start = body["name"], body["kind"] == "start"
        params: dict[str, str] = {}
        for key, quoted, unquoted in _PARAM_RE.findall(body["params"]):
            if key in params:
                raise ConfigError(f"{file}: duplicate '{key}' in '{marker}'")
            params[key] = quoted or unquoted
        if params and not is_start:
            raise ConfigError(f"{file}: '{marker}' doesn't take parameters")

        # markdown following a comment at the start of a line isn't rendered
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.end())
        after = text[match.end() : line_end if line_end != -1 else len(text)]
        if after.strip():
            raise ConfigError(f"{file}: '{marker}' must be at the end of a line")
        if name != "badges" and text[line_start : match.start()].strip():
            raise ConfigError(f"{file}: '{marker}' must be on its own line")

        markers.append(
            Marker(marker, name, is_start, params, match.start(), match.end())
        )
    return markers


def _mask_code(text: str) -> str:
    return mask_inline_code(mask_fences(text)[0])
