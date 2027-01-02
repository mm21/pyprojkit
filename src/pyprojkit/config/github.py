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

_APT_PACKAGE_RE = re.compile(
    r"[a-z0-9][a-z0-9+.-]*[a-z0-9+.]"  # a trailing "-" would remove the package
    r"(:[a-z0-9][a-z0-9-]*)?"  # architecture
    r"(=[A-Za-z0-9][A-Za-z0-9+.:~-]*|/[a-z0-9][a-z0-9.-]*)?"  # version or release
)
"""
Package as passed to `apt-get install`, allowing only characters which have no special
meaning in a shell.
"""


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

    apt_packages: Sequence[str] = ()
    """
    Debian packages installed by all jobs which check out the project, e.g. native
    libraries needed by its dependencies or tests. Installed in the order given, without
    recommended packages, and only on Linux for any `PreflightWorkflowConfig.extra_os`.

    Each may have an architecture, and a version or release, e.g. `"libfoo1:arm64"`,
    `"foo=1.2-3"` or `"foo/noble-backports"`.
    """

    setup_steps: Sequence[Mapping[str, Any]] = ()
    """
    GitHub Actions steps for any other setup, added as given to all jobs which check out
    the project, after uv and any `apt_packages` are installed.

    These include the release job, in which they run with its permission to push to the
    repository and publish to PyPI: pin third-party actions by commit.
    """

    preflight_workflow: PreflightWorkflowConfig | None = None
    release_workflow: ReleaseWorkflowConfig | None = None
    docs_workflow: DocsWorkflowConfig | None = None

    def __post_init__(self):
        if not _REPO_RE.fullmatch(self.repo):
            raise ConfigError(
                f"Invalid GitHub repository, expected '<owner>/<name>': {self.repo!r}"
            )
        # a string is a sequence of its characters, and sets have no consistent order
        if isinstance(self.apt_packages, str) or not isinstance(
            self.apt_packages, Sequence
        ):
            raise ConfigError(
                "apt_packages must be a sequence of package names, got: "
                f"{self.apt_packages!r}"
            )
        for package in self.apt_packages:
            if not isinstance(package, str) or not _APT_PACKAGE_RE.fullmatch(package):
                raise ConfigError(f"Invalid package in apt_packages: {package!r}")
        if not isinstance(self.setup_steps, Sequence) or not all(
            isinstance(step, Mapping) for step in self.setup_steps
        ):
            raise ConfigError(
                "setup_steps must be a sequence of mappings, each of which is a GitHub "
                f"Actions step, got: {self.setup_steps!r}"
            )
