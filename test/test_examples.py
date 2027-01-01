import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from pyprojkit import (
    ConfigError,
    ExamplesConfig,
    FormattingConfig,
    ProjectConfig,
    RuffFormatConfig,
    SphinxConfig,
    TaskFactory,
    ToolsConfig,
    sync,
    tasks,
)
from pyprojkit._dodo import get_task_names
from pyprojkit._examples import sync_examples
from pyprojkit._format import format_markdown, format_readme
from pyprojkit._run import get_env
from pyprojkit.skill import render_skill

END = "<!-- pyprojkit-example-end -->"
CONFTEST = 'pytest_plugins = ["pyprojkit.pytest"]\n'

TESTS = '''\
from pathlib import Path

import pytest
from pytest import mark

ROOT = Path.cwd()


@mark.example
def test_basic(
    tmp_path: Path,
):
    """
    Docstring, which isn't shown.
    """
    # comment before code
    text = """\\
first
  second
"""

    def nested():
        return f"""{text}
third"""

    # example: off
    assert Path.cwd() not in (ROOT, tmp_path)
    assert not list(Path().iterdir())
    # example: on

    print(nested())
    Path("doc.md").write_text("# Title\\n\\n```python\\nx = 1\\n```\\n")
    # comment after code


@mark.example
def test_files():
    import sys
    from pathlib import Path

    sys.stdout.write('{"a": 1}\\n')
    Path("out").mkdir()
    Path("out/my-logo.svg").write_text("<svg/>")
    Path("image.png").write_bytes(b"\\x89PNG\\0")
    Path("data.xyz").write_text("a\\r\\nb")
    Path("unused.txt").touch()


@mark.example
def test_parts():
    # example: part first
    x = 1

    # example: part second
    y = x + 1
    # example: off
    assert y == 2


class TestClass:
    @mark.example
    def test_method(self):
        print("method")


@mark.example
def test_other_image():
    Path("image.png").write_bytes(b"\\x89")


def test_unmarked():
    print()


@mark.example
@mark.parametrize("x", [1])
def test_parametrized(x):
    print(x)


@mark.example
def test_skipped():
    pytest.skip("reason")


@mark.example
def test_failed():
    assert False


@mark.example
def test_hidden():
    # example: off
    print()


@mark.example
def test_bad_comment():
    # example: of
    print()


@mark.example
def test_already_on():
    # example: on
    print()


@mark.example
def test_inline_comment():
    print()  # example: off


@mark.example
def test_duplicate_part():
    # example: part a
    print()
    # example: part a
    print()
'''

BASIC_CODE = '''\
```python
# comment before code
text = """\\
first
  second
"""


def nested():
    return f"""{text}
third"""


print(nested())
Path("doc.md").write_text("# Title\\n\\n```python\\nx = 1\\n```\\n")
# comment after code
```'''
# a longer fence is needed, as the code has backticks
BASIC_CODE = BASIC_CODE.replace("```python\n#", "````python\n#")[:-3] + "````"


@pytest.fixture
def examples(project: Path, config: ProjectConfig) -> ProjectConfig:
    (project / "test" / "conftest.py").write_text(CONFTEST)
    (project / "test" / "test_examples.py").write_text(TESTS)
    (project / "README.md").write_text("")
    return replace(config, process_readme=True)


def test_render(project: Path, examples: ProjectConfig):
    """
    Code and output are inserted with the configured languages.
    """
    blocks = [
        (_start("test_basic"), f"{BASIC_CODE}\n\n{_fence('first\n  second\n\nthird')}"),
        (
            _start("test_basic", show="text:doc.md"),
            "````markdown\n# Title\n\n```python\nx = 1\n```\n````",
        ),
        (
            _start("test_basic", show="text[plain]:doc.md"),
            "````text\n# Title\n\n```python\nx = 1\n```\n````",
        ),
        (
            _start(
                "test_files",
                show="stdout[json] text:out/my-logo.svg image:out/my-logo.svg "
                "text:data.xyz text[html]:data.xyz",
            ),
            '```json\n{"a": 1}\n```\n\n```xml\n<svg/>\n```\n\n'
            "![my logo](./assets/examples/out/my-logo.svg)\n\n"
            "```text\na\nb\n```\n\n```html\na\nb\n```",
        ),
        (
            _start("test_files", show="image:image.png", alt="A <b>", width="50%"),
            '<img src="./assets/examples/image.png" alt="A &lt;b&gt;" width="50%">\n',
        ),
        (
            _start("test_files", show="image:image.png", alt="[x]"),
            "![\\[x\\]](./assets/examples/image.png)\n",
        ),
        (_start("test_parts"), "```python\nx = 1\n\ny = x + 1\n```"),
        (_start("test_parts", part="first"), "```python\nx = 1\n```"),
        (_start("test_parts", part="second"), "```python\ny = x + 1\n```"),
        (_start("TestClass::test_method", show="stdout"), _fence("method")),
        (_start("test_parts", show="stdout"), ""),
    ]

    readme = project / "README.md"
    readme.write_text("".join(f"Before\n\n{s}\nold\n{END}\n\n" for s, _ in blocks))
    sync_examples(examples, project)
    expect = "".join(
        f"Before\n\n{s}\n{c}\n{END}\n\n" if c else f"Before\n\n{s}\n{END}\n\n"
        for s, c in blocks
    )
    assert readme.read_text() == expect

    assets = project / "assets" / "examples"
    assert (assets / "image.png").read_bytes() == b"\x89PNG\0"
    assert (assets / "out" / "my-logo.svg").read_text() == "<svg/>"
    assert len([p for p in assets.rglob("*") if p.is_file()]) == 2
    assert not (project / "doc.md").exists()

    # unchanged by another run, or by sync
    sync_examples(examples, project)
    assert readme.read_text() == expect
    sync(examples, project)
    assert readme.read_text() == expect


def test_indent(project: Path, examples: ProjectConfig):
    readme = project / "README.md"
    start = _start("test_parts")
    readme.write_text(f"- Item\n\n  {start}\n  {END}\n")
    expect = (
        f"- Item\n\n  {start}\n  ```python\n  x = 1\n\n  y = x + 1\n  ```\n  {END}\n"
    )
    for _ in range(2):
        sync_examples(examples, project)
        assert readme.read_text() == expect


def test_pages(
    project: Path, examples: ProjectConfig, capsys: pytest.CaptureFixture[str]
):
    """
    Documentation pages are updated, then included in the README without markers and
    with image paths adjusted.
    """
    config = _enable_sphinx(examples)
    page = project / "doc" / "guide" / "page.md"
    page.parent.mkdir(parents=True)
    image_start = _start("test_files", show="image:image.png", width="10")
    svg_start = _start("test_files", show="image:out/my-logo.svg code")
    code_start = _start("test_parts", part="first")
    page.write_text(
        f"# Page\n\n{image_start}\n{END}\nText\n\n{svg_start}\n{END}\n\n"
        f"- Item\n\n  {code_start}\n  {END}\n\n```markdown\n{code_start}\n{END}\n```\n"
    )
    include = '<!-- pyprojkit-include-start file="doc/guide/page.md" level=2 -->'
    include_end = "<!-- pyprojkit-include-end -->"
    readme = project / "README.md"
    readme.write_text(f"{include}\n{include_end}\n")
    assets = project / "doc" / "_static" / "examples"
    assets.mkdir(parents=True)
    (assets / "old.png").touch()

    # can be included before the examples are generated
    sync(config, project)
    assert "pyprojkit-example" not in readme.read_text().split("```markdown")[0]

    sync_examples(config, project)
    assert "has files not used by any example: old.png" in capsys.readouterr().out
    assert (assets / "old.png").exists()
    assert (assets / "image.png").is_file()

    text = page.read_text()
    assert '<img src="../_static/examples/image.png" alt="image" width="10">' in text
    assert "![my logo](../_static/examples/out/my-logo.svg)\n\n```python" in text

    text = readme.read_text()
    assert text.startswith(
        f"{include}\n## Page\n\n"
        '<img src="./doc/_static/examples/image.png" alt="image" width="10">\n\nText\n\n'
        "![my logo](./doc/_static/examples/out/my-logo.svg)\n\n```python\nimport sys\n"
    )
    assert "- Item\n\n  ```python\n  x = 1\n  ```\n\n```markdown\n<!--" in text
    assert sync(config, project, check=True)

    # files outside of the documentation are also updated if included
    other = project / "other.md"
    other.write_text(f"{code_start}\n{END}\n")
    readme.write_text(
        f'<!-- pyprojkit-include-start file="other.md" -->\n{include_end}'
    )
    sync_examples(examples, project)
    assert "x = 1" in other.read_text()
    assert "x = 1" in readme.read_text()


def test_format(project: Path, examples: ProjectConfig):
    """
    Formatting pages and updating their examples don't undo each other, and both leave
    the README consistent with the pages it includes.
    """
    config = _enable_sphinx(examples)
    (project / "test" / "test_examples.py").write_text(
        """\
from pytest import mark


@mark.example
def test_wrapped():
    # fits on one line without the indent
    values = dict(
        first_argument="aaaaaaaaaa", second_argument="bbbbbbbbbb", third="ccccc"
    )
    print(values)
"""
    )
    page = project / "doc" / "page.md"
    page.parent.mkdir()
    page.write_text(
        f"```python\nx  = 1\n```\n\n{_start('test_wrapped', show='code')}\n{END}\n"
    )
    readme = project / "README.md"
    readme.write_text(
        "```python\ny  = 2\n```\n\n"
        '<!-- pyprojkit-include-start file="doc/page.md" -->\n'
        "<!-- pyprojkit-include-end -->\n"
    )
    sync(config, project)

    def run_format():
        # only formatters relevant to Markdown
        assert config.tools.formatting
        formatters = (RuffFormatConfig.create_recommended(),)
        factory = TaskFactory(
            config=replace(
                config,
                tools=replace(
                    config.tools, formatting=FormattingConfig(formatters=formatters)
                ),
            )
        )
        assert (
            tasks._run_actions(tasks._task_actions(factory.create_format_task()))
            is None
        )

    run_format()
    assert "x = 1" in page.read_text()
    assert "x = 1" in readme.read_text()
    assert "y = 2" in readme.read_text()
    assert sync(config, project, check=True)

    sync_examples(config, project)
    content = page.read_text(), readme.read_text()
    for text in content:
        assert 'values = dict(first_argument="aaaaaaaaaa", second' in text

    run_format()
    assert (page.read_text(), readme.read_text()) == content
    sync_examples(config, project)
    assert (page.read_text(), readme.read_text()) == content
    assert sync(config, project, check=True)


def test_format_output(project: Path, examples: ProjectConfig):
    """
    Output which is Python code isn't formatted, unlike the example's code.
    """
    config = _enable_sphinx(examples)
    (project / "test" / "test_examples.py").write_text(
        """\
from pathlib import Path

from pytest import mark


@mark.example
def test_output():
    print('x  = 1')
    Path("out.py").write_text("y  = 1")
"""
    )
    page = project / "doc" / "page.md"
    page.parent.mkdir()
    start = _start("test_output", show="code stdout[python] text:out.py stdout")
    page.write_text(f"- Item\n\n  {start}\n  {END}\n\n```python\nz  = 1\n```\n")
    readme = project / "README.md"
    readme.write_text(
        '<!-- pyprojkit-include-start file="doc/page.md" -->\n'
        "<!-- pyprojkit-include-end -->\n"
    )

    sync_examples(config, project)
    content = page.read_text(), readme.read_text()
    for text in content:
        assert '  print("x  = 1")\n' in text
        for output in ("x  = 1", "y  = 1"):
            assert (
                f"  <!-- fmt: off -->\n  ```python\n  {output}\n  ```\n"
                "  <!-- fmt: on -->\n"
            ) in text
        # not needed for other languages
        assert text.count("fmt: off") == 2
        assert "z = 1" in text

    ruff = ["ruff", "format", "doc"]
    subprocess.run(ruff, cwd=project, env=get_env(), check=True)
    format_readme(config, project)
    assert (page.read_text(), readme.read_text()) == content

    # only added if ruff is used
    sync_examples(
        replace(config, tools=replace(config.tools, formatting=None)), project
    )
    assert "fmt: off" not in page.read_text()


def test_format_excluded(project: Path, config: ProjectConfig):
    """
    Markdown files can be excluded, including the README.
    """
    text = "```python\nx  = 1\n```\n"
    path = Path("README.md")
    pyproject = project / "pyproject.toml"
    original = pyproject.read_text()
    pyproject.write_text(f'{original}\n[tool.ruff]\nextend-exclude = ["*.md"]\n')
    assert format_markdown(config, project, path, text) == text

    pyproject.write_text(original)
    assert format_markdown(config, project, path, text) != text
    # not among the code paths
    assert format_markdown(config, project, Path("other/a.md"), text) == text

    pyproject.write_text(f"{original}\n[tool.ruff]\nextend-exclude = 1\n")
    with pytest.raises(SystemExit, match="ruff failed"):
        format_markdown(config, project, path, text)


def test_page_description(project: Path, examples: ProjectConfig):
    """
    Pages can have both examples and the project's description.
    """
    config = _enable_sphinx(replace(examples, description="Brief"))
    page = project / "doc" / "page.md"
    page.parent.mkdir()
    example = _start("test_parts", part="first")
    start = "<!-- pyprojkit-description-start -->"
    end = "<!-- pyprojkit-description-end -->"
    page.write_text(f"{start}\n{end}\n\n{example}\n{END}\n")
    sync_examples(config, project)
    sync(config, project)
    assert page.read_text() == (
        f"{start}\nBrief\n{end}\n\n{example}\n```python\nx = 1\n```\n{END}\n"
    )


@pytest.mark.parametrize(
    ("params", "match"),
    [
        ({"show": "doc.md"}, r"invalid item 'doc.md' in 'show': must be 'code'"),
        ({"show": "code[python]"}, "'code' doesn't take a language"),
        ({"show": "image[xml]:a.svg"}, "'image' doesn't take a language"),
        ({"show": "stdout:a.txt"}, "'stdout' doesn't take a file"),
        ({"show": "text"}, "'text' requires a file"),
        ({"show": "text:../a.txt"}, "normalized relative path"),
        ({"show": " "}, "nothing to show"),
        ({"show": "text:missing.md"}, "didn't write 'missing.md'"),
        ({"show": "text:image.png", "_test": "test_files"}, "isn't text"),
        ({"show": "text:image.png", "_test": "test_other_image"}, "isn't text"),
        ({"width": "10"}, "doesn't show an image"),
        ({"alt": "x"}, "doesn't show an image"),
        ({"show": "image:a.png", "width": "1em"}, "invalid width '1em'"),
        ({"show": "stdout", "part": "first"}, "doesn't show code"),
        ({"part": "third"}, "has no part 'third'"),
        ({"other": "x"}, "unknown example parameters: other"),
        ({"_test": "test_missing"}, "test_missing' not found"),
        ({"_test": "test_basic::test_x"}, "not found"),
        ({"_test": "TestClass"}, "not found"),
        ({"test": "test/test_none.py::test_x"}, "'test/test_none.py' not found"),
        ({"test": "test/test_examples.py"}, "requires a 'test' parameter"),
        ({"test": "../test_x.py::test_x"}, "normalized relative path"),
        ({"test": "pyproject.toml::test_x"}, "failed to parse"),
        ({"_test": "test_unmarked"}, "must be marked with `@mark.example`"),
        ({"_test": "test_skipped"}, "didn't pass"),
        ({"_test": "test_hidden"}, "has no code to show"),
        ({"_test": "test_bad_comment"}, "invalid comment '# example: of'"),
        ({"_test": "test_already_on"}, "already on"),
        ({"_test": "test_inline_comment"}, "must be on its own line"),
        ({"_test": "test_duplicate_part"}, "duplicate part 'a'"),
        ({"_test": "test_parametrized"}, "can't be parametrized"),
    ],
)
def test_errors(
    project: Path, examples: ProjectConfig, params: dict[str, str], match: str
):
    params = dict(params)
    start = _start(params.pop("_test", "test_parts"), **params)
    text = f"{_start('test_parts')}\n{END}\n\n{start}\n{END}\n"
    (project / "README.md").write_text(text)
    with pytest.raises(ConfigError, match=match):
        sync_examples(examples, project)
    assert (project / "README.md").read_text() == text


def test_failed(project: Path, examples: ProjectConfig):
    """
    Nothing is written if a testcase fails.
    """
    text = "".join(
        f"{_start(t, show=s)}\n{END}\n"
        for t, s in (("test_files", "image:image.png"), ("test_failed", "code"))
    )
    (project / "README.md").write_text(text)
    with pytest.raises(SystemExit, match="pytest failed: rc=1"):
        sync_examples(examples, project)
    assert (project / "README.md").read_text() == text
    assert not (project / "assets").exists()


def test_config_errors(project: Path, examples: ProjectConfig):
    readme = project / "README.md"
    both = [
        _start(t, show="image:image.png") for t in ("test_files", "test_other_image")
    ]
    readme.write_text("".join(f"{s}\n{END}\n" for s in both))
    with pytest.raises(ConfigError, match="'image.png' is written by both"):
        sync_examples(examples, project)

    readme.write_text(f"{_start('test_parts')}\n{END}\n")
    with pytest.raises(ConfigError, match="examples require process_readme"):
        sync_examples(replace(examples, process_readme=False), project)
    with pytest.raises(ConfigError, match="requires tools.examples"):
        sync(replace(examples, tools=replace(examples.tools, examples=None)), project)
    with pytest.raises(ConfigError, match="assets_dir '../x' must be"):
        sync_examples(
            _set_examples(examples, ExamplesConfig(assets_dir="../x")), project
        )

    (project / "test" / "conftest.py").unlink()
    with pytest.raises(ConfigError, match="plugin for examples isn't loaded"):
        sync_examples(examples, project)

    # malformed markers in documentation pages
    config = _enable_sphinx(examples)
    page = project / "doc" / "page.md"
    page.parent.mkdir()
    page.write_text(f"{_start('test_parts')}\n")
    with pytest.raises(ConfigError, match="doc/page.md: .* has no end marker"):
        sync_examples(config, project)
    page.write_text("<!-- pyprojkit-exmaple-start -->\n")
    with pytest.raises(ConfigError, match="doc/page.md: invalid marker"):
        sync_examples(config, project)


def test_assets_dir(project: Path, examples: ProjectConfig):
    readme = project / "README.md"
    readme.write_text(f"{_start('test_files', show='image:image.png')}\n{END}\n")
    sync_examples(
        _set_examples(examples, ExamplesConfig(assets_dir="my images/")), project
    )
    assert "![image](./my%20images/image.png)" in readme.read_text()
    assert (project / "my images" / "image.png").is_file()


def test_no_examples(
    project: Path, config: ProjectConfig, capsys: pytest.CaptureFixture[str]
):
    sync_examples(config, project)
    assert "No examples found" in capsys.readouterr().out


def test_task(
    project: Path,
    examples: ProjectConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    """
    Preflight updates examples, or in check mode fails if their text or images are out
    of date.
    """
    # only the sync, examples and doc steps
    config = replace(
        _enable_sphinx(examples),
        tools=ToolsConfig(
            test=examples.tools.test,
            examples=ExamplesConfig(),
            sphinx=SphinxConfig(source_dir="sphinx"),
        ),
    )
    real_run = tasks.run
    docs: list[str] = []

    def run(cmd: list[str], *args, **kwargs):
        if cmd[0] == "sphinx-build":
            docs.append(page.read_text())
        elif cmd[0] != "pytest":
            real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(tasks, "run", run)
    monkeypatch.setattr(tasks, "_write_coverage_badge", lambda *_: None)
    monkeypatch.setattr(tasks, "_normalize_svg", lambda _: None)

    # not among the code paths; tests may also read files which aren't
    page = project / "sphinx" / "page.md"
    page.parent.mkdir()
    page.write_text(
        f"# Page\n\n{_start('test_input', show='code image:image.png')}\n{END}\n"
    )
    (project / "data").mkdir()
    (project / "data" / "input.txt").write_text("data")
    (project / "other").mkdir()
    (project / "other" / "page.md").write_text("Other\n")
    includes = "".join(
        f'<!-- pyprojkit-include-start file="{file}" -->\n'
        "<!-- pyprojkit-include-end -->\n"
        for file in ("sphinx/page.md", "other/page.md")
    )
    (project / "README.md").write_text(includes)
    test_path = project / "test" / "test_examples.py"
    test_path.write_text(
        """\
import shutil
from pytest import mark

@mark.example
def test_input(pytestconfig):
    # example: off
    shutil.copy(pytestconfig.rootpath / "data/input.txt", "image.png")
    # example: on
    x = 1
"""
    )

    def preflight(check: bool, no_test: bool = False) -> object:
        creator = TaskFactory(config=config, root=project).create_preflight_task()
        action = creator(check=check, no_test=no_test).actions[0]
        result = action.py_callable(*action.args)  # type: ignore[union-attr]
        return getattr(result, "message", None)

    original = page.read_text()
    assert "examples" in get_task_names(config)
    message = preflight(check=True)
    assert (
        "would change README.md, pyproject.toml, "
        "sphinx/_static/examples/image.png, sphinx/page.md"
    ) in str(message)
    assert page.read_text() == original
    assert not (project / "sphinx" / "_static").exists()

    # docs are built from updated pages
    docs.clear()
    assert preflight(check=False) is None
    assert "x = 1" in docs[0]
    assert "x = 1" in (project / "README.md").read_text()
    image = project / "sphinx" / "_static" / "examples" / "image.png"
    assert image.read_text() == "data"
    assert preflight(check=True) is None

    # images are compared, without being edited
    image_error = "would change sphinx/_static/examples/image.png"
    image.write_text("other")
    assert str(preflight(check=True)).endswith(image_error)
    assert image.read_text() == "other"
    image.unlink()
    assert str(preflight(check=True)).endswith(image_error)
    assert not image.exists()
    assert preflight(check=False) is None
    assert preflight(check=True) is None

    # including in a directory which isn't otherwise copied
    config = _set_examples(config, ExamplesConfig(assets_dir="assets/generated"))
    assert preflight(check=False) is None
    assert preflight(check=True) is None
    image = project / "assets" / "generated" / "image.png"
    image.write_bytes(b"\0")
    assert "would change assets/generated/image.png" in str(preflight(check=True))

    # as are code and text
    assert preflight(check=False) is None
    test_path.write_text(test_path.read_text().replace("x = 1", "x = 2"))
    capsys.readouterr()
    assert "would change README.md, sphinx/page.md" in str(preflight(check=True))
    assert "\n+x = 2\n" in capsys.readouterr().out
    assert preflight(check=True, no_test=True) is None


def test_task_disabled(project: Path, config: ProjectConfig):
    for tools in (
        replace(config.tools, examples=None),
        replace(config.tools, test=None),
    ):
        factory = TaskFactory(config=replace(config, tools=tools))
        assert "examples" not in get_task_names(replace(config, tools=tools))
        with pytest.raises(ConfigError, match="tools.(examples|test)"):
            factory.create_examples_task()
        assert "doit examples" not in render_skill(replace(config, tools=tools))
    assert "`uv run doit examples`" in render_skill(config)


def test_plugin(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch):
    """
    Examples run in a temporary directory during normal test runs too.
    """
    # the outer run may itself be recording results
    monkeypatch.delenv("PYPROJKIT_EXAMPLES_RESULTS", raising=False)
    pytester.makeconftest(CONFTEST)
    pytester.makepyfile(
        """
        import sys
        from pathlib import Path
        import pytest

        @pytest.fixture
        def original():
            return Path.cwd()

        @pytest.mark.example
        def test_example(original, capsys):
            assert Path.cwd() != original
            Path("out.txt").touch()
            print("hello")
            sys.stdout.flush()
            assert capsys.readouterr().out == "hello\\n"

        def test_other(original):
            assert Path.cwd() == original
            assert not Path("out.txt").exists()

        @pytest.mark.example
        def test_failed():
            assert False

        def test_restored(original):
            assert Path.cwd() == original
            assert Path(__file__).parent == original
        """
    )
    result = pytester.runpytest_inprocess("--strict-markers")
    result.assert_outcomes(passed=3, failed=1)
    assert not (pytester.path / "out.txt").exists()

    # record results
    results = pytester.mkdir("results")
    monkeypatch.setenv("PYPROJKIT_EXAMPLES_RESULTS", str(results))
    pytester.runpytest_inprocess("-k", "example or failed")
    [stdout] = results.glob("*/stdout.txt")
    assert stdout.read_text() == "hello\n"
    assert (stdout.parent / "files" / "out.txt").is_file()
    assert (results / "collected.json").is_file()


def test_sphinx_build(project: Path, examples: ProjectConfig):
    """
    Generated pages build without warnings, with images resolved.
    """
    pytest.importorskip("myst_parser")
    config = _enable_sphinx(examples)
    doc = project / "doc"
    (doc / "guide").mkdir(parents=True)
    (doc / "conf.py").write_text(
        'extensions = ["myst_parser"]\nmyst_enable_extensions = ["html_image"]\n'
    )
    (doc / "index.md").write_text("# Index\n\n```{toctree}\nguide/page\n```\n")
    starts = [
        _start("test_basic", show="code stdout text:doc.md"),
        _start("test_files", show="stdout[json] text:out/my-logo.svg text:data.xyz"),
        _start("test_files", show="image:out/my-logo.svg"),
        _start("test_files", show="image:image.png", width="20"),
    ]
    (doc / "guide" / "page.md").write_text(
        "# Page\n\n"
        + "\n".join(f"{s}\n{END}\nText {i}\n" for i, s in enumerate(starts))
    )
    sync_examples(config, project)
    subprocess.run(
        [sys.executable, "-m", "sphinx", "-q", "-W", "doc", "html"], check=True
    )
    built = (project / "html" / "guide" / "page.html").read_text()
    assert 'src="../_images/my-logo.svg"' in built
    assert 'src="../_images/image.png"' in built and 'width="20"' in built
    assert all(f"<p>Text {i}</p>" in built for i in range(len(starts)))


def _start(name: str, /, **params: str) -> str:
    params = {"test": f"test/test_examples.py::{name}"} | params
    body = " ".join(f'{key}="{value}"' for key, value in params.items())
    return f"<!-- pyprojkit-example-start {body} -->"


def _fence(text: str) -> str:
    return f"```text\n{text}\n```"


def _enable_sphinx(config: ProjectConfig) -> ProjectConfig:
    return replace(config, tools=replace(config.tools, sphinx=SphinxConfig()))


def _set_examples(config: ProjectConfig, examples: ExamplesConfig) -> ProjectConfig:
    return replace(config, tools=replace(config.tools, examples=examples))
