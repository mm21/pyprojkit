from dataclasses import replace
from pathlib import Path

import pytest

from pyprojkit import ConfigError, ProjectConfig, sync
from pyprojkit.skill import render_skill

END = "<!-- pyprojkit-include-end -->"

PAGE = """\
---
title: Page
---
(my-page)=
# Page

See [other](#other), [site](https://example.com), and `(label)=`.

(section)=
## Section

```bash
# comment
(label)=
```

1. Step

   ~~~markdown
   <!-- pyprojkit-badges-start -->
   ```{note}
   ~~~

Use `<!-- pyprojkit-include-end -->`, `{ref}` and `[x](page.md)`.
"""

INCLUDED = """\
## Page

See [other](#other), [site](https://example.com), and `(label)=`.

### Section

```bash
# comment
(label)=
```

1. Step

   ~~~markdown
   <!-- pyprojkit-badges-start -->
   ```{note}
   ~~~

Use `<!-- pyprojkit-include-end -->`, `{ref}` and `[x](page.md)`.
"""


@pytest.fixture
def config(config: ProjectConfig) -> ProjectConfig:
    return replace(config, process_readme=True)


@pytest.fixture
def readme(project: Path) -> Path:
    (project / "doc").mkdir()
    return project / "README.md"


def test_include(project: Path, readme: Path, config: ProjectConfig):
    page = project / "doc" / "page.md"
    page.write_text(PAGE)
    fragment = project / "doc" / "fragment.md"
    fragment.write_text("Text\n")

    start = _start('file="doc/page.md" level=2')
    fragment_start = _start("file=doc/fragment.md")
    readme.write_text(
        f"# Title\n\n{start}\nold\n{END}\n\nKept\n\n{fragment_start}\n{END}\n"
    )
    assert sync(config, project, check=True) is False
    sync(config, project)
    expected = (
        f"# Title\n\n{start}\n{INCLUDED}{END}\n\n"
        f"Kept\n\n{fragment_start}\nText\n{END}\n"
    )
    assert readme.read_text() == expected
    assert sync(config, project, check=True) is True

    # out of date if a source changes
    fragment.write_text("")
    assert sync(config, project, check=True) is False
    sync(config, project)
    assert readme.read_text() == expected.replace("Text\n", "")

    # left alone when disabled
    fragment.write_text("Text\n")
    content = readme.read_text()
    sync(replace(config, process_readme=False), project)
    assert readme.read_text() == content


@pytest.mark.parametrize(
    "content",
    [
        "",
        "# Title\n\n<!-- other comment -->\n",
        "`<!-- pyprojkit-include-start -->`\n",
        "```\n<!-- pyprojkit-foo -->\n```\n",
        "> ````\n> ```\n> <!-- pyprojkit-foo -->\n> ````\n",
    ],
)
def test_no_markers(project: Path, readme: Path, config: ProjectConfig, content: str):
    readme.write_text(content)
    sync(config, project)
    assert readme.read_text() == content
    assert sync(config, project, check=True) is True


@pytest.mark.parametrize(
    "content, error",
    [
        ("<!-- pyprojkit-foo-start -->\n", "invalid marker"),
        ("<!-- pyprojkit-include -->\n", "invalid marker"),
        ('<!-- pyprojkit-include-start file="a -->\n', "invalid marker"),
        (f"{END}\n", "no start marker"),
        ("<!-- pyprojkit-include-start file=doc/page.md -->\n", "no end marker"),
        (
            f"<!-- pyprojkit-badges-start -->\n<!-- pyprojkit-include-start -->\n{END}",
            "no end marker before",
        ),
        (
            f"<!-- pyprojkit-badges-start -->\n{END}",
            "no start marker",
        ),
        (
            "<!-- pyprojkit-badges-start -->\n<!-- pyprojkit-badges-end -->\n" * 2,
            "only be inserted once",
        ),
        (
            "<!-- pyprojkit-badges-start a=1 -->\n<!-- pyprojkit-badges-end -->",
            "don't take parameters",
        ),
        (
            "<!-- pyprojkit-include-start -->\n<!-- pyprojkit-include-end a=1 -->",
            "doesn't take parameters",
        ),
        (f"<!-- pyprojkit-include-start --> text\n{END}", "end of a line"),
        (f"text <!-- pyprojkit-include-start -->\n{END}", "its own line"),
        (f"<!-- pyprojkit-include-start -->\n{END}", "requires a 'file'"),
        (f"<!-- pyprojkit-include-start file=a file=b -->\n{END}", "duplicate"),
        (f"<!-- pyprojkit-include-start file=a foo=1 -->\n{END}", "parameters: foo"),
        (f"<!-- pyprojkit-include-start file=a level=7 -->\n{END}", "from 1 to 6"),
        (f"<!-- pyprojkit-include-start file=a -->\n{END}", "not found"),
        (f"<!-- pyprojkit-include-start file=../a -->\n{END}", "within the project"),
        (f"<!-- pyprojkit-include-start file=/a -->\n{END}", "within the project"),
    ],
)
def test_invalid_markers(
    project: Path, readme: Path, config: ProjectConfig, content: str, error: str
):
    pyproject = (project / "pyproject.toml").read_text()
    readme.write_text(content)
    with pytest.raises(ConfigError, match=error):
        sync(config, project)
    # nothing written
    assert readme.read_text() == content
    assert (project / "pyproject.toml").read_text() == pyproject


@pytest.mark.parametrize(
    "content, error",
    [
        ("##### Heading\n", "exceed level 6"),
        ("Heading\n===\n", "must use '#'"),
        ("```\ncode\n", "unclosed code block"),
        (f"{END}\n", "can't contain marker"),
        ("```{note}\nText\n```\n", "MyST syntax"),
        (":::{note}\nText\n:::\n", "MyST syntax"),
        ("See {ref}`page`\n", "MyST syntax"),
        ("[page](page.md)\n", "link.*'page.md'"),
        ("[page](project:page.md)\n", "link.*'project:page.md'"),
        ("![image](<image.png>)\n", "link.*'image.png'"),
        ("[page]\n\n[page]: ../page.md\n", "link.*'../page.md'"),
        ('<img src="image.png">\n', "link.*'image.png'"),
    ],
)
def test_invalid_page(
    project: Path, readme: Path, config: ProjectConfig, content: str, error: str
):
    (project / "doc" / "page.md").write_text(content)
    readme.write_text(f"{_start('file=doc/page.md level=3')}\n{END}\n")
    with pytest.raises(ConfigError, match=error):
        sync(config, project)


def test_skill(config: ProjectConfig):
    text = "edit the file named in its start marker"
    assert text in render_skill(config)
    assert text not in render_skill(replace(config, process_readme=False))


def _start(params: str) -> str:
    return f"<!-- pyprojkit-include-start {params} -->"
