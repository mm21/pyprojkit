"""
GitHub integration: workflows generated under `.github/workflows` upon sync.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .base import ConfigError

__all__ = [
    "GitHubConfig",
    "PreflightWorkflowConfig",
    "ReleaseWorkflowConfig",
    "DocsWorkflowConfig",
]

_REPO_RE = re.compile(r"[\w.-]+/[\w.-]+")


@dataclass(kw_only=True)
class PreflightWorkflowConfig:
    """
    Workflow which runs `doit preflight --check` upon push, written to
    `pyprojkit-preflight.yml`. These are the same checks run by `doit release`.
    """

    branches: Sequence[str] = ("main",)
    """
    Branches for which to run upon push; may be glob patterns.
    """

    pull_request: bool = True
    """
    Whether to also run for pull requests.
    """

    extra_os: Sequence[str] = ()
    """
    Runners on which to additionally run just the tests, e.g. `"macos-latest"`; all
    other checks are only run on Linux.
    """

    env: Mapping[str, str] = field(default_factory=dict)
    """
    Environment variables set for all jobs.
    """

    overrides: Mapping[str, Any] = field(default_factory=dict)
    """
    Content merged into the generated workflow, for any setting not covered above:
    mappings are merged recursively, and other values (including lists) are replaced.
    """


@dataclass(kw_only=True)
class ReleaseWorkflowConfig:
    """
    Manually triggered workflow which runs `doit release --github`, written to
    `pyprojkit-release.yml`. Requires `ToolsConfig.release`, and to publish, the
    workflow to be a trusted publisher of the project on PyPI.
    """

    use_deploy_key: bool = False
    """
    Whether to push the release commit and tag using a deploy key rather than
    `GITHUB_TOKEN`. Rulesets can allow deploy keys to bypass them, so this allows
    requiring status checks on the release branch.

    This only enables use of the key: the private key itself is stored only as a GitHub
    Actions secret named `PYPROJKIT_DEPLOY_KEY`, and must never be put in
    `pyprojconf.py`.
    """

    env: Mapping[str, str] = field(default_factory=dict)
    """
    Environment variables set for all jobs.
    """

    overrides: Mapping[str, Any] = field(default_factory=dict)
    """
    Content merged into the generated workflow; see `PreflightWorkflowConfig.overrides`.
    """

    def __post_init__(self):
        # leave the value out of the message, as it may be a key passed by mistake
        if not isinstance(self.use_deploy_key, bool):
            raise ConfigError(
                "use_deploy_key must be True or False; the key itself must only be "
                "stored as a GitHub Actions secret"
            )


@dataclass(kw_only=True)
class DocsWorkflowConfig:
    """
    Workflow which builds documentation and deploys it to GitHub Pages, written to
    `pyprojkit-docs.yml`. Triggered by `doit release --github`, or manually. Requires
    `ToolsConfig.sphinx`, and the repository's Pages source to be "GitHub Actions".
    """

    env: Mapping[str, str] = field(default_factory=dict)
    """
    Environment variables set for all jobs.
    """

    overrides: Mapping[str, Any] = field(default_factory=dict)
    """
    Content merged into the generated workflow; see `PreflightWorkflowConfig.overrides`.
    """


@dataclass(kw_only=True)
class GitHubConfig:
    """
    GitHub integration. Workflows are opt-in; they require uv as the workflow tool, and
    doit. Any other `pyprojkit-*.yml` workflows are removed upon sync, such as those
    dropped from the configuration.
    """

    repo: str
    """
    Repository as `<owner>/<name>`.
    """

    uv_version: str | None = None
    """
    Exact uv version used by workflows. Defaults to the minimum version allowed by the
    project's `uv_build` requirement, else one bundled with pyprojkit; pinned so that a
    new uv release can't cause the sync check to fail.
    """

    preflight_workflow: PreflightWorkflowConfig | None = None
    release_workflow: ReleaseWorkflowConfig | None = None
    docs_workflow: DocsWorkflowConfig | None = None

    def __post_init__(self):
        if not _REPO_RE.fullmatch(self.repo):
            raise ConfigError(
                f"Invalid GitHub repository, expected '<owner>/<name>': {self.repo!r}"
            )
