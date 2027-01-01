"""
Test the project's description in `pyproject.toml`, `README.md`, and documentation
pages.
"""

import tomllib
from dataclasses import replace
from pathlib import Path

import pytest

from pyprojkit import (
    ConfigError,
    DocConfig,
    ProjectConfig,
    SphinxConfig,
    ToolsConfig,
    create_recommended_tools,
    sync,
)
from pyprojkit.skill import render_skill
from pyprojkit.sync import render

DESCRIPTION = "Does `something` useful"

DESCRIPTION_START = "<!-- pyprojkit-description-start -->"
DESCRIPTION_END = "<!-- pyprojkit-description-end -->"

EMPTY = f"{DESCRIPTION_START}\n{DESCRIPTION_END}\n"
FILLED = f"{DESCRIPTION_START}\n{DESCRIPTION}\n{DESCRIPTION_END}\n"


@pytest.fixture
def config(config: ProjectConfig) -> ProjectConfig:
    return replace(
        config,
        description=DESCRIPTION,
        process_readme=True,
        tools=replace(config.tools, doc=DocConfig(sphinx=SphinxConfig())),
    )


@pytest.fixture
def page(project: Path) -> Path:
    (project / "README.md").write_text("")
    (project / "doc" / "guide").mkdir(parents=True)
    return project / "doc" / "guide" / "page.md"


def test_defaults():
    assert not ToolsConfig().project_metadata
    assert create_recommended_tools().project_metadata


@pytest.mark.parametrize("description", ["", " ", "a\nb", "a\n"])
def test_invalid_description(config: ProjectConfig, description: str):
    with pytest.raises(ConfigError, match="single, non-empty line"):
        replace(config, description=description)


def test_pyproject(config: ProjectConfig):
    text = '[project]\nname = "a"\ndescription = "old"\n'
    result = render(config, text)
    assert render(config, result) == result
    assert f'description = "{DESCRIPTION}"  # pyprojkit-managed\n' in result

    # removed once no longer configured
    result = render(replace(config, description=None), result)
    assert "description" not in tomllib.loads(result)["project"]


def test_pyproject_unmanaged(config: ProjectConfig):
    """
    Existing fields are left alone if disabled or not configured.
    """
    text = '[project]\ndescription = "old"\n'
    disabled = replace(config, tools=replace(config.tools, project_metadata=False))
    unconfigured = replace(config, description=None)
    for other in (disabled, unconfigured):
        project = tomllib.loads(render(other, text))["project"]
        assert project["description"] == "old"


def test_pyproject_dynamic(config: ProjectConfig):
    text = '[project]\ndynamic = ["description"]\n'
    with pytest.raises(ConfigError, match="'description' can't be managed"):
        render(config, text)
    render(replace(config, tools=replace(config.tools, project_metadata=False)), text)


def test_markers(project: Path, page: Path, config: ProjectConfig):
    """
    A single sync updates the README, pages, and pages included in the README, whether
    or not `pyproject.toml` is updated.
    """
    config = replace(config, tools=replace(config.tools, project_metadata=False))
    readme = project / "README.md"
    include = '<!-- pyprojkit-include-start file="doc/guide/page.md" -->\n'
    include_end = "<!-- pyprojkit-include-end -->\n"
    readme.write_text(f"{EMPTY}\n{include}{include_end}")
    page.write_text(f"# Page\n\n{EMPTY}\nText\n")

    assert sync(config, project, check=True) is False
    assert page.read_text() == f"# Page\n\n{EMPTY}\nText\n"
    sync(config, project)
    assert readme.read_text() == (
        f"{FILLED}\n" f"{include}# Page\n\n{DESCRIPTION}\n\nText\n{include_end}"
    )
    assert page.read_text() == f"# Page\n\n{FILLED}\nText\n"
    assert sync(config, project, check=True) is True


def test_page_without_readme(
    project: Path,
    page: Path,
    config: ProjectConfig,
    capsys: pytest.CaptureFixture[str],
):
    config = replace(config, process_readme=False)
    readme = project / "README.md"
    readme.write_text(EMPTY)
    other = page.with_name("other.md")
    other.write_text(f"`{DESCRIPTION_START}`\n")
    page.write_text(EMPTY)

    sync(replace(config, tools=replace(config.tools, doc=None)), project)
    assert page.read_text() == EMPTY
    capsys.readouterr()
    assert sync(config, project, check=True) is False
    assert "doc/guide/page.md (on disk)" in capsys.readouterr().out
    sync(config, project)
    assert page.read_text() == FILLED
    assert other.read_text() == f"`{DESCRIPTION_START}`\n"
    assert readme.read_text() == EMPTY


def test_included_without_sphinx(project: Path, page: Path, config: ProjectConfig):
    config = replace(config, tools=replace(config.tools, doc=None))
    page.write_text(EMPTY)
    (project / "README.md").write_text(
        "<!-- pyprojkit-include-start file=doc/guide/page.md -->\n"
        "<!-- pyprojkit-include-end -->\n"
    )
    sync(config, project)
    assert page.read_text() == FILLED
    assert DESCRIPTION in (project / "README.md").read_text()


@pytest.mark.parametrize(
    "file, content, error",
    [
        ("README.md", EMPTY, "README.md: .* requires ProjectConfig.description"),
        ("doc/guide/page.md", EMPTY, "page.md: .* requires ProjectConfig.description"),
        (
            "doc/guide/page.md",
            f"<!-- pyprojkit-description-start a=1 -->\n{DESCRIPTION_END}",
            "page.md: description doesn't take parameters",
        ),
        ("doc/guide/page.md", DESCRIPTION_START, "page.md: .* has no end marker"),
    ],
)
def test_invalid_markers(
    project: Path,
    page: Path,
    config: ProjectConfig,
    file: str,
    content: str,
    error: str,
):
    config = replace(config, description=None)
    pyproject = (project / "pyproject.toml").read_text()
    (project / file).write_text(content)
    with pytest.raises(ConfigError, match=error):
        sync(config, project)
    # nothing written
    assert (project / "pyproject.toml").read_text() == pyproject


def test_skill(config: ProjectConfig):
    text = "set by `ProjectConfig.description`"
    assert text in render_skill(config)
    assert text not in render_skill(replace(config, description=None))
