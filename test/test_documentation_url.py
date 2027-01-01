"""
Test the documentation link in `pyproject.toml` and `README.md`.
"""

import tomllib
from dataclasses import replace
from pathlib import Path

import pytest

from pyprojkit import (
    ConfigError,
    DocConfig,
    DocsWorkflowConfig,
    GitHubConfig,
    ProjectConfig,
    SphinxConfig,
    ToolsConfig,
    create_recommended_tools,
    sync,
)
from pyprojkit.sync import render

URL = "https://docs.example.com/"
START = "<!-- pyprojkit-documentation-start -->"
END = "<!-- pyprojkit-documentation-end -->"


@pytest.fixture
def config(config: ProjectConfig) -> ProjectConfig:
    return replace(
        config,
        documentation_url=URL,
        process_readme=True,
        tools=replace(config.tools, doc=DocConfig(sphinx=SphinxConfig())),
    )


def test_defaults():
    assert not ToolsConfig().project_metadata
    assert create_recommended_tools().project_metadata


@pytest.mark.parametrize(
    "repo, url",
    [
        ("Me/My.Repo", "https://me.github.io/My.Repo/"),
        ("Me/me.github.io", "https://me.github.io/"),
    ],
)
def test_inferred_url(config: ProjectConfig, repo: str, url: str):
    github = GitHubConfig(repo=repo, docs_workflow=DocsWorkflowConfig())
    config = replace(config, documentation_url=None, github=github)
    assert config.resolved_documentation_url == url
    assert replace(config, documentation_url=URL).resolved_documentation_url == URL

    config = replace(config, github=GitHubConfig(repo=repo))
    assert config.resolved_documentation_url is None
    assert replace(config, github=None).resolved_documentation_url is None


@pytest.mark.parametrize("url", ["", "docs.example.com", "https://a b", "https://a>"])
def test_invalid_url(config: ProjectConfig, url: str):
    with pytest.raises(ConfigError, match="Invalid documentation_url"):
        replace(config, documentation_url=url)


@pytest.mark.parametrize("tomlsort", [True, False])
@pytest.mark.parametrize(
    "urls, expected",
    [
        ("", {"Documentation": URL}),
        ('[project.urls]\nhomepage = "h"\n', {"homepage": "h", "Documentation": URL}),
        ('[project.urls]\ndocumentation = "old"  # note\n', {"documentation": URL}),
        ('[project.urls]\nDocs = "old"\na = "b"\n', {"Docs": URL, "a": "b"}),
        ('urls = {homepage = "h", Docs = "old"}\n', {"homepage": "h", "Docs": URL}),
        ('urls.homepage = "h"\n', {"homepage": "h", "Documentation": URL}),
        ('urls.a = "b"\nurls.docs = "old"\n', {"a": "b", "docs": URL}),
    ],
)
def test_pyproject(config: ProjectConfig, tomlsort: bool, urls: str, expected: dict):
    if not tomlsort:
        config = replace(config, tools=replace(config.tools, formatting=None))
    text = f'[project]\nname = "a"\n{urls}\n[tool.custom]\na = 1\n'

    result = render(config, text)
    assert render(config, result) == result
    data = tomllib.loads(result)
    assert data["project"]["urls"] == expected
    assert data["project"]["name"] == "a"
    assert data["tool"]["custom"] == {"a": 1}
    lines = [line for line in result.splitlines() if URL in line]
    assert len(lines) == 1
    assert lines[0].endswith("# pyprojkit-managed")

    # removed once no longer configured
    data = tomllib.loads(render(replace(config, documentation_url=None), result))
    others = {key: value for key, value in expected.items() if value != URL}
    assert data["project"].get("urls", {}) == others


def test_pyproject_unmanaged(config: ProjectConfig):
    """
    An existing link is left alone if disabled or not configured.
    """
    text = '[project]\n[project.urls]\ndocs = "old"\n'
    disabled = replace(config, tools=replace(config.tools, project_metadata=False))
    for other in (disabled, replace(config, documentation_url=None)):
        assert tomllib.loads(render(other, text))["project"]["urls"] == {"docs": "old"}


def test_pyproject_dynamic(config: ProjectConfig):
    text = '[project]\ndynamic = ["urls"]\n'
    with pytest.raises(ConfigError, match="'urls' can't be managed"):
        render(config, text)
    render(replace(config, tools=replace(config.tools, project_metadata=False)), text)


def test_readme(project: Path, config: ProjectConfig):
    """
    The link is inserted whether or not `pyproject.toml` is updated.
    """
    config = replace(config, tools=replace(config.tools, project_metadata=False))
    readme = project / "README.md"
    readme.write_text(f"{START}\n{END}\n")
    assert sync(config, project, check=True) is False
    sync(config, project)
    assert readme.read_text() == (
        f"{START}\nView the full documentation here: <{URL}>\n{END}\n"
    )
    assert sync(config, project, check=True) is True


@pytest.mark.parametrize(
    "start, error",
    [
        (START, "requires ProjectConfig.documentation_url"),
        ("<!-- pyprojkit-documentation-start a=1 -->", "doesn't take parameters"),
    ],
)
def test_invalid_markers(project: Path, config: ProjectConfig, start: str, error: str):
    config = replace(config, documentation_url=None)
    (project / "README.md").write_text(f"{start}\n{END}\n")
    with pytest.raises(ConfigError, match=error):
        sync(config, project)
