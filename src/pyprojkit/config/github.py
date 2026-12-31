"""
GitHub integration: workflows generated under `.github/workflows` upon sync.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from .base import ConfigError

__all__ = [
    "GitHubConfig",
    "TestWorkflowConfig",
    "ReleaseWorkflowConfig",
    "DocsWorkflowConfig",
]

_REPO_RE = re.compile(r"[\w.-]+/[\w.-]+")


@dataclass(kw_only=True)
class TestWorkflowConfig:
    """
    Workflow which runs `doit preflight --check` upon push, written to
    `pyprojkit-test.yml`.
    """

    __test__ = False  # not a test class, despite its name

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
    `pyprojkit-release.yml`. Requires `ToolsConfig.release`.
    """

    env: Mapping[str, str] = field(default_factory=dict)
    """
    Environment variables set for all jobs.
    """

    overrides: Mapping[str, Any] = field(default_factory=dict)
    """
    Content merged into the generated workflow; see `TestWorkflowConfig.overrides`.
    """


@dataclass(kw_only=True)
class DocsWorkflowConfig:
    """
    Workflow which builds documentation and deploys it to GitHub Pages, written to
    `pyprojkit-docs.yml`. Triggered by `doit release --github`, or manually. Requires
    `DocConfig.sphinx`, and the repository's Pages source to be "GitHub Actions".
    """

    env: Mapping[str, str] = field(default_factory=dict)
    """
    Environment variables set for all jobs.
    """

    overrides: Mapping[str, Any] = field(default_factory=dict)
    """
    Content merged into the generated workflow; see `TestWorkflowConfig.overrides`.
    """


@dataclass(kw_only=True)
class GitHubConfig:
    """
    GitHub integration. Workflows are opt-in, and removed when dropped from the
    configuration; they require uv as the workflow tool, and doit.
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

    test_workflow: TestWorkflowConfig | None = None
    release_workflow: ReleaseWorkflowConfig | None = None
    docs_workflow: DocsWorkflowConfig | None = None

    readme_badges: bool = False
    """
    Whether to insert a status badge for each configured workflow in `README.md`,
    between `<!-- pyprojkit-badges-start -->` and `<!-- pyprojkit-badges-end -->`, each
    at the end of a line. To show them inline with other badges, put the start marker on
    the same line as the preceding badge.
    """

    def __post_init__(self):
        if not _REPO_RE.fullmatch(self.repo):
            raise ConfigError(
                f"Invalid GitHub repository, expected '<owner>/<name>': {self.repo!r}"
            )
