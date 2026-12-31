from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
import yamlcore

from pyprojkit import (
    ConfigError,
    CoverageReportConfig,
    DocConfig,
    DocsWorkflowConfig,
    GitHubConfig,
    PreflightWorkflowConfig,
    ProjectConfig,
    ReleaseWorkflowConfig,
    SphinxConfig,
    ToolsConfig,
    render_skill,
    sync,
)
from pyprojkit._workflows import DEFAULT_UV_VERSION, render_workflows

WORKFLOWS_PATH = Path(".github") / "workflows"


def test_workflows_sync(project: Path, config: ProjectConfig):
    config = _enable(config)
    assert sync(config, project, check=True) is False
    assert not (project / ".github").exists()

    sync(config, project)
    names = ("pyprojkit-preflight.yml", "pyprojkit-release.yml", "pyprojkit-docs.yml")
    assert {p.name for p in (project / WORKFLOWS_PATH).iterdir()} == set(names)
    assert sync(config, project, check=True) is True

    # hand edits are detected and overwritten
    path = project / WORKFLOWS_PATH / "pyprojkit-preflight.yml"
    content = path.read_text()
    path.write_text("edited")
    assert sync(config, project, check=True) is False
    sync(config, project)
    assert path.read_text() == content

    # unknown workflows with our prefix are removed, leaving others alone
    unknown = project / WORKFLOWS_PATH / "pyprojkit-unknown.yml"
    other = project / WORKFLOWS_PATH / "other.yml"
    unknown.touch()
    other.touch()
    assert sync(config, project, check=True) is False
    assert unknown.exists()
    sync(config, project)
    assert {p.name for p in other.parent.iterdir()} == {*names, other.name}

    # removed when dropped
    sync(replace(config, github=None), project)
    assert list((project / WORKFLOWS_PATH).iterdir()) == [other]


def test_preflight_workflow(config: ProjectConfig):
    preflight_config = PreflightWorkflowConfig(
        branches=("main", "release/*"),
        pull_request=False,
        extra_os=("macos-latest",),
        env={"KEY": "value"},
        overrides={
            "on": {"schedule": [{"cron": "0 0 * * 0"}]},
            "jobs": {"preflight": {"timeout-minutes": 30}},
        },
    )
    workflow = _load(config, preflight_workflow=preflight_config)[
        "pyprojkit-preflight.yml"
    ]
    assert workflow["on"] == {
        "push": {"branches": ["main", "release/*"]},
        "workflow_dispatch": {},
        "schedule": [{"cron": "0 0 * * 0"}],
    }
    assert workflow["env"] == {"KEY": "value"}
    assert (
        "\non:\n"
        in _render(config, preflight_workflow=preflight_config)[
            "pyprojkit-preflight.yml"
        ]
    )

    preflight = workflow["jobs"]["preflight"]
    assert preflight["timeout-minutes"] == 30
    assert preflight["runs-on"] == "ubuntu-latest"
    assert preflight["steps"][-1]["run"] == "uv run --locked doit preflight --check"
    # minimum allowed by the uv_build requirement
    assert preflight["steps"][1]["with"] == {"version": "0.11.6"}

    job = workflow["jobs"]["test"]
    assert job["strategy"]["matrix"] == {"os": ["macos-latest"]}
    assert job["steps"][-1]["run"] == "uv run --locked nox"


def test_uv_version(config: ProjectConfig):
    def get_version(pyproject: str, uv_version: str | None = None) -> str:
        github = GitHubConfig(
            repo="me/pkg",
            uv_version=uv_version,
            preflight_workflow=PreflightWorkflowConfig(),
        )
        text = render_workflows(replace(config, github=github), pyproject)
        workflow = _parse(text["pyprojkit-preflight.yml"])
        return workflow["jobs"]["preflight"]["steps"][1]["with"]["version"]

    other = '[build-system]\nrequires = ["hatchling"]\n'
    assert get_version("") == get_version(other) == DEFAULT_UV_VERSION
    assert get_version(other, uv_version="0.13.0") == "0.13.0"


def test_release_and_docs_workflows(config: ProjectConfig):
    workflows = _load(
        config,
        release_workflow=ReleaseWorkflowConfig(),
        docs_workflow=DocsWorkflowConfig(),
    )
    assert set(workflows) == {"pyprojkit-release.yml", "pyprojkit-docs.yml"}

    release = workflows["pyprojkit-release.yml"]
    assert set(release["on"]) == {"workflow_dispatch"}
    steps = release["jobs"]["release"]["steps"]
    assert steps[0]["with"]["fetch-depth"] == 0
    # inputs aren't interpolated into scripts
    assert not any("${{" in step.get("run", "") for step in steps)

    docs = workflows["pyprojkit-docs.yml"]
    assert docs["jobs"]["build"]["steps"][-1]["with"]["path"] == "__out__/doc/html"
    assert docs["jobs"]["deploy"]["environment"]["name"] == "github-pages"


def test_github_config_invalid(config: ProjectConfig):
    with pytest.raises(ConfigError, match="Invalid GitHub repository"):
        GitHubConfig(repo="https://github.com/me/pkg")

    tools = config.tools
    preflight = GitHubConfig(
        repo="me/pkg", preflight_workflow=PreflightWorkflowConfig()
    )
    with pytest.raises(ConfigError, match="workflow_tool"):
        replace(config, tools=replace(tools, workflow_tool="poetry"), github=preflight)

    release = GitHubConfig(repo="me/pkg", release_workflow=ReleaseWorkflowConfig())
    with pytest.raises(ConfigError, match="requires tools.release"):
        replace(config, tools=replace(tools, release=None), github=release)

    docs = GitHubConfig(repo="me/pkg", docs_workflow=DocsWorkflowConfig())
    with pytest.raises(ConfigError, match="requires tools.doc.sphinx"):
        replace(config, github=docs)

    # no workflows, so no requirements
    replace(config, tools=ToolsConfig(), github=GitHubConfig(repo="me/pkg"))


def test_skill(config: ProjectConfig):
    # releases without GitHub
    content = render_skill(config)
    assert "## GitHub workflows" not in content
    assert "`gh " not in content and "--github" not in content
    assert "uv run doit release --resume v1.2.3" in content
    assert "coverage is below" not in content

    enabled = _enable(config)
    assert enabled.tools.test
    enabled.tools.test.coverage_report = CoverageReportConfig(fail_under=100)
    content = render_skill(enabled)
    assert "## GitHub workflows" in content
    assert "gh workflow run pyprojkit-release.yml -f resume=v1.2.3" in content
    assert "gh workflow run pyprojkit-docs.yml -f ref=<tag>" in content
    assert "uv run doit release --github --dry-run" in content
    assert "coverage is below 100%" in content

    no_release = replace(config, tools=replace(config.tools, release=None))
    assert "## Releases" not in render_skill(no_release)


def test_skill_repo_setup(config: ProjectConfig):
    squash = "gh api -X PATCH repos/me/pkg "
    pages = "gh api -X POST repos/me/pkg/pages -f build_type=workflow"
    publisher = "Owner: `me`, repository: `pkg`, workflow: `pyprojkit-release.yml`"
    protect = "gh api -X POST repos/me/pkg/rulesets "
    no_checks = "Don't also require pull requests or status checks"

    def check(config: ProjectConfig, *expected: str):
        content = render_skill(config)
        assert ("## Initial repo setup" in content) is bool(expected)
        for step in (squash, protect, pages, publisher):
            assert (step in content) is (step in expected)
        for i in range(1, len(expected) + 1):
            assert f"\n{i}. " in content.split("## Initial repo setup")[1]
        assert (no_checks in content) is bool(
            config.github and config.github.release_workflow
        )

    github = GitHubConfig(repo="me/pkg")
    release = replace(github, release_workflow=ReleaseWorkflowConfig())
    docs = replace(github, docs_workflow=DocsWorkflowConfig())
    tools = replace(config.tools, doc=DocConfig(sphinx=SphinxConfig()))
    assert tools.release and tools.publish

    check(config)
    check(replace(config, github=github), squash, protect)
    check(replace(config, github=release), squash, protect, publisher)
    check(
        replace(config, github=release, tools=replace(tools, publish=None)),
        squash,
        protect,
    )
    check(replace(config, github=docs, tools=tools), squash, protect, pages)
    check(
        replace(config, github=docs, tools=replace(tools, release=None)), protect, pages
    )
    check(replace(config, github=github, tools=replace(tools, release=None)), protect)


def _enable(config: ProjectConfig) -> ProjectConfig:
    """
    Enable all workflows.
    """
    return replace(
        config,
        tools=replace(config.tools, doc=DocConfig(sphinx=SphinxConfig())),
        github=GitHubConfig(
            repo="me/pkg",
            preflight_workflow=PreflightWorkflowConfig(),
            release_workflow=ReleaseWorkflowConfig(),
            docs_workflow=DocsWorkflowConfig(),
        ),
    )


def _load(config: ProjectConfig, **workflows: Any) -> dict[str, dict[str, Any]]:
    rendered = _render(config, **workflows)
    return {name: _parse(text) for name, text in rendered.items()}


def _render(config: ProjectConfig, **workflows: Any) -> dict[str, str]:
    config = replace(_enable(config), github=GitHubConfig(repo="me/pkg", **workflows))
    pyproject = '[build-system]\nrequires = ["uv_build>=0.11.6,<0.12.0"]\n'
    return render_workflows(config, pyproject)


def _parse(text: str) -> dict[str, Any]:
    """
    Parse as YAML 1.2, as in 1.1 the `on` key is a boolean.
    """
    return yaml.load(text, Loader=yamlcore.CoreLoader)
