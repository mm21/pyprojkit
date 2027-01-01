"""
Project-wide configuration, declared in a project's `pyprojconf.py`.
"""

from __future__ import annotations

import glob
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Self

from .. import _paths
from ..versions import PythonVersions, PythonVersionSet, RequiresPython
from .base import BaseConfig, BaseFormatterConfig, ConfigError
from .github import GitHubConfig
from .tools import (
    CoverageReportConfig,
    CoverageRunConfig,
    DocfmtConfig,
    DoitConfig,
    MypyConfig,
    NoxConfig,
    PyrightConfig,
    PytestConfig,
    RuffFormatConfig,
    RuffLintConfig,
    TomlSortConfig,
)

__all__ = [
    "ProjectConfig",
    "PackageSpec",
    "ResolvedPackage",
    "ToolsConfig",
    "FormattingConfig",
    "TestConfig",
    "ExamplesConfig",
    "MkinitConfig",
    "SphinxConfig",
    "AnalysisConfig",
    "PublishConfig",
    "ReleaseConfig",
    "SkillConfig",
]

_URL_RE = re.compile(r"https?://[^\s<>]+")
_RELEASE_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")


@dataclass(kw_only=True)
class FormattingConfig(BaseConfig):
    """
    Formatting configuration: which formatters run (in order) and their settings.
    """

    formatters: tuple[BaseFormatterConfig, ...] = ()
    """
    Formatters in run order.
    """

    @classmethod
    def create_recommended(cls) -> Self:
        return cls(
            formatters=(
                RuffLintConfig.create_recommended(),
                DocfmtConfig.create_recommended(),
                RuffFormatConfig.create_recommended(),
                TomlSortConfig.create_recommended(),
            )
        )


@dataclass(kw_only=True)
class TestConfig(BaseConfig):
    """
    Testing configuration (pytest + coverage).
    """

    __test__ = False  # prevent collection by pytest

    pytest: PytestConfig = field(default_factory=PytestConfig)
    coverage_run: CoverageRunConfig = field(default_factory=CoverageRunConfig)
    coverage_report: CoverageReportConfig = field(default_factory=CoverageReportConfig)

    parallel_safe: bool = False
    """
    Whether multiple runs of the test suite can safely overlap in the same checkout, so
    that the `preflight` task runs the `test` task and each nox session in parallel.

    Leave disabled if tests would conflict with those of another run, e.g. by using a
    fixed port, a shared database, or fixed paths in the project.
    """

    @classmethod
    def create_recommended(cls) -> Self:
        return cls(
            pytest=PytestConfig.create_recommended(),
            coverage_run=CoverageRunConfig.create_recommended(),
            coverage_report=CoverageReportConfig.create_recommended(),
            parallel_safe=True,
        )


@dataclass(kw_only=True)
class ExamplesConfig(BaseConfig):
    """
    Configuration for the `examples` task, which runs testcases and inserts their code
    and output in `README.md` and documentation pages.

    Examples are inserted between pairs of marker comments, each on its own line:
    `<!-- pyprojkit-example-start test="test/test_examples.py::test_a" -->` and
    `<!-- pyprojkit-example-end -->`. Those in `README.md` require
    `ProjectConfig.process_readme`.

    Does nothing if there are no markers. Requires `ToolsConfig.test`.
    """

    assets_dir: str | None = None
    """
    Directory to which images are written, relative to the project root. By default,
    `_static/examples` in the sphinx source directory if sphinx is enabled, else
    `assets/examples`.
    """

    @classmethod
    def create_recommended(cls) -> Self:
        return cls()


@dataclass(kw_only=True)
class MkinitConfig(BaseConfig):
    """
    Configuration for generating `__init__.py` files using mkinit.
    """

    args: tuple[str, ...] = ()
    """
    Arguments passed to mkinit.
    """

    @classmethod
    def create_recommended(cls) -> Self:
        return cls(
            args=("--recursive", "--nomods", "--relative", "-i", "--source-order")
        )


@dataclass(kw_only=True)
class SphinxConfig(BaseConfig):
    """
    Configuration for building documentation using sphinx.
    """

    source_dir: str = "doc"
    """
    Directory containing sphinx sources.
    """

    builtin_extension: bool = False
    """
    Whether the documentation uses pyprojkit's built-in sphinx extension,
    `pyprojkit.sphinx`, mainly for its autodoc2 renderer. If set, sync installs the
    extension's CSS and JavaScript in `_static/pyprojkit` in the source directory, and
    the agent skill explains how to enable the extension in `conf.py`.
    """

    @classmethod
    def create_recommended(cls) -> Self:
        return cls(builtin_extension=True)


@dataclass(kw_only=True)
class AnalysisConfig(BaseConfig):
    """
    Static analysis configuration.
    """

    mypy: MypyConfig | None = None
    pyright: PyrightConfig | None = None

    @classmethod
    def create_recommended(cls) -> Self:
        return cls(
            mypy=MypyConfig.create_recommended(),
            pyright=PyrightConfig.create_recommended(),
        )


@dataclass(kw_only=True)
class PublishConfig(BaseConfig):
    """
    Configuration for building and publishing via uv.
    """

    out_dir: str | None = None
    """
    Directory for build artifacts, defaulting to uv's `dist`; cleaned before each build
    so stale artifacts are never published.
    """

    @classmethod
    def create_recommended(cls) -> Self:
        return cls(out_dir=str(_paths.UV_PATH))


@dataclass(kw_only=True)
class ReleaseConfig(BaseConfig):
    """
    Configuration for the `release` task, which bumps the version based on commits since
    the last release, tags it, publishes it, and generates release notes.
    """

    branch: str = "main"
    """
    Branch from which releases are made.
    """

    ignored_coauthors: tuple[str, ...] = (
        "[bot]",
        "<noreply@anthropic.com>",
        "<noreply@openai.com>",
        "<codex@openai.com>",
        "<cursoragent@cursor.com>",
        "<gemini@google.com>",
        "<gemini-code-assist@google.com>",
        "<noreply@google.com>",
        "+Copilot@users.noreply.github.com>",
        "@aider.chat>",
    )
    """
    Co-authors to leave out of release notes, by default AI tools and bots: those for
    which `Name <email>` contains any of these strings, ignoring case. Doesn't apply to
    a commit's main author. To extend the default, pass
    `(*ReleaseConfig.ignored_coauthors, ...)`.
    """

    @classmethod
    def create_recommended(cls) -> Self:
        return cls()


@dataclass(kw_only=True)
class SkillConfig(BaseConfig):
    """
    Agent skill integration: a `pyprojkit-python` skill in the
    [Agent Skills](https://agentskills.io) format, generated from the project's
    configuration so it instructs agents to run the workflow tasks which are enabled
    (formatting, analysis, testing, etc).
    """

    skills_dir: str = ".claude/skills"
    """
    Skills directory, relative to the project root, to write the skill to as
    `<skills_dir>/pyprojkit-python/SKILL.md`.
    """

    @classmethod
    def create_recommended(cls) -> Self:
        return cls()


@dataclass(kw_only=True)
class ToolsConfig(BaseConfig):
    """
    Development tool configurations, grouped by broad tool category.

    Every category is opt-in: `None` (the default) means the tool is neither managed nor
    given a task. For a pre-canned set of everything, see `create_recommended()` (also
    available as `create_recommended_tools()`); to share a configuration across
    projects, define your own factory function or global.
    """

    workflow_tool: Literal["uv", "poetry"] | None = None
    """
    Development workflow tool which manages the project's environment; when set,
    commands given to agents are run through it, e.g. `uv run doit test`.
    """

    project_metadata: bool = False
    """
    Whether to write `ProjectConfig.description` and the documentation link (see
    `ProjectConfig.documentation_url`) to `pyproject.toml`, as `project.description` and
    `project.urls`. Each is left alone if not configured.
    """

    formatting: FormattingConfig | None = None
    test: TestConfig | None = None
    examples: ExamplesConfig | None = None
    """
    Enables the `examples` task, if `test` is also set.
    """

    doit: DoitConfig | None = None
    nox: NoxConfig | None = None
    mkinit: MkinitConfig | None = None
    """
    Enables the `init` task.
    """

    sphinx: SphinxConfig | None = None
    """
    Enables the `doc` task.
    """

    analysis: AnalysisConfig | None = None
    publish: PublishConfig | None = None
    release: ReleaseConfig | None = None
    skill: SkillConfig | None = None
    """
    Agent skill integration. When `None`, managed skill files are removed on the next
    sync.
    """

    @classmethod
    def create_recommended(cls) -> Self:
        """
        Enables every tool category, each with its opinionated settings: uv as the
        workflow tool, project metadata, formatting, testing, examples, doit, nox,
        mkinit, static analysis, publishing, releases and the agent skill. Sphinx is
        left disabled since it needs project-specific settings.
        """
        return cls(
            workflow_tool="uv",
            project_metadata=True,
            formatting=FormattingConfig.create_recommended(),
            test=TestConfig.create_recommended(),
            examples=ExamplesConfig.create_recommended(),
            doit=DoitConfig.create_recommended(),
            nox=NoxConfig.create_recommended(),
            mkinit=MkinitConfig.create_recommended(),
            analysis=AnalysisConfig.create_recommended(),
            publish=PublishConfig.create_recommended(),
            release=ReleaseConfig.create_recommended(),
            skill=SkillConfig.create_recommended(),
        )


@dataclass(kw_only=True)
class ProjectConfig:
    """
    Top-level project configuration.

    A project's `pyprojconf.py` must define a module-level instance named `config`.
    """

    packages: str | PackageSpec | Sequence[str | PackageSpec]
    """
    Packages comprising the project: import names, e.g. `"trilium_alchemy"`, or
    `PackageSpec`s to locate a package in a source path other than `source_path`. See
    `resolved_packages` for the normalized form.
    """

    requires_python: RequiresPython
    """
    Interpreter versions the package can be installed on (`requires-python`).
    Independent of the pinned versions: leave the upper bound open for future-proof
    dependency resolution.
    """

    description: str | None = None
    """
    Brief description of the project, on a single line. Written to `pyproject.toml` if
    `ToolsConfig.project_metadata` is set.

    Also inserted between each pair of `<!-- pyprojkit-description-start -->` and
    `<!-- pyprojkit-description-end -->` markers, each on its own line, in `README.md`
    (if `process_readme` is set) and documentation pages (if `ToolsConfig.sphinx` is
    set).
    """

    pinned_python: PythonVersions | Sequence[PythonVersions] | None = None
    """
    Specific Python versions which are tested and targeted by tools (classifiers, black,
    mypy, nox): a single range, or a sequence of ranges for discontiguous support, e.g.
    3.8-3.9 and 3.11-3.12. Each minor series must overlap `requires_python`, and the
    exact patch release used for it must satisfy `requires_python`. Optional, but
    required by tools which need specific versions.
    """

    source_path: str = "src"
    """
    Default directory containing packages, relative to the project root; `"."` for a
    flat layout. Overridden per package by `PackageSpec.source_path`.
    """

    test_paths: Sequence[str] = ("test",)
    """
    Directories containing tests, relative to the project root; may be glob patterns.
    Propagated to pytest's `testpaths`.
    """

    extra_code_paths: Sequence[str] = ("doc", "examples", "*.py", "*.toml")
    """
    Additional directories or files containing code, relative to the project root; may
    be glob patterns. Formatted and checked by static analysis along with the package
    and test paths (see `get_code_paths()`).
    """

    tools: ToolsConfig = field(default_factory=ToolsConfig)
    """
    Tool configurations.
    """

    typed: bool = False
    """
    Whether the packages ship type information: adds the `Typing :: Typed` classifier
    and creates an empty `py.typed` file in each package directory if missing.
    """

    python_version_file: bool = False
    """
    Whether to write a `.python-version` file at the project root pinning the exact
    patch release of the newest pinned version, e.g. `3.14.6` (taking
    `PythonVersions.patch_overrides` into account), so everyone using tools such as uv
    and pyenv develops against the same interpreter. Requires `pinned_python`.
    """

    uv_build_backend: bool = False
    """
    Whether to keep `[build-system]` on uv's build backend, tracking the installed uv
    version: on sync, if the installed uv version is newer than the range allowed by the
    `uv_build` requirement (or there's no such requirement), `build-backend` is set to
    `"uv_build"` and the requirement to `uv_build>=X.Y.Z,<X.Y+1.0`, the form generated
    by `uv init`. Requires uv to be installed.
    """

    github: GitHubConfig | None = None
    """
    GitHub integration: generated workflows.
    """

    documentation_url: str | None = None
    """
    Link to the project's documentation. If `GitHubConfig.docs_workflow` is set,
    defaults to the repository's GitHub Pages site, e.g.
    `https://me.github.io/my-repo/`; set this if it's elsewhere, such as at a custom
    domain. Written to `pyproject.toml` if `ToolsConfig.project_metadata` is set; see
    `process_readme` to insert it in `README.md`.
    """

    process_readme: bool = False
    """
    Whether to replace the content between pairs of marker comments in `README.md` upon
    sync. Each feature is only used if its markers are present; markers in code are
    ignored.

    `<!-- pyprojkit-badges-start -->` and `<!-- pyprojkit-badges-end -->`, each at the
    end of a line, insert badges based on the rest of the configuration:

    - Supported Python versions and PyPI version, if `ToolsConfig.publish` or
      `ToolsConfig.release` is set
    - Test coverage, as generated by the `badges` task, if `ToolsConfig.test` is set
    - Code style, if ruff or black is among the configured formatters
    - Status of each configured GitHub workflow

    To show them inline with other badges, put the start marker on the same line as the
    preceding badge.

    `<!-- pyprojkit-description-start -->` and `<!-- pyprojkit-description-end -->`,
    each on its own line, insert `description`.

    `<!-- pyprojkit-include-start file="doc/page.md" level=2 -->` and
    `<!-- pyprojkit-include-end -->`, each on its own line, insert a markdown file, such
    as a page of the documentation:

    - `file` is relative to the project root
    - `level` is the level at which to put the file's top-level (`#`) headings, with
      others shifted accordingly; 1 by default

    `<!-- pyprojkit-documentation-start -->` and `<!-- pyprojkit-documentation-end -->`,
    each on its own line, insert a paragraph linking to the documentation; see
    `documentation_url`.

    `<!-- pyprojkit-toc-start min=2 max=3 -->` and `<!-- pyprojkit-toc-end -->`, each on
    its own line, insert a table of contents, including headings of included files. It
    can only be inserted once.

    - `min` and `max` are the heading levels to list, inclusive, from 1 to 6; 2 and 3 by
      default

    `<!-- pyprojkit-example-start test="test/test_examples.py::test_a" -->` and
    `<!-- pyprojkit-example-end -->`, each on its own line, insert the code and output
    of a testcase. These are updated by the `examples` task rather than sync; see
    `ExamplesConfig`.
    """

    def __post_init__(self):
        if (url := self.documentation_url) is not None and not _URL_RE.fullmatch(url):
            raise ConfigError(f"Invalid documentation_url: {url!r}")
        self._check_github()
        self._check_metadata()

        names = [package.name for package in self.resolved_packages]
        if not names:
            raise ConfigError("At least one package must be configured")
        if duplicates := sorted({name for name in names if names.count(name) > 1}):
            raise ConfigError(f"Duplicate packages: {', '.join(duplicates)}")

        if self.pinned_versions is None:
            if self.python_version_file:
                raise ConfigError("python_version_file requires pinned_python")
            return
        for version in self.pinned_versions.versions:
            if not self.requires_python.contains(version):
                raise ValueError(
                    f"Pinned Python {version[0]}.{version[1]} is outside of "
                    f"requires-python ({self.requires_python.specifier})"
                )
            self._check_patch_release(version)

    @property
    def pinned_versions(self) -> PythonVersionSet | None:
        """
        Pinned Python versions normalized across all configured ranges, if any.
        """
        if self.pinned_python is None:
            return None
        return PythonVersionSet.from_config(self.pinned_python)

    @property
    def resolved_packages(self) -> tuple[ResolvedPackage, ...]:
        """
        Packages normalized with their source paths resolved, in configured order.
        """
        packages = (
            [self.packages]
            if isinstance(self.packages, (str, PackageSpec))
            else self.packages
        )
        specs = (
            PackageSpec(package) if isinstance(package, str) else package
            for package in packages
        )
        return tuple(
            ResolvedPackage(
                name=spec.name,
                source_path=Path(
                    spec.source_path
                    if spec.source_path is not None
                    else self.source_path
                ),
            )
            for spec in specs
        )

    @property
    def resolved_documentation_url(self) -> str | None:
        """
        Link to the documentation: `documentation_url` if set, else that of the
        repository's GitHub Pages site if documentation is deployed to it.
        """
        if self.documentation_url is not None:
            return self.documentation_url
        if self.github is None or self.github.docs_workflow is None:
            return None
        owner, name = self.github.repo.split("/")
        host = f"{owner.lower()}.github.io"
        # a repository named after the host is served from its root
        return f"https://{host}/" + ("" if name.lower() == host else f"{name}/")

    def get_test_paths(self, root: Path) -> list[Path]:
        """
        Get existing test paths, with glob patterns expanded, relative to the project
        root.
        """
        return _glob_paths(root, self.test_paths)

    def get_code_paths(self, root: Path) -> list[Path]:
        """
        Get all existing paths containing code — package directories, test paths, and
        extra code paths — with glob patterns expanded, relative to the project root.

        Paths nested within another are omitted.
        """
        paths = [
            package.path
            for package in self.resolved_packages
            if (root / package.path).is_dir()
        ]
        paths += self.get_test_paths(root)
        paths += _glob_paths(root, self.extra_code_paths)

        # dedupe, dropping paths nested within another
        result: list[Path] = []
        for path in paths:
            if path in result or any(
                path.is_relative_to(other)
                for other in paths
                if other not in (path, Path("."))
            ):
                continue
            result.append(path)
        return result

    def _check_github(self):
        """
        Ensure tools needed by the configured GitHub workflows are enabled.
        """
        if (github := self.github) is None:
            return
        tools = self.tools
        workflows = (
            github.preflight_workflow,
            github.release_workflow,
            github.docs_workflow,
        )
        if any(workflows) and (tools.workflow_tool != "uv" or tools.doit is None):
            raise ConfigError(
                'GitHub workflows require tools.workflow_tool="uv" and tools.doit'
            )
        if github.release_workflow and tools.release is None:
            raise ConfigError("release_workflow requires tools.release")
        if github.docs_workflow and not tools.sphinx:
            raise ConfigError("docs_workflow requires tools.sphinx")

    def _check_metadata(self):
        description = self.description
        if description is not None and (
            not description.strip() or description.splitlines() != [description]
        ):
            raise ConfigError("description must be a single, non-empty line")

    def _check_patch_release(self, version: tuple[int, int]):
        """
        Ensure the exact release used for a pinned version satisfies `requires_python`.
        Versions with no known patch release are left to fail when one is needed.
        """
        assert self.pinned_versions is not None
        release = self.pinned_versions.find_patch(version)
        if release is None or (match := _RELEASE_RE.match(release)) is None:
            return
        major, minor, patch = (int(part or 0) for part in match.groups())
        if not self.requires_python.contains((major, minor, patch)):
            raise ConfigError(
                f"Python {release}, used for pinned Python "
                f"{version[0]}.{version[1]}, doesn't satisfy requires-python "
                f"({self.requires_python.specifier}); set a different release via "
                "PythonVersions.patch_overrides"
            )


@dataclass(frozen=True)
class PackageSpec:
    """
    Package to include in the project, optionally located in a source path other than
    the project's default.
    """

    name: str
    """
    Import name of the package.
    """

    source_path: str | None = None
    """
    Directory containing the package, relative to the project root, if other than
    `ProjectConfig.source_path`.
    """


@dataclass(frozen=True, kw_only=True)
class ResolvedPackage:
    """
    Package with its source path resolved, as given by
    `ProjectConfig.resolved_packages`.
    """

    name: str
    """
    Import name of the package.
    """

    source_path: Path
    """
    Directory containing the package, relative to the project root.
    """

    @property
    def path(self) -> Path:
        """
        Path to the package directory, relative to the project root.
        """
        return self.source_path / self.name


def _glob_paths(root: Path, patterns: Sequence[str]) -> list[Path]:
    """
    Expand path patterns relative to the root, keeping those which exist, in pattern
    order (and sorted within each pattern).
    """
    paths: list[Path] = []
    for pattern in patterns:
        if glob.has_magic(pattern):
            matches = sorted(p.relative_to(root) for p in root.glob(pattern))
        else:
            matches = [Path(pattern)] if (root / pattern).exists() else []
        paths += [p for p in matches if p not in paths]
    return paths
