"""
Development workflow toolkit for Python projects.

Declare configuration once in `pyprojconf.py`; pyprojkit keeps `pyproject.toml` in sync
and provides `doit` task and `nox` session factories.
"""

__submodules__ = [
    "config",
    "versions",
    "discovery",
    "skill",
    "sync",
    "tasks",
    "sessions",
]

# isort: off
# <AUTOGEN_INIT>
from .config import (
    ConfigError,
    BaseConfig,
    BaseToolConfig,
    BaseFormatterConfig,
    AutoflakeConfig,
    IsortConfig,
    BlackConfig,
    RuffLintConfig,
    RuffFormatConfig,
    DocfmtConfig,
    TomlSortConfig,
    PytestConfig,
    CoverageRunConfig,
    CoverageReportConfig,
    DoitConfig,
    NoxConfig,
    MypyConfig,
    PyrightConfig,
    GitHubConfig,
    PreflightWorkflowConfig,
    ReleaseWorkflowConfig,
    DocsWorkflowConfig,
    ProjectConfig,
    PackageSpec,
    ResolvedPackage,
    ToolsConfig,
    FormattingConfig,
    TestConfig,
    ExamplesConfig,
    MkinitConfig,
    SphinxConfig,
    AnalysisConfig,
    PublishConfig,
    ReleaseConfig,
    SkillConfig,
    create_recommended_tools,
)
from .versions import (
    DEFAULT_PATCH_VERSIONS,
    PythonVersions,
    PythonVersionSet,
    RequiresPython,
)
from .discovery import (
    load_config,
)
from .skill import (
    render_skill,
)
from .sync import (
    compute_managed_fields,
    render,
    sync,
)
from .tasks import (
    TaskFactory,
)
from .sessions import (
    NoxFactory,
)

__all__ = [
    "sync",
    "ConfigError",
    "BaseConfig",
    "BaseToolConfig",
    "BaseFormatterConfig",
    "AutoflakeConfig",
    "IsortConfig",
    "BlackConfig",
    "RuffLintConfig",
    "RuffFormatConfig",
    "DocfmtConfig",
    "TomlSortConfig",
    "PytestConfig",
    "CoverageRunConfig",
    "CoverageReportConfig",
    "DoitConfig",
    "NoxConfig",
    "MypyConfig",
    "PyrightConfig",
    "GitHubConfig",
    "PreflightWorkflowConfig",
    "ReleaseWorkflowConfig",
    "DocsWorkflowConfig",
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
    "create_recommended_tools",
    "DEFAULT_PATCH_VERSIONS",
    "PythonVersions",
    "PythonVersionSet",
    "RequiresPython",
    "load_config",
    "render_skill",
    "compute_managed_fields",
    "render",
    "TaskFactory",
    "NoxFactory",
]
# </AUTOGEN_INIT>
