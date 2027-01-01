"""
Configuration model for pyprojkit.
"""

__submodules__ = [
    "base",
    "tools",
    "github",
    "project",
    "profiles",
]

# isort: off
# <AUTOGEN_INIT>
from .base import (
    ConfigError,
    BaseConfig,
    BaseToolConfig,
    BaseFormatterConfig,
)
from .tools import (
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
)
from .github import (
    GitHubConfig,
    PreflightWorkflowConfig,
    ReleaseWorkflowConfig,
    DocsWorkflowConfig,
)
from .project import (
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
)
from .profiles import (
    create_recommended_tools,
)

__all__ = [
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
]
# </AUTOGEN_INIT>
