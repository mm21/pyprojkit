from dataclasses import replace

from pyprojkit import (
    DocConfig,
    DocsWorkflowConfig,
    GitHubConfig,
    MkinitConfig,
    PreflightWorkflowConfig,
    ProjectConfig,
    PythonVersions,
    ReleaseWorkflowConfig,
    RequiresPython,
    SphinxConfig,
    create_recommended_tools,
)

config = ProjectConfig(
    packages="pyprojkit",
    description="Development workflow toolkit for Python projects",
    requires_python=RequiresPython((3, 12)),
    pinned_python=PythonVersions(3, (12, 14)),
    tools=replace(
        create_recommended_tools(),
        doc=DocConfig(
            mkinit=MkinitConfig.create_recommended(),
            sphinx=SphinxConfig.create_recommended(),
        ),
    ),
    typed=True,
    python_version_file=True,
    uv_build_backend=True,
    github=GitHubConfig(
        repo="mm21/pyprojkit",
        preflight_workflow=PreflightWorkflowConfig(),
        release_workflow=ReleaseWorkflowConfig(),
        docs_workflow=DocsWorkflowConfig(),
    ),
    process_readme=True,
)
