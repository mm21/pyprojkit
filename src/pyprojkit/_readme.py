"""
Processing of `README.md` and documentation pages: replaces the content between each
pair of `pyprojkit-*` marker comments.
"""

from __future__ import annotations

import contextlib
import html
import posixpath
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from ._badges import render_badges
from ._markers import (
    DESCRIPTION_NAME,
    EXAMPLE_NAME,
    FENCE_RE,
    INLINE_CODE_RE,
    MARKER_RE,
    PAGE_NAMES,
    Marker,
    blank,
    mask_fences,
    mask_inline_code,
    pair_markers,
)
from .config.base import ConfigError
from .config.project import ProjectConfig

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

# as rendered in examples
_EXAMPLE_IMAGE_RE = re.compile(
    r"^(?P<prefix>[ \t]*(?:!\[.*\]\(|<img src=\"))(?P<path>[^\s)\"]+)", re.MULTILINE
)

_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_CLOSING_HASHES_RE = re.compile(r"[ \t]+#+[ \t]*$")
_LINK_DEFINITION_RE = re.compile(r"^ {0,3}\[(?P<label>[^\]\n]+)\]:", re.MULTILINE)
# link or image, with up to one level of nested brackets in its text and target
_HEADING_LINK_RE = re.compile(
    r"(?<!\\)(?P<image>!?)\[(?P<text>(?:[^\[\]\\]|\\.|\[[^\[\]]*\])*)\]"
    r"(?:(?P<target>\((?:[^()\\]|\\.|\([^()]*\))*\))|\[(?P<label>[^\[\]]*)\])?"
)
_AUTOLINK_RE = re.compile(r"<([a-z][a-z\d+.-]*:[^\s<>]*)>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"</?[a-z][\w-]*(?:\s[^<>]*)?/?>", re.IGNORECASE)
_UNDERSCORE_EMPHASIS_RE = re.compile(
    r"(?<![\w\\])(?P<marks>_{1,3})(?=[^\s_])(?P<text>.*?[^\s\\])(?P=marks)(?!\w)"
)


@dataclass(frozen=True)
class _Context:
    config: ProjectConfig
    root: Path
    pyproject: str
    pages: Mapping[Path, str]


@dataclass(frozen=True)
class _Heading:
    level: int
    text: str
    """
    Markdown to use as the text of a link.
    """
    anchor: str


def render_readme(
    config: ProjectConfig,
    root: Path,
    text: str,
    pyproject: str,
    pages: Mapping[Path, str] | None = None,
) -> str:
    """
    Replace the content between each pair of markers in the given README contents. If
    there are none, the contents are returned as is. Examples are left as they are,
    since updating them requires running tests.

    :param pyproject: Synced contents of `pyproject.toml`
    :param pages: Contents to use for included files instead of those on disk, by \
    resolved path
    """
    context = _Context(config, root, pyproject, pages or {})
    output: list[str] = []
    position = 0
    for start, end in find_blocks(text):
        if start.name == EXAMPLE_NAME and not config.tools.examples:
            raise ConfigError(f"README.md: '{start.text}' requires tools.examples")
        if start.name in (EXAMPLE_NAME, _TOC_NAME):
            continue
        output += [
            text[position : start.end],
            _HANDLERS[start.name](context, start.params),
        ]
        position = end.start
    return _render_toc("".join([*output, text[position:]]))


def render_pages(
    config: ProjectConfig, root: Path, readme: str | None
) -> dict[Path, tuple[str, str]]:
    """
    Insert the project's description in documentation pages and files included in the
    README, as `(current_content, desired_content)` by resolved path. Files without
    description markers are left out.

    :param readme: Contents of the README, if processing it is enabled
    """
    root = root.resolve()
    paths: set[Path] = set()
    if readme is not None:
        # upon error, rendering the README fails with a more specific one
        with contextlib.suppress(ConfigError):
            paths |= set(find_included_files(root, readme))
    if (doc := config.tools.doc) and doc.sphinx:
        source_dir = (root / doc.sphinx.source_dir).resolve()
        paths |= {path for path in source_dir.rglob("*.md") if path.is_file()}

    pages: dict[Path, tuple[str, str]] = {}
    for path in sorted(paths - {root / "README.md"}):
        text = path.read_text()
        if f"pyprojkit-{DESCRIPTION_NAME}-" not in text:
            continue
        file = path.relative_to(root).as_posix()
        output: list[str] = []
        position = 0
        for start, end in pair_markers(text, file, PAGE_NAMES):
            if start.name != DESCRIPTION_NAME:
                continue
            output += [
                text[position : start.end],
                _render_description(config, start.params, file),
            ]
            position = end.start
        if output:
            pages[path] = text, "".join([*output, text[position:]])
    return pages


def find_blocks(text: str) -> list[tuple[Marker, Marker]]:
    """
    Get the start and end marker of each block in the given README contents.
    """
    return pair_markers(text, "README.md", {*_HANDLERS, _TOC_NAME, EXAMPLE_NAME})


def find_included_files(root: Path, text: str) -> list[Path]:
    """
    Get the resolved path of each file included in the given README contents.
    """
    return [
        _resolve_include(root, start.params)
        for start, _ in find_blocks(text)
        if start.name == "include"
    ]


def _render_toc(text: str) -> str:
    """
    Replace the table of contents, if any, given the README with all other blocks
    rendered.
    """
    for start, end in find_blocks(text):
        if start.name == _TOC_NAME:
            before, after = text[: start.end], text[end.start :]
            # leave out the previous table of contents, so it can't affect the new one
            toc = _render_toc_block(f"{before}\n{after}", start.params)
            return before + toc + after
    return text


def _render_badges_block(context: _Context, params: dict[str, str]) -> str:
    if params:
        raise ConfigError("README.md: badges don't take parameters")
    badges = render_badges(context.config, context.pyproject)
    # a comment at the start of a line would end the paragraph, so the end marker goes
    # on the same line as the last badge
    return "\n" + "\n".join(badges) + (" " if badges else "")


def _render_description_block(context: _Context, params: dict[str, str]) -> str:
    return _render_description(context.config, params, "README.md")


def _render_description(
    config: ProjectConfig, params: dict[str, str], file: str
) -> str:
    if params:
        raise ConfigError(f"{file}: description doesn't take parameters")
    if config.description is None:
        raise ConfigError(
            f"{file}: description marker requires ProjectConfig.description"
        )
    return f"\n{config.description}\n"


def _render_include_block(context: _Context, params: dict[str, str]) -> str:
    if unknown := sorted(params.keys() - {"file", "level"}):
        raise ConfigError(
            f"README.md: unknown include parameters: {', '.join(unknown)}"
        )
    file, level = params.get("file", ""), params.get("level", "1")
    if file and not re.fullmatch(r"[1-6]", level):
        raise ConfigError(f"README.md: level of '{file}' must be from 1 to 6")
    path = _resolve_include(context.root, params)

    text = context.pages.get(path)
    if text is None:
        text = path.read_text()
    content = _convert_page(text, file, int(level) - 1)
    return f"\n{content}\n" if content else "\n"


def _render_documentation_block(context: _Context, params: dict[str, str]) -> str:
    if params:
        raise ConfigError("README.md: documentation doesn't take parameters")
    if (url := context.config.resolved_documentation_url) is None:
        raise ConfigError(
            "README.md: documentation marker requires ProjectConfig.documentation_url "
            "or GitHubConfig.docs_workflow"
        )
    return f"\nView the full documentation here: <{url}>\n"


def _resolve_include(root: Path, params: dict[str, str]) -> Path:
    file = params.get("file")
    if not file:
        raise ConfigError("README.md: include requires a 'file' parameter")
    root = root.resolve()
    path = (root / file).resolve()
    if Path(file).is_absolute() or not path.is_relative_to(root):
        raise ConfigError(
            f"README.md: '{file}' must be a relative path within the project"
        )
    if not path.is_file():
        raise ConfigError(f"README.md: included file '{file}' not found")
    return path


def _render_toc_block(text: str, params: dict[str, str]) -> str:
    if unknown := sorted(params.keys() - {"min", "max"}):
        raise ConfigError(f"README.md: unknown toc parameters: {', '.join(unknown)}")
    levels = {"min": "2", "max": "3"} | params
    for key, value in levels.items():
        if not re.fullmatch(r"[1-6]", value):
            raise ConfigError(f"README.md: toc '{key}' must be from 1 to 6")
    min_level, max_level = int(levels["min"]), int(levels["max"])
    if min_level > max_level:
        raise ConfigError(
            f"README.md: toc 'min' ({min_level}) can't exceed 'max' ({max_level})"
        )

    lines: list[str] = []
    parents: list[int] = []
    for heading in _find_headings(text):
        if not min_level <= heading.level <= max_level:
            continue
        while parents and parents[-1] >= heading.level:
            parents.pop()
        lines.append(f"{'  ' * len(parents)}- [{heading.text}](#{heading.anchor})\n")
        parents.append(heading.level)
    return "\n" + "".join(lines)


def _find_headings(text: str) -> list[_Heading]:
    """
    Get all headings outside of code and comments, in order.
    """
    masked, _ = mask_fences(text)
    code_masked = mask_inline_code(masked)
    for match in _COMMENT_RE.finditer(code_masked):
        # those within a line are handled along with the heading's other formatting
        if "\n" in match.group():
            start, end = match.span()
            masked = masked[:start] + blank(match.group()) + masked[end:]

    found: list[tuple[int, int, str]] = []
    for match in _HEADING_RE.finditer(masked):
        line = masked[match.end() :].split("\n", 1)[0]
        content = _CLOSING_HASHES_RE.sub("", line)
        found.append((match.start(), len(match["hashes"]), content))
    for match in _SETEXT_HEADING_RE.finditer(masked):
        content, underline = match.group().split("\n")
        # otherwise the underline may be a thematic break, e.g. following a list
        previous = "".join(masked[: match.start()].split("\n")[-2:-1])
        is_paragraph = not _COMMENT_RE.sub("", previous).strip() or _HEADING_RE.match(
            previous
        )
        if is_paragraph and not FENCE_RE.fullmatch(content):
            found.append((match.start(), 1 if "=" in underline else 2, content))

    labels = {
        _normalize_label(match["label"])
        for match in _LINK_DEFINITION_RE.finditer(masked)
    }
    headings: list[_Heading] = []
    anchors: dict[str, int] = {}
    for _, level, content in sorted(found):
        link_text, plain_text = _convert_heading(content.strip(), labels)
        if not plain_text.strip():
            continue
        anchor = _get_anchor(plain_text, anchors)
        headings.append(_Heading(level, link_text, anchor))
    return headings


def _convert_heading(content: str, labels: set[str]) -> tuple[str, str]:
    """
    Get a heading's markdown for use as link text, and its text as rendered.

    :param labels: Normalized labels of link definitions
    """
    code: list[re.Match[str]] = []

    def stash_code(match: re.Match[str]) -> str:
        code.append(match)
        return f"\0{len(code) - 1}\0"

    def replace_link(match: re.Match[str]) -> str:
        if match["target"] is None:
            label = restore_code(match["label"] or match["text"], re.Match.group)
            if _normalize_label(label) not in labels:
                return match.group()
        return "" if match["image"] else match["text"]

    def get_code_text(match: re.Match[str]) -> str:
        text = match["code"]
        is_padded = text.startswith(" ") and text.endswith(" ") and text.strip()
        return text[1:-1] if is_padded else text

    def restore_code(text: str, convert: Callable[[re.Match[str]], str]) -> str:
        return re.sub("\0(\\d+)\0", lambda m: convert(code[int(m[1])]), text)

    text = INLINE_CODE_RE.sub(stash_code, content)
    text = _COMMENT_RE.sub("", text)
    # second pass is for images within links
    for _ in range(2):
        text = _HEADING_LINK_RE.sub(replace_link, text)
    text = _HTML_TAG_RE.sub("", _AUTOLINK_RE.sub(r"\1", text))

    # escape characters which could end the link text or pair up with others
    link_text = re.sub(r"(?<!\\)[\[\]]", r"\\\g<0>", text)
    link_text = re.sub(r"\\?`", "&#96;", link_text)

    plain_text = html.unescape(_UNDERSCORE_EMPHASIS_RE.sub(r"\g<text>", text))
    return (
        restore_code(link_text, re.Match.group).strip(),
        restore_code(plain_text, get_code_text),
    )


def _get_anchor(text: str, anchors: dict[str, int]) -> str:
    """
    Get the anchor which GitHub generates for a heading.

    :param anchors: Number of duplicates so far by anchor, which gets updated
    """
    base = "".join(c for c in text.lower() if _is_anchor_char(c)).replace(" ", "-")
    anchor = base
    while anchor in anchors:
        anchors[base] += 1
        anchor = f"{base}-{anchors[base]}"
    anchors[anchor] = 0
    return anchor


def _is_anchor_char(char: str) -> bool:
    # letters, marks (e.g. vowel signs), digits, and connectors such as underscores
    category = unicodedata.category(char)
    return char in " -" or category[0] in "LM" or category in {"Nd", "Nl", "Pc"}


def _normalize_label(label: str) -> str:
    return " ".join(label.split()).casefold()


def _convert_page(text: str, file: str, shift: int) -> str:
    """
    Convert a MyST page to markdown which can be rendered outside of Sphinx, with its
    headings shifted by the given number of levels.
    """
    text = _FRONT_MATTER_RE.sub("", text)
    _check_markers(text, file)
    text, other_text = _convert_blocks(text, file)
    _check_page(other_text, file)

    def shift_heading(match: re.Match[str]) -> str:
        if len(match["hashes"]) + shift > 6:
            raise ConfigError(f"'{file}' has headings which would exceed level 6")
        return match.group() + "#" * shift

    text = _sub_outside_fences(_LABEL_RE, lambda _: "", text)
    text = _sub_outside_fences(_HEADING_RE, shift_heading, text)
    return text.strip("\n")


def _convert_blocks(text: str, file: str) -> tuple[str, str]:
    """
    Strip the markers of a page's examples and descriptions, and make images of examples
    relative to the project root.

    :return: Converted page, and the same without the content between markers
    """
    directory = posixpath.dirname(Path(file).as_posix())

    def convert_image(match: re.Match[str]) -> str:
        path = posixpath.normpath(posixpath.join(directory, match["path"]))
        return f"{match['prefix']}./{path}"

    converted: list[str] = []
    other: list[str] = []
    position = 0
    for start, end in pair_markers(text, file, PAGE_NAMES):
        before = text[position : start.start]
        content = text[start.end : end.start].strip("\n")
        if start.name == EXAMPLE_NAME:
            content = _sub_outside_fences(_EXAMPLE_IMAGE_RE, convert_image, content)
        # without the markers, an image tag would include text on the next line
        separator = "\n" if content and text[end.end :][1:2].strip() else ""
        # keep the indent of the end marker from adding trailing whitespace
        converted += [before.rstrip(" \t"), content.rstrip(), separator]
        other.append(before)
        position = end.end
    rest = text[position:]
    return "".join([*converted, rest]), "".join([*other, rest])


def _check_markers(text: str, file: str):
    """
    Raise an error if the page has markers other than those allowed in pages.
    """
    lines, closed = mask_fences(text)
    if not closed:
        raise ConfigError(f"'{file}' has an unclosed code block")
    for match in MARKER_RE.finditer(mask_inline_code(lines)):
        if not re.match(rf"(?:{'|'.join(PAGE_NAMES)})-(?:start|end)\b", match["body"]):
            raise ConfigError(f"'{file}' can't contain marker '{match.group()}'")


def _check_page(text: str, file: str):
    """
    Raise an error if the page has content which can't be included.
    """
    masked = mask_inline_code(mask_fences(text)[0])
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
    masked, _ = mask_fences(text)
    output: list[str] = []
    position = 0
    for match in pattern.finditer(masked):
        output += [text[position : match.start()], repl(match)]
        position = match.end()
    return "".join([*output, text[position:]])


_TOC_NAME = "toc"
"""
Name of the table of contents block, which is rendered after those in `_HANDLERS`.
"""

_HANDLERS: dict[str, Callable[[_Context, dict[str, str]], str]] = {
    "badges": _render_badges_block,
    DESCRIPTION_NAME: _render_description_block,
    "include": _render_include_block,
    "documentation": _render_documentation_block,
}
"""
Functions rendering the content between markers, by name.
"""
