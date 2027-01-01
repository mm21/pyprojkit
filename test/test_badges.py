from dataclasses import replace
from pathlib import Path

import pytest

from pyprojkit import (
    BlackConfig,
    ConfigError,
    DocsWorkflowConfig,
    FormattingConfig,
    GitHubConfig,
    IsortConfig,
    PreflightWorkflowConfig,
    ProjectConfig,
    PublishConfig,
    ReleaseConfig,
    ReleaseWorkflowConfig,
    RuffFormatConfig,
    RuffLintConfig,
    SphinxConfig,
    TestConfig,
    ToolsConfig,
    sync,
)

START = "<!-- pyprojkit-badges-start -->"
END = "<!-- pyprojkit-badges-end -->"

PYPI_BADGES = [
    "[![Python versions](https://img.shields.io/pypi/pyversions/fixture-pkg.svg)](https://pypi.org/project/fixture-pkg)",
    "[![PyPI](https://img.shields.io/pypi/v/fixture-pkg?color=%2334D058&label=pypi%20package)](https://pypi.org/project/fixture-pkg)",
]
COVERAGE_BADGE = "[![Coverage](./badges/cov.svg?dummy=8484744)]()"
RUFF_BADGE = "[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)"
BLACK_BADGE = "[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)"

WORKFLOW_URL = "https://github.com/me/pkg/actions/workflows/pyprojkit"
PREFLIGHT_WORKFLOW_BADGE = f"[![Preflight]({WORKFLOW_URL}-preflight.yml/badge.svg?branch=main)]({WORKFLOW_URL}-preflight.yml)"
RELEASE_WORKFLOW_BADGE = (
    f"[![Release]({WORKFLOW_URL}-release.yml/badge.svg)]({WORKFLOW_URL}-release.yml)"
)
DOCS_WORKFLOW_BADGE = (
    f"[![Docs]({WORKFLOW_URL}-docs.yml/badge.svg)]({WORKFLOW_URL}-docs.yml)"
)


def test_readme(project: Path, config: ProjectConfig):
    config = replace(config, process_readme=True, github=GitHubConfig(repo="me/pkg"))
    readme = project / "README.md"
    pyproject = (project / "pyproject.toml").read_text()

    # nothing written if the README is missing
    with pytest.raises(ConfigError, match="README.md"):
        sync(config, project)
    assert (project / "pyproject.toml").read_text() == pyproject

    # start marker may follow another badge
    readme.write_text(f"# Title\n\n[other] {START}\n{END}\n\nText\n")
    assert sync(config, project, check=True) is False
    sync(config, project)
    badges = "\n".join([*PYPI_BADGES, COVERAGE_BADGE, RUFF_BADGE])
    assert readme.read_text() == (
        f"# Title\n\n[other] {START}\n{badges} {END}\n\nText\n"
    )
    assert sync(config, project, check=True) is True

    # left alone when disabled
    content = readme.read_text()
    sync(replace(config, process_readme=False, tools=ToolsConfig()), project)
    assert readme.read_text() == content

    # emptied if none apply
    sync(replace(config, tools=ToolsConfig()), project)
    assert readme.read_text() == f"# Title\n\n[other] {START}\n{END}\n\nText\n"


@pytest.mark.parametrize(
    "tools, expected",
    [
        (ToolsConfig(publish=PublishConfig()), PYPI_BADGES),
        (ToolsConfig(release=ReleaseConfig()), PYPI_BADGES),
        (ToolsConfig(test=TestConfig()), [COVERAGE_BADGE]),
        (
            ToolsConfig(formatting=FormattingConfig(formatters=(BlackConfig(),))),
            [BLACK_BADGE],
        ),
        (ToolsConfig(formatting=FormattingConfig(formatters=(IsortConfig(),))), []),
        (
            ToolsConfig(
                formatting=FormattingConfig(
                    formatters=(RuffLintConfig(), RuffFormatConfig())
                )
            ),
            [RUFF_BADGE],
        ),
    ],
)
def test_tools(
    project: Path, config: ProjectConfig, tools: ToolsConfig, expected: list[str]
):
    assert _sync_badges(replace(config, tools=tools), project) == expected


def test_workflows(project: Path, config: ProjectConfig):
    github = GitHubConfig(
        repo="me/pkg",
        preflight_workflow=PreflightWorkflowConfig(branches=("release/*", "main")),
        release_workflow=ReleaseWorkflowConfig(),
        docs_workflow=DocsWorkflowConfig(),
    )
    config = replace(
        config,
        tools=replace(config.tools, sphinx=SphinxConfig()),
        github=github,
    )
    assert _sync_badges(config, project) == [
        *PYPI_BADGES,
        COVERAGE_BADGE,
        RUFF_BADGE,
        PREFLIGHT_WORKFLOW_BADGE,
        RELEASE_WORKFLOW_BADGE,
        DOCS_WORKFLOW_BADGE,
    ]

    # only configured workflows have badges
    github = replace(github, preflight_workflow=None, docs_workflow=None)
    badges = _sync_badges(replace(config, github=github), project)
    assert badges[4:] == [RELEASE_WORKFLOW_BADGE]


def test_missing_name(project: Path, config: ProjectConfig):
    path = project / "pyproject.toml"
    path.write_text(path.read_text().replace('name = "fixture-pkg"\n', ""))
    with pytest.raises(ConfigError, match="project.name"):
        _sync_badges(config, project)


def _sync_badges(config: ProjectConfig, project: Path) -> list[str]:
    """
    Sync a README and get the badges inserted.
    """
    readme = project / "README.md"
    readme.write_text(f"{START}\n{END}\n")
    sync(replace(config, process_readme=True), project)
    content = readme.read_text().removeprefix(f"{START}\n")
    return content.removesuffix(f"{END}\n").strip().splitlines()
