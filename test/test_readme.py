from dataclasses import replace
from pathlib import Path

import pytest

from pyprojkit import ConfigError, ProjectConfig, sync
from pyprojkit.skill import render_skill

END = "<!-- pyprojkit-include-end -->"
TOC_START = "<!-- pyprojkit-toc-start -->"
TOC_END = "<!-- pyprojkit-toc-end -->"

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
        (f"{TOC_START}\n", "no end marker"),
        (f"{TOC_START}\n{TOC_END}\n" * 2, "toc can only be inserted once"),
        (f"text {TOC_START}\n{TOC_END}", "its own line"),
        (f"{TOC_START} text\n{TOC_END}", "end of a line"),
        (f"{TOC_START}\ntext {TOC_END}", "its own line"),
        (f"<!-- pyprojkit-toc-start foo=1 -->\n{TOC_END}", "toc parameters: foo"),
        (f"<!-- pyprojkit-toc-start min=0 -->\n{TOC_END}", "'min' must be from 1"),
        (f"<!-- pyprojkit-toc-start max=7 -->\n{TOC_END}", "'max' must be from 1"),
        (f"<!-- pyprojkit-toc-start max=a -->\n{TOC_END}", "'max' must be from 1"),
        (f"<!-- pyprojkit-toc-start min=4 max=3 -->\n{TOC_END}", "can't exceed"),
        (f"<!-- pyprojkit-toc-start min=4 -->\n{TOC_END}", "can't exceed"),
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


def test_toc(project: Path, readme: Path, config: ProjectConfig):
    """
    Headings before and after the table of contents and in included files are listed,
    and a single sync is enough.
    """
    page = project / "doc" / "page.md"
    page.write_text(PAGE)
    include = _start("file=doc/page.md level=2")
    before = "# Title\n\n## Before\n\n"
    after = f"\n\n{include}\n{{}}{END}\n\n## After\n"
    # previous content which would affect the result if it was taken into account
    old = "## Before\n\n- [a ` b](#a)\n"
    readme.write_text(f"{before}{TOC_START}\n{old}{TOC_END}{after.format('')}")

    assert sync(config, project, check=True) is False
    sync(config, project)
    toc = (
        "- [Before](#before)\n"
        "- [Page](#page)\n"
        "  - [Section](#section)\n"
        "- [After](#after)\n"
    )
    content = f"{before}{TOC_START}\n{toc}{TOC_END}{after.format(INCLUDED)}"
    assert readme.read_text() == content
    assert sync(config, project, check=True) is True
    sync(config, project)
    assert readme.read_text() == content

    # updated in the same sync as the file it was included from
    page.write_text("# Page\n\n## New\n")
    sync(config, project)
    assert toc.replace("Section](#section", "New](#new") in readme.read_text()
    assert sync(config, project, check=True) is True


@pytest.mark.parametrize(
    "params, content, toc",
    [
        # no matching headings
        ("", "", ""),
        ("", "# A\n\n#### B\n\n##\n\n#C\n", ""),
        # level ranges
        ("", "# A\n## B\n### C\n#### D\n", "- [B](#b)\n  - [C](#c)\n"),
        ("min=1 max=1", "# A\n## B\n# C\n", "- [A](#a)\n- [C](#c)\n"),
        ("max=2", "# A\n## B\n### C\n", "- [B](#b)\n"),
        (
            "min=1 max=6",
            "# A\n## B\n### C\n#### D\n##### E\n###### F\n",
            "- [A](#a)\n  - [B](#b)\n    - [C](#c)\n      - [D](#d)\n"
            "        - [E](#e)\n          - [F](#f)\n",
        ),
        # skipped levels
        (
            "max=4",
            "### A\n## B\n#### C\n### D\n#### E\n## F\n",
            "- [A](#a)\n- [B](#b)\n  - [C](#c)\n  - [D](#d)\n    - [E](#e)\n"
            "- [F](#f)\n",
        ),
        # duplicates, including of headings which aren't listed
        (
            "",
            "# A\n## A\n#### A\n## a!\n## A 1\n",
            "- [A](#a-1)\n- [a!](#a-3)\n- [A 1](#a-1-1)\n",
        ),
        # code blocks and comments
        (
            "",
            "```bash\n## A\n```\n\n- B\n\n  ~~~\n## C\n  ~~~\n\n    ## D\n\n"
            "<!--\n## E\n-->\n\n`<!--`\n\n## F\n\n`-->`\n",
            "- [F](#f)\n",
        ),
        # underlined headings, as opposed to thematic breaks
        (
            "min=1",
            "A #\n===\n\nB\n---\n\n- C\n  D\n---\n\n```\n```\n---\n",
            "- [A #](#a-)\n  - [B](#b)\n",
        ),
    ],
)
def test_toc_headings(
    project: Path,
    readme: Path,
    config: ProjectConfig,
    params: str,
    content: str,
    toc: str,
):
    _check_toc(project, readme, config, params, content, toc)


@pytest.mark.parametrize(
    "heading, text, anchor",
    [
        (
            "Syncing `pyproject.toml`",
            "Syncing `pyproject.toml`",
            "syncing-pyprojecttoml",
        ),
        ("`[a](b)` `_c_` `<d>`", "`[a](b)` `_c_` `<d>`", "ab-_c_-d"),
        ("`` `a` ``", "`` `a` ``", "a"),
        ("A - b, c/d: (e)?", "A - b, c/d: (e)?", "a---b-cd-e"),
        ("snake_case", "snake_case", "snake_case"),
        (r"\_\_init\_\_", r"\_\_init\_\_", "__init__"),
        ("**A** _b_ *c* __d_e__", "**A** _b_ *c* __d_e__", "a-b-c-d_e"),
        ("Über Привет 你好 हिन्दी", "Über Привет 你好 हिन्दी", "über-привет-你好-हिन्दी"),
        ("🚀 A", "🚀 A", "-a"),
        ("A &amp; B", "A &amp; B", "a--b"),
        ("A ##", "A", "a"),
        ("A ## \t", "A", "a"),
        ("C#", "C#", "c"),
        ("A [`b` c](https://x.com/a_(b) 'd')", "A `b` c", "a-b-c"),
        ("[A][ref] [Ref][] [ref] [b]", r"A Ref ref \[b\]", "a-ref-ref-b"),
        ("[`code`]", "`code`", "code"),
        ("[![a](b)](c)A", "A", "a"),
        ("<https://x.com>", "https://x.com", "httpsxcom"),
        ('A<a name="b"></a> <!-- c -->', "A", "a-"),
        ("A ` b", "A &#96; b", "a--b"),
        ("A ] b", r"A \] b", "a--b"),
    ],
)
def test_toc_formatting(
    project: Path,
    readme: Path,
    config: ProjectConfig,
    heading: str,
    text: str,
    anchor: str,
):
    content = f"## {heading}\n\n[ref]: https://x.com\n[`code`]: https://x.com\n"
    _check_toc(project, readme, config, "", content, f"- [{text}](#{anchor})\n")


def test_skill(config: ProjectConfig):
    text = "edit the file named in its start marker"
    assert text in render_skill(config)
    assert text not in render_skill(replace(config, process_readme=False))


def _check_toc(
    project: Path,
    readme: Path,
    config: ProjectConfig,
    params: str,
    content: str,
    toc: str,
):
    start = f"<!-- pyprojkit-toc-start {params} -->"
    readme.write_text(f"{start}\n{TOC_END}\n\n{content}")
    sync(config, project)
    assert readme.read_text() == f"{start}\n{toc}{TOC_END}\n\n{content}"
    assert sync(config, project, check=True) is True


def _start(params: str) -> str:
    return f"<!-- pyprojkit-include-start {params} -->"
