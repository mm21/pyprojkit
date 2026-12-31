from pyprojkit import (
    GitHubConfig,
    ProjectConfig,
    PythonVersions,
    ReleaseWorkflowConfig,
    RequiresPython,
    TestWorkflowConfig,
    create_recommended_tools,
)

config = ProjectConfig(
    packages="pyprojkit",
    requires_python=RequiresPython((3, 12)),
    pinned_python=PythonVersions(3, (12, 14)),
    tools=create_recommended_tools(),
    typed=True,
    python_version_file=True,
    uv_build_backend=True,
    github=GitHubConfig(
        repo="mm21/pyprojkit",
        test_workflow=TestWorkflowConfig(),
        release_workflow=ReleaseWorkflowConfig(),
        readme_badges=True,
    ),
)
