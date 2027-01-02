import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
import yamlcore

from pyprojkit import (
    ConfigError,
    CoverageReportConfig,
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
            "on": {
                "push": {"paths": ("src/**", "test/**")},  # written as a list
                "schedule": [{"cron": "0 0 * * 0"}],
            },
            "jobs": {"preflight": {"timeout-minutes": 30}},
        },
    )
    workflow = _load(config, preflight_workflow=preflight_config)[
        "pyprojkit-preflight.yml"
    ]
    assert workflow["on"] == {
        "push": {
            "branches": ["main", "release/*"],
            "paths": ["src/**", "test/**"],
        },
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


def test_release_workflow_deploy_key(config: ProjectConfig):
    def load(**kwargs: Any) -> tuple[str, dict[str, Any]]:
        workflows = {"release_workflow": ReleaseWorkflowConfig(**kwargs)}
        name = "pyprojkit-release.yml"
        return _render(config, **workflows)[name], _load(config, **workflows)[name]

    default_text, default = load()
    assert load(use_deploy_key=False)[0] == default_text
    assert "secrets." not in default_text and "ssh-key" not in default_text

    _, workflow = load(use_deploy_key=True)
    secret = "${{ secrets.PYPROJKIT_DEPLOY_KEY }}"
    check, checkout, *others = workflow["jobs"]["release"]["steps"]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"] == {"fetch-depth": 0, "ssh-key": secret}
    assert check["env"] == {"DEPLOY_KEY": secret}
    assert "${{" not in check["run"]

    # everything else is the same, including permissions and GH_TOKEN
    default_checkout, *default_others = default["jobs"]["release"]["steps"]
    assert others == default_others
    assert others[-1]["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert default_checkout["with"] == {"fetch-depth": 0}
    workflow["jobs"] = default["jobs"]
    assert workflow == default


@pytest.mark.skipif(sys.platform == "win32", reason="requires bash")
def test_deploy_key_check(config: ProjectConfig):
    workflow = _load(
        config, release_workflow=ReleaseWorkflowConfig(use_deploy_key=True)
    )
    script = workflow["pyprojkit-release.yml"]["jobs"]["release"]["steps"][0]["run"]

    def run(key: str) -> tuple[int, str]:
        result = subprocess.run(
            ["bash", "-e", "-c", script],
            env={**os.environ, "DEPLOY_KEY": key},
            capture_output=True,
            text=True,
        )
        return result.returncode, result.stdout + result.stderr

    code, output = run("")
    assert code == 1
    assert output.startswith("::error::Secret PYPROJKIT_DEPLOY_KEY is missing")
    assert len(output.splitlines()) == 1
    # never prints the key
    assert run("dummy\nkey") == (0, "")


@pytest.mark.parametrize("value", ["dummy-key", "", 1, None])
def test_deploy_key_invalid(value: Any):
    with pytest.raises(ConfigError, match="must be True or False") as exc_info:
        ReleaseWorkflowConfig(use_deploy_key=value)
    assert "dummy-key" not in str(exc_info.value)


def test_setup_steps(config: ProjectConfig):
    """
    Setup steps are added to each job which checks out the project, after installing uv
    and before anything else.
    """
    workflows: dict[str, Any] = {
        "preflight_workflow": PreflightWorkflowConfig(extra_os=("macos-latest",)),
        "release_workflow": ReleaseWorkflowConfig(use_deploy_key=True),
        "docs_workflow": DocsWorkflowConfig(),
    }
    packages = ["libz1", "g++", "liba1:arm64", "bar=1:2.0~rc1-3", "baz/noble-backports"]
    apt = (
        "sudo apt-get update && sudo apt-get install -y --no-install-recommends "
        "libz1 g++ liba1:arm64 bar=1:2.0~rc1-3 baz/noble-backports"
    )
    raw = [
        {"uses": "some/action@v1", "with": {"key": "value"}},
        {"if": "runner.os == 'macOS'", "run": "first\nsecond\n"},
    ]

    def get_jobs(**kwargs: Any) -> dict[str, dict[str, Any]]:
        loaded = _load(config, **workflows, **kwargs)
        return {
            name: job
            for workflow in loaded.values()
            for name, job in workflow["jobs"].items()
        }

    default = get_jobs()
    assert set(default) == {"preflight", "test", "release", "build", "deploy"}

    for kwargs, apt_steps, raw_steps in (
        ({"apt_packages": packages}, [{"run": apt}], []),
        ({"setup_steps": raw}, [], raw),
        ({"apt_packages": packages, "setup_steps": raw}, [{"run": apt}], raw),
    ):
        jobs = get_jobs(**kwargs)
        assert jobs.pop("deploy") == default["deploy"]
        for name, job in jobs.items():
            # only jobs on other runners need a condition
            condition = {"if": "runner.os == 'Linux'"} if name == "test" else {}
            added = [*({**condition, **step} for step in apt_steps), *raw_steps]
            steps = list(default[name]["steps"])
            index = next(
                i for i, s in enumerate(steps) if "setup-uv@" in s.get("uses", "")
            )
            steps[index + 1 : index + 1] = added
            assert job == {**default[name], "steps": steps}


def test_setup_steps_default(config: ProjectConfig):
    """
    Nothing changes if there are no setup steps.
    """
    workflows = {"preflight_workflow": PreflightWorkflowConfig()}
    assert _render(config, **workflows) == _render(
        config, **workflows, apt_packages=[], setup_steps=[]
    )
    assert _render(config, **workflows)["pyprojkit-preflight.yml"].endswith(
        "          version: 0.11.6\n"
        "      - run: uv run --locked doit preflight --check\n"
    )


def test_setup_steps_overrides(config: ProjectConfig):
    """
    Overrides are applied last, replacing all steps.
    """
    steps = [{"run": "true"}]
    preflight = PreflightWorkflowConfig(
        overrides={"jobs": {"preflight": {"steps": steps}}}
    )
    workflow = _load(
        config,
        preflight_workflow=preflight,
        apt_packages=["foo"],
        setup_steps=[{"run": "false"}],
    )["pyprojkit-preflight.yml"]
    assert workflow["jobs"]["preflight"]["steps"] == steps


@pytest.mark.parametrize("packages", ["libfoo1", "", {"libfoo1"}, None, 1])
def test_apt_packages_invalid_type(packages: Any):
    with pytest.raises(ConfigError, match="must be a sequence of package names"):
        GitHubConfig(repo="me/pkg", apt_packages=packages)


@pytest.mark.parametrize(
    "package",
    [
        "",
        "a b",
        "foo\n",
        "foo;true",
        "foo&&true",
        "$(true)",
        "`true`",
        "${{ github.token }}",
        "foo>file",
        "foo*",
        "foo=",
        "foo=1.*",
        "foo=~",
        "foo=1/noble",
        "Foo",
        "./foo.deb",
        "-foo",
        "--allow-downgrades",
        "foo-",  # apt-get would remove it
        "foo:",
        1,
    ],
)
def test_apt_packages_invalid(package: Any):
    with pytest.raises(ConfigError, match="Invalid package in apt_packages"):
        GitHubConfig(repo="me/pkg", apt_packages=["valid", package])


@pytest.mark.parametrize("steps", ["run", {"run": "true"}, ["true"], None])
def test_setup_steps_invalid(steps: Any):
    with pytest.raises(ConfigError, match="must be a sequence of mappings"):
        GitHubConfig(repo="me/pkg", setup_steps=steps)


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
    with pytest.raises(ConfigError, match="requires tools.sphinx"):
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
    assert "packages in `GitHubConfig.apt_packages`" in content
    assert "steps to `GitHubConfig.setup_steps`" in content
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
    tools = replace(config.tools, sphinx=SphinxConfig())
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


def test_skill_require_preflight(config: ProjectConfig):
    no_checks = "Don't also require pull requests or status checks"
    bypass = "a separate one which deploy keys can bypass"
    local = "this can't push a new release commit"
    extra_os = "`test (<os>)` checks aren't covered"
    add_key = "gh repo deploy-key add "
    set_secret = 'gh secret set PYPROJKIT_DEPLOY_KEY --repo me/pkg < "$dir/key"'
    ruleset = '"name": "Require preflight"'

    def render(
        use_deploy_key: bool, preflight: PreflightWorkflowConfig | None = None
    ) -> str:
        github = GitHubConfig(
            repo="me/pkg",
            preflight_workflow=preflight,
            release_workflow=ReleaseWorkflowConfig(use_deploy_key=use_deploy_key),
        )
        return render_skill(replace(config, github=github))

    content = render(True, PreflightWorkflowConfig())
    steps = [content.index(step) for step in (add_key, set_secret, ruleset)]
    assert steps == sorted(steps)
    assert bypass in content and local in content
    assert no_checks not in content and extra_os not in content
    assert extra_os in render(True, PreflightWorkflowConfig(extra_os=("macos-latest",)))

    # request is valid once the app's ID is filled in
    body = content.split("--input - <<< '")[1].split("}'\n")[0] + "}"
    request = json.loads(body.replace("'\"$app_id\"'", "123"))
    assert request["bypass_actors"] == [
        {"actor_type": "DeployKey", "actor_id": None, "bypass_mode": "always"}
    ]
    assert request["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"]
    assert request["rules"] == [
        {
            "type": "required_status_checks",
            "parameters": {
                "strict_required_status_checks_policy": False,
                "required_status_checks": [
                    {"context": "preflight", "integration_id": 123}
                ],
            },
        }
    ]

    # steps need both the deploy key and the check to run for pull requests
    for use_deploy_key, preflight in (
        (True, None),
        (True, PreflightWorkflowConfig(pull_request=False)),
        (False, PreflightWorkflowConfig()),
    ):
        content = render(use_deploy_key, preflight)
        for text in (add_key, set_secret, ruleset, local):
            assert text not in content
        assert (bypass in content) is use_deploy_key
        assert (no_checks in content) is not use_deploy_key


def _enable(config: ProjectConfig) -> ProjectConfig:
    """
    Enable all workflows.
    """
    return replace(
        config,
        tools=replace(config.tools, sphinx=SphinxConfig()),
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
