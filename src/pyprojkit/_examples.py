"""
Examples in documentation: runs testcases, then inserts their code and output between
`pyprojkit-example-*` marker comments in `README.md` and documentation pages.
"""

from __future__ import annotations

import ast
import hashlib
import html
import io
import json
import os
import posixpath
import re
import tempfile
import tokenize
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from ._format import RUFF_LANGUAGES, format_markdown, uses_ruff
from ._markers import EXAMPLE_NAME, PAGE_NAMES, Marker, pair_markers
from ._readme import find_blocks, find_included_files, render_readme
from ._run import run
from .config.base import ConfigError
from .config.project import ProjectConfig

MARK_NAME = "example"
"""
Name of the pytest marker for examples.
"""

RESULTS_ENV = "PYPROJKIT_EXAMPLES_RESULTS"
"""
Environment variable with the directory to which the pytest plugin writes results.
"""

_COLLECTED_FILE = "collected.json"
_STDOUT_FILE = "stdout.txt"
_FILES_DIR = "files"

_PLAIN = "plain"
_LANGUAGES = {
    ".bash": "bash",
    ".c": "c",
    ".cpp": "cpp",
    ".css": "css",
    ".diff": "diff",
    ".html": "html",
    ".ini": "ini",
    ".js": "javascript",
    ".json": "json",
    ".md": "markdown",
    ".py": "python",
    ".rs": "rust",
    ".rst": "rst",
    ".sh": "bash",
    ".sql": "sql",
    ".svg": "xml",  # not recognized by all highlighters
    ".tex": "latex",
    ".toml": "toml",
    ".ts": "typescript",
    ".xml": "xml",
    ".yaml": "yaml",
    ".yml": "yaml",
}

_ITEM_RE = re.compile(
    r"(?P<kind>code|stdout|text|image)(?:\[(?P<lang>[\w+#.-]+)\])?(?::(?P<file>.+))?"
)
_DIRECTIVE_RE = re.compile(r"#\s*example:\s*(?P<body>.*?)\s*")
_PART_RE = re.compile(r"part\s+(?P<name>[\w-]+)")


@dataclass(frozen=True)
class _Item:
    """
    Item to show, as given by the `show` parameter.
    """

    kind: Literal["code", "stdout", "text", "image"]
    lang: str | None = None
    file: str = ""


@dataclass(frozen=True)
class _Example:
    """
    Parameters of an example's start marker.
    """

    source: str
    """
    File containing the marker, for error messages.
    """

    test: str
    part: str | None
    items: tuple[_Item, ...]
    alt: str | None
    width: str | None


@dataclass(frozen=True)
class _Page:
    """
    File containing examples.
    """

    path: Path
    name: str
    """
    Path relative to the project root.
    """
    text: str
    blocks: list[tuple[Marker, Marker, _Example]]


@dataclass(frozen=True)
class _Line:
    text: str
    part: str | None
    hidden: bool


def sync_examples(config: ProjectConfig, root: Path, test_root: Path | None = None):
    """
    Run the testcases referenced by examples, and update examples in `README.md` and
    documentation pages accordingly. Nothing is written if there's any error.

    :param test_root: Project in which to run tests, if `root` is a partial copy of it
    """
    root = root.resolve()
    test_root = (test_root or root).resolve()

    pages = _find_pages(config, root)
    examples = [example for page in pages for *_, example in page.blocks]
    if not examples:
        print("No examples found")
        return

    # check everything which doesn't require running tests up front
    assets_dir = get_assets_dir(config)
    lines = {example.test: _read_code(root, test_root, example) for example in examples}
    code = {
        example: _render_code(lines[example.test], example)
        for example in examples
        if any(item.kind == "code" for item in example.items)
    }

    images: dict[str, tuple[str, bytes]] = {}
    updated: dict[Path, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        results = Path(tmp)
        tests = list(lines)
        run(["pytest", *tests], cwd=test_root, env={RESULTS_ENV: tmp})
        _check_results(results, tests)

        for page in pages:
            output: list[str] = []
            position = 0
            for start, end, example in page.blocks:
                content = _render_example(
                    example,
                    code.get(example, ""),
                    results,
                    assets_dir,
                    images,
                    keep_output=uses_ruff(config),
                )
                output += [
                    page.text[position : start.end],
                    _indent_block(content, page.text, start),
                ]
                position = end.start
            # as done by the `format` task, which would otherwise undo changes: code has
            # less indent here than in the testcase
            updated[page.path] = format_markdown(
                config,
                root,
                page.path.relative_to(root),
                "".join([*output, page.text[position:]]),
            )

    # update files included in the README
    readme_path = root / "README.md"
    if config.process_readme and readme_path.is_file():
        readme = updated.get(readme_path)
        updated[readme_path] = render_readme(
            config,
            root,
            readme if readme is not None else readme_path.read_text(),
            (root / "pyproject.toml").read_text(),
            updated,
        )

    for path, text in updated.items():
        if path.read_text() != text:
            path.write_text(text)
            print(f"Updated {path.relative_to(root)}")
    if images:
        _write_images(root / assets_dir, {k: v for k, (_, v) in images.items()})


def get_assets_dir(config: ProjectConfig) -> str:
    """
    Get the directory to which images are written, relative to the project root.
    """
    assert config.tools.examples
    sphinx = config.tools.sphinx
    if (assets_dir := config.tools.examples.assets_dir) is None:
        if sphinx:
            return posixpath.join(sphinx.source_dir, "_static/examples")
        return "assets/examples"
    assets_dir = posixpath.normpath(assets_dir)
    if not _is_relative(assets_dir):
        raise ConfigError(
            f"ExamplesConfig.assets_dir '{assets_dir}' must be a directory within the "
            "project"
        )
    return assets_dir


def write_collected(results: Path, collected: dict[str, bool]):
    """
    Write whether each collected testcase is an example, by node ID.
    """
    (results / _COLLECTED_FILE).write_text(json.dumps(collected))


def write_stdout(results: Path, test: str, stdout: str) -> Path:
    """
    Write the output of an example which passed.

    :return: Path to which the directory containing its files should be copied
    """
    path = _get_result_dir(results, test)
    path.mkdir()
    (path / _STDOUT_FILE).write_text(stdout, encoding="utf-8")
    return path / _FILES_DIR


def _find_pages(config: ProjectConfig, root: Path) -> list[_Page]:
    """
    Find files with examples: `README.md`, files it includes, and documentation pages.
    """
    pages: list[_Page] = []
    paths: set[Path] = set()

    readme_path = root / "README.md"
    if readme_path.is_file():
        text = readme_path.read_text()
        if config.process_readme:
            pages.append(
                _create_page(root, readme_path, text, find_blocks(text)),
            )
            paths |= set(find_included_files(root, text))
        elif "pyprojkit-example-" in text and pair_markers(
            text, "README.md", {EXAMPLE_NAME}
        ):
            raise ConfigError("README.md: examples require process_readme")

    sphinx = config.tools.sphinx
    if sphinx:
        source_dir = (root / sphinx.source_dir).resolve()
        paths |= {path for path in source_dir.rglob("*.md") if path.is_file()}

    for path in sorted(paths - {readme_path}):
        text = path.read_text()
        name = path.relative_to(root).as_posix()
        pages.append(
            _create_page(root, path, text, pair_markers(text, name, PAGE_NAMES))
        )
    return [page for page in pages if page.blocks]


def _create_page(
    root: Path, path: Path, text: str, markers: list[tuple[Marker, Marker]]
) -> _Page:
    name = path.relative_to(root).as_posix()
    blocks = [
        (start, end, _parse_example(start, name))
        for start, end in markers
        if start.name == EXAMPLE_NAME
    ]
    return _Page(path, name, text, blocks)


def _parse_example(marker: Marker, source: str) -> _Example:
    params = marker.params
    if unknown := sorted(params.keys() - {"test", "part", "show", "alt", "width"}):
        raise ConfigError(f"{source}: unknown example parameters: {', '.join(unknown)}")

    test = params.get("test", "")
    file, _, name = test.partition("::")
    if not file or not name:
        raise ConfigError(
            f"{source}: '{marker.text}' requires a 'test' parameter such as "
            '"test/test_examples.py::test_name"'
        )
    if not _is_relative(file):
        raise ConfigError(
            f"{source}: '{file}' must be a normalized relative path within the project"
        )

    items = tuple(
        _parse_item(item, source) for item in params.get("show", "code stdout").split()
    )
    if not items:
        raise ConfigError(f"{source}: '{marker.text}' has nothing to show")

    part, width = params.get("part"), params.get("width")
    if part is not None and not any(item.kind == "code" for item in items):
        raise ConfigError(f"{source}: '{marker.text}' has 'part' but doesn't show code")
    if {"alt", "width"} & params.keys() and not any(i.kind == "image" for i in items):
        raise ConfigError(
            f"{source}: '{marker.text}' has 'alt' or 'width' but doesn't show an image"
        )
    if width is not None and not re.fullmatch(r"\d+%?", width):
        raise ConfigError(
            f"{source}: invalid width '{width}', must be a number of pixels or percent"
        )
    return _Example(source, test, part, items, params.get("alt"), width)


def _parse_item(text: str, source: str) -> _Item:
    def error(message: str) -> ConfigError:
        return ConfigError(f"{source}: invalid item '{text}' in 'show': {message}")

    match = _ITEM_RE.fullmatch(text)
    if not match:
        raise error(
            "must be 'code', 'stdout', 'text:<file>' or 'image:<file>', with an "
            "optional language such as 'stdout[json]' or 'text[json]:<file>'"
        )
    kind, lang, file = match["kind"], match["lang"], match["file"]
    if lang and kind in ("code", "image"):
        raise error(f"'{kind}' doesn't take a language")
    if kind in ("code", "stdout"):
        if file:
            raise error(f"'{kind}' doesn't take a file")
        return _Item(kind, lang)  # type: ignore[arg-type]
    if not file:
        raise error(f"'{kind}' requires a file, e.g. '{kind}:<file>'")
    if not _is_relative(file):
        raise error("file must be a normalized relative path")
    return _Item(kind, lang, file)  # type: ignore[arg-type]


def _is_relative(path: str) -> bool:
    return (
        posixpath.normpath(path) == path
        and not posixpath.isabs(path)
        and path.split("/")[0] not in ("..", ".")
    )


def _read_code(root: Path, test_root: Path, example: _Example) -> list[_Line]:
    """
    Get the lines of a testcase's body, with the comments which control what's shown
    removed.
    """
    file, *names = example.test.split("::")
    path = root / file
    if not path.is_file():
        path = test_root / file
    if not path.is_file():
        raise ConfigError(f"{example.source}: test file '{file}' not found")
    source = path.read_text()
    try:
        function = _find_function(ast.parse(source), names)
    except SyntaxError as e:
        raise ConfigError(f"{example.source}: failed to parse '{file}': {e}") from e
    if function is None:
        raise ConfigError(f"{example.source}: test '{example.test}' not found")
    return _parse_body(source, function, example.test)


def _find_function(module: ast.Module, names: list[str]) -> ast.FunctionDef | None:
    node: ast.Module | ast.ClassDef | ast.FunctionDef = module
    for name in names:
        if isinstance(node, ast.FunctionDef):
            return None
        # later definitions replace earlier ones
        found = [
            child
            for child in node.body
            if isinstance(child, (ast.ClassDef, ast.FunctionDef)) and child.name == name
        ]
        if not found:
            return None
        node = found[-1]
    return node if isinstance(node, ast.FunctionDef) else None


def _parse_body(source: str, function: ast.FunctionDef, test: str) -> list[_Line]:
    # split like the tokenizer, unlike `str.splitlines()`
    source_lines = source.split("\n")
    tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))

    # find the first line of the body, including any comments preceding its first
    # statement, and leaving out the docstring
    start = next(
        token.end[0]
        for token in tokens
        if token.type == tokenize.NEWLINE and token.start[0] >= function.lineno
    )
    if ast.get_docstring(function, clean=False) is not None:
        start = function.body[0].end_lineno or start
    indent = function.body[0].col_offset

    # include comments following the last statement
    end = function.end_lineno or start
    comments = {
        token.start[0]: token for token in tokens if token.type == tokenize.COMMENT
    }
    last = end
    while last < len(source_lines):
        text = source_lines[last]
        last += 1
        if text.strip():
            if last not in comments or comments[last].start[1] < indent:
                break
            end = last

    string_lines = _find_string_lines(tokens)
    lines: list[_Line] = []
    part: str | None = None
    parts: set[str] = set()
    hidden = False
    for number in range(start + 1, end + 1):
        text = source_lines[number - 1]
        comment = comments.get(number)
        if comment and (match := _DIRECTIVE_RE.fullmatch(comment.string)):
            location = f"'{test}', line {number}"
            if text.strip() != comment.string.strip():
                raise ConfigError(
                    f"{location}: '{comment.string}' must be on its own line"
                )
            body = match["body"]
            if body in ("off", "on"):
                if hidden == (body == "off"):
                    raise ConfigError(f"{location}: example is already {body}")
                hidden = body == "off"
            elif part_match := _PART_RE.fullmatch(body):
                name = part_match["name"]
                if name in parts:
                    raise ConfigError(f"{location}: duplicate part '{name}'")
                parts.add(name)
                part = name
            else:
                raise ConfigError(
                    f"{location}: invalid comment '{comment.string}', must be "
                    "'# example: off', '# example: on' or '# example: part <name>'"
                )
            # mark where lines were left out
            lines.append(_Line("", part, True))
            continue

        if number not in string_lines:
            # comments may have less indent than the code
            text = text[min(indent, len(text) - len(text.lstrip())) :]
        lines.append(_Line(text, part, hidden))
    return lines


def _find_string_lines(tokens: list[tokenize.TokenInfo]) -> set[int]:
    """
    Get numbers of lines which begin within a string, so have no indent to remove.
    """
    numbers: set[int] = set()
    starts: list[int] = []
    for token in tokens:
        name = tokenize.tok_name[token.type]
        if name == "STRING":
            numbers |= set(range(token.start[0] + 1, token.end[0] + 1))
        elif name in ("FSTRING_START", "TSTRING_START"):
            starts.append(token.start[0])
        elif name in ("FSTRING_END", "TSTRING_END"):
            numbers |= set(range(starts.pop() + 1, token.end[0] + 1))
    return numbers


def _render_code(lines: list[_Line], example: _Example) -> str:
    if example.part is not None:
        if example.part not in {line.part for line in lines}:
            raise ConfigError(
                f"{example.source}: '{example.test}' has no part '{example.part}'"
            )
        lines = [line for line in lines if line.part == example.part]

    output: list[str] = []
    after_hidden = True
    for line in lines:
        if line.hidden:
            after_hidden = True
            continue
        if not line.text.strip() and after_hidden and (not output or not output[-1]):
            # avoid consecutive blank lines where lines were left out
            continue
        after_hidden = False
        output.append(line.text)
    while output and not output[-1].strip():
        output.pop()
    if not output:
        raise ConfigError(f"{example.source}: '{example.test}' has no code to show")
    return "\n".join(output)


def _get_result_dir(results: Path, test: str) -> Path:
    return results / hashlib.sha256(test.encode()).hexdigest()


def _check_results(results: Path, tests: list[str]):
    """
    Raise an error if any testcase didn't run as an example.
    """
    path = results / _COLLECTED_FILE
    if not path.is_file():
        raise ConfigError(
            "The pytest plugin for examples isn't loaded: add "
            '`pytest_plugins = ["pyprojkit.pytest"]` to the top-level conftest.py'
        )
    collected: dict[str, bool] = json.loads(path.read_text())
    for test in tests:
        if test not in collected:
            raise ConfigError(
                f"'{test}' wasn't collected by pytest under this name; examples can't "
                "be parametrized"
            )
        if not collected[test]:
            raise ConfigError(f"'{test}' must be marked with `@mark.{MARK_NAME}`")
        if not _get_result_dir(results, test).is_dir():
            raise ConfigError(f"'{test}' didn't pass, e.g. since it was skipped")


def _render_example(
    example: _Example,
    code: str,
    results: Path,
    assets_dir: str,
    images: dict[str, tuple[str, bytes]],
    *,
    keep_output: bool,
) -> str:
    """
    Render an example's content, adding its images to those given.

    :param keep_output: Whether to prevent ruff from formatting the example's output
    """
    result_dir = _get_result_dir(results, example.test)
    output: list[str] = []
    for item in example.items:
        if item.kind == "code":
            output.append(_render_fence(code, "python"))
        elif item.kind == "stdout":
            stdout = (result_dir / _STDOUT_FILE).read_text(encoding="utf-8")
            if stdout.strip():
                output.append(_render_output(stdout, item.lang or _PLAIN, keep_output))
        else:
            path = result_dir / _FILES_DIR / item.file
            if not path.is_file():
                raise ConfigError(
                    f"{example.source}: '{example.test}' didn't write '{item.file}'"
                )
            data = path.read_bytes()
            if item.kind == "text":
                lang = item.lang or _LANGUAGES.get(path.suffix.lower(), _PLAIN)
                text = _decode(data, example, item.file)
                output.append(_render_output(text, lang, keep_output))
            else:
                test, _ = images.setdefault(item.file, (example.test, data))
                if test != example.test:
                    raise ConfigError(
                        f"{example.source}: image '{item.file}' is written by both "
                        f"'{test}' and '{example.test}'; use different names"
                    )
                output.append(_render_image(example, item.file, assets_dir))

    content = "\n\n".join(output)
    # an HTML tag only ends at a blank line
    return f"{content}\n" if output and example.items[-1].kind == "image" else content


def _decode(data: bytes, example: _Example, file: str) -> str:
    try:
        if b"\0" not in data:
            return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    raise ConfigError(
        f"{example.source}: '{file}' isn't text; use 'image:{file}' to show an image"
    )


def _render_output(text: str, lang: str, keep: bool) -> str:
    """
    Render output of an example, which should be shown as is rather than formatted.
    """
    fence = _render_fence(text, lang)
    if keep and lang in RUFF_LANGUAGES:
        return f"<!-- fmt: off -->\n{fence}\n<!-- fmt: on -->"
    return fence


def _render_fence(text: str, lang: str) -> str:
    # normalize newlines, as they'd be read back from the page
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    longest = max((len(ticks) for ticks in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    # without a language, sphinx would use its default
    return f"{fence}{'text' if lang == _PLAIN else lang}\n{text}\n{fence}"


def _render_image(example: _Example, file: str, assets_dir: str) -> str:
    page_dir = posixpath.dirname(example.source) or "."
    path = quote(posixpath.relpath(posixpath.join(assets_dir, file), page_dir))
    if not path.startswith("../"):
        path = f"./{path}"
    alt = example.alt
    if alt is None:
        alt = re.sub(r"[-_]+", " ", posixpath.splitext(posixpath.basename(file))[0])

    if example.width is not None:
        return f'<img src="{path}" alt="{html.escape(alt)}" width="{example.width}">'
    alt = re.sub(r"[\\\[\]]", r"\\\g<0>", alt)
    return f"![{alt}]({path})"


def _indent_block(content: str, text: str, start: Marker) -> str:
    """
    Get the text between markers, with the same indent as the start marker so it can be
    nested, e.g. in a list item.
    """
    indent = text[text.rfind("\n", 0, start.start) + 1 : start.start]
    lines = [indent + line if line else "" for line in content.split("\n")]
    return "\n".join(["", *(lines if content else []), indent])


def _write_images(assets_dir: Path, images: dict[str, bytes]):
    for file, data in images.items():
        path = assets_dir / file
        if not path.is_file() or path.read_bytes() != data:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            print(f"Updated {os.path.relpath(path)}")

    unused = sorted(
        path.relative_to(assets_dir).as_posix()
        for path in assets_dir.rglob("*")
        if path.is_file() and path.relative_to(assets_dir).as_posix() not in images
    )
    if unused:
        print(
            f"Warning: {os.path.relpath(assets_dir)} has files not used by any example: "
            f"{', '.join(unused)}"
        )
