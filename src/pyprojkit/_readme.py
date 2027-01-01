"""
Processing of `README.md`: replaces the content between each pair of `pyprojkit-*`
marker comments.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ._badges import render_badges
from .config.base import ConfigError
from .config.project import ProjectConfig

_MARKER_RE = re.compile(r"<!--\s*pyprojkit-(?P<body>.*?)\s*-->", re.DOTALL)
_MARKER_BODY_RE = re.compile(
    r"(?P<name>[\w-]+)-(?P<kind>start|end)(?P<params>(?:\s+\w+=(?:\"[^\"]*\"|[^\s\"]+))*)"
)
_PARAM_RE = re.compile(r"(\w+)=(?:\"([^\"]*)\"|([^\s\"]+))")

# fences may be nested in block quotes and list items
_FENCE_RE = re.compile(
    r"(?:[ \t>]|[-*+][ \t]|\d+[.)][ \t])*(?P<fence>`{3,}(?=[^`]*$)|~{3,})(?P<info>.*)"
)
_INLINE_CODE_RE = re.compile(
    r"(?<!`)(?P<ticks>`+)(?!`)(?P<code>(?:(?!\n[ \t]*\n).)+?)(?<!`)(?P=ticks)(?!`)",
    re.DOTALL,
)

_FRONT_MATTER_RE = re.compile(r"\A---[ \t]*\n.*?^---[ \t]*(?:\n|\Z)", re.M | re.DOTALL)
_LABEL_RE = re.compile(r"^\([^()\n]+\)=[ \t]*(?:\n|\Z)", re.MULTILINE)
_HEADING_RE = re.compile(r"^ {0,3}(?P<hashes>#{1,6})(?=[ \t]|$)", re.MULTILINE)
_SETEXT_HEADING_RE = re.compile(
    r"^ {0,3}(?![-*+>|#\s]|\d+[.)])[^\n]+\n {0,3}(?:=+|-+)[ \t]*$", re.MULTILINE
)
_DIRECTIVE_RE = re.compile(r"^[ \t>]*(?:`{3,}|~{3,}|:{3,})\{[^}\n]+\}", re.MULTILINE)
_ROLE_RE = re.compile(r"\{[\w:.+-]+\}(?=`)")
_LINK_RE = re.compile(
    r"\]\(\s*<?(?P<inline>[^\s)>]+)"
    r"|^ {0,3}\[[^\]\n]+\]:\s*<?(?P<reference>[^\s>]+)"
    r"|\b(?:src|href)\s*=\s*[\"'](?P<html>[^\"']+)",
    re.MULTILINE,
)
# schemes such as `project:` are specific to MyST
_PORTABLE_LINK_RE = re.compile(
    r"#|//|(?!(?:project|path|inv|myst):)[a-z][a-z\d+.-]*:", re.IGNORECASE
)


@dataclass(frozen=True)
class _Context:
    config: ProjectConfig
    root: Path
    pyproject: str


@dataclass(frozen=True)
class _Marker:
    text: str
    name: str
    is_start: bool
    params: dict[str, str]
    start: int
    end: int


def render_readme(config: ProjectConfig, root: Path, text: str, pyproject: str) -> str:
    """
    Replace the content between each pair of markers in the given README contents. If
    there are none, the contents are returned as is.

    :param pyproject: Synced contents of `pyproject.toml`
    """
    context = _Context(config, root, pyproject)
    output: list[str] = []
    position = 0
    for start, end in _pair_markers(text):
        output += [
            text[position : start.end],
            _HANDLERS[start.name](context, start.params),
        ]
        position = end.start
    return "".join([*output, text[position:]])


def _pair_markers(text: str) -> list[tuple[_Marker, _Marker]]:
    pairs: list[tuple[_Marker, _Marker]] = []
    current: _Marker | None = None

    for marker in _find_markers(text):
        if marker.is_start:
            if current:
                raise ConfigError(
                    f"README.md: '{current.text}' has no end marker before "
                    f"'{marker.text}'"
                )
            current = marker
        else:
            if current is None or current.name != marker.name:
                raise ConfigError(f"README.md: '{marker.text}' has no start marker")
            pairs.append((current, marker))
            current = None

    if current:
        raise ConfigError(f"README.md: '{current.text}' has no end marker")
    if sum(start.name == "badges" for start, _ in pairs) > 1:
        raise ConfigError("README.md: badges can only be inserted once")
    return pairs


def _find_markers(text: str) -> list[_Marker]:
    """
    Find and validate markers outside of code.
    """
    markers: list[_Marker] = []
    for match in _MARKER_RE.finditer(_mask_code(text)):
        marker = match.group()
        body = _MARKER_BODY_RE.fullmatch(match["body"])
        if not body or body["name"] not in _HANDLERS:
            raise ConfigError(f"README.md: invalid marker '{marker}'")

        name, is_start = body["name"], body["kind"] == "start"
        params: dict[str, str] = {}
        for key, quoted, unquoted in _PARAM_RE.findall(body["params"]):
            if key in params:
                raise ConfigError(f"README.md: duplicate '{key}' in '{marker}'")
            params[key] = quoted or unquoted
        if params and not is_start:
            raise ConfigError(f"README.md: '{marker}' doesn't take parameters")

        # markdown following a comment at the start of a line isn't rendered
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.end())
        after = text[match.end() : line_end if line_end != -1 else len(text)]
        if after.strip():
            raise ConfigError(f"README.md: '{marker}' must be at the end of a line")
        if name == "include" and text[line_start : match.start()].strip():
            raise ConfigError(f"README.md: '{marker}' must be on its own line")

        markers.append(
            _Marker(marker, name, is_start, params, match.start(), match.end())
        )
    return markers


def _render_badges_block(context: _Context, params: dict[str, str]) -> str:
    if params:
        raise ConfigError("README.md: badges don't take parameters")
    badges = render_badges(context.config, context.pyproject)
    # a comment at the start of a line would end the paragraph, so the end marker goes
    # on the same line as the last badge
    return "\n" + "\n".join(badges) + (" " if badges else "")


def _render_include_block(context: _Context, params: dict[str, str]) -> str:
    if unknown := sorted(params.keys() - {"file", "level"}):
        raise ConfigError(
            f"README.md: unknown include parameters: {', '.join(unknown)}"
        )
    file = params.get("file")
    if not file:
        raise ConfigError("README.md: include requires a 'file' parameter")
    level = params.get("level", "1")
    if not re.fullmatch(r"[1-6]", level):
        raise ConfigError(f"README.md: level of '{file}' must be from 1 to 6")

    root = context.root.resolve()
    path = (root / file).resolve()
    if Path(file).is_absolute() or not path.is_relative_to(root):
        raise ConfigError(
            f"README.md: '{file}' must be a relative path within the project"
        )
    if not path.is_file():
        raise ConfigError(f"README.md: included file '{file}' not found")

    content = _convert_page(path.read_text(), file, int(level) - 1)
    return f"\n{content}\n" if content else "\n"


def _convert_page(text: str, file: str, shift: int) -> str:
    """
    Convert a MyST page to markdown which can be rendered outside of Sphinx, with its
    headings shifted by the given number of levels.
    """
    text = _FRONT_MATTER_RE.sub("", text)
    _check_page(text, file)

    def shift_heading(match: re.Match[str]) -> str:
        if len(match["hashes"]) + shift > 6:
            raise ConfigError(f"'{file}' has headings which would exceed level 6")
        return match.group() + "#" * shift

    text = _sub_outside_fences(_LABEL_RE, lambda _: "", text)
    text = _sub_outside_fences(_HEADING_RE, shift_heading, text)
    return text.strip("\n")


def _check_page(text: str, file: str):
    """
    Raise an error if the page has content which can't be included.
    """
    lines, closed = _mask_fences(text)
    if not closed:
        raise ConfigError(f"'{file}' has an unclosed code block")
    masked = _mask_inline_code(lines)

    if match := _MARKER_RE.search(masked):
        raise ConfigError(f"'{file}' can't contain marker '{match.group()}'")
    if match := _DIRECTIVE_RE.search(masked) or _ROLE_RE.search(masked):
        raise ConfigError(
            f"'{file}' can't be included in README.md, as it uses MyST syntax: "
            f"'{match.group().strip()}'"
        )
    if match := _SETEXT_HEADING_RE.search(masked):
        raise ConfigError(
            f"'{file}' must use '#' for headings: '{match.group().splitlines()[0]}'"
        )
    for match in _LINK_RE.finditer(masked):
        target = match["inline"] or match["reference"] or match["html"]
        if not _PORTABLE_LINK_RE.match(target):
            raise ConfigError(
                f"'{file}' can't be included in README.md, as it has a link which only "
                f"works from its own location: '{target}'"
            )


def _sub_outside_fences(
    pattern: re.Pattern[str], repl: Callable[[re.Match[str]], str], text: str
) -> str:
    masked, _ = _mask_fences(text)
    output: list[str] = []
    position = 0
    for match in pattern.finditer(masked):
        output += [text[position : match.start()], repl(match)]
        position = match.end()
    return "".join([*output, text[position:]])


def _mask_code(text: str) -> str:
    return _mask_inline_code(_mask_fences(text)[0])


def _mask_fences(text: str) -> tuple[str, bool]:
    """
    Blank out the content of fenced code blocks, preserving offsets. Also get whether
    all of them are closed.
    """
    output: list[str] = []
    fence: str | None = None
    for line in text.splitlines(keepends=True):
        content = line.rstrip("\n")
        if fence is None:
            if match := _FENCE_RE.fullmatch(content):
                fence = match["fence"]
        else:
            closing = content.strip(" \t>")
            if len(closing) >= len(fence) and not closing.strip(fence[0]):
                fence = None
            else:
                line = _blank(line)
        output.append(line)
    return "".join(output), fence is None


def _mask_inline_code(text: str) -> str:
    return _INLINE_CODE_RE.sub(
        lambda m: m["ticks"] + _blank(m["code"]) + m["ticks"], text
    )


def _blank(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


_HANDLERS: dict[str, Callable[[_Context, dict[str, str]], str]] = {
    "badges": _render_badges_block,
    "include": _render_include_block,
}
"""
Functions rendering the content between markers, by name.
"""
