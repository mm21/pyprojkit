(declaring-configuration)=
# Declaring configuration

`pyprojconf.py` must define a module-level `config: ProjectConfig`. `TaskFactory`, `NoxFactory`, and the `pyprojkit` CLI load it automatically from the current directory.

## Python versions

Two separate concepts are configured:

- `requires_python` (required) is the minimum and optional exclusive maximum of interpreters the package can be installed on. It's independent of what you test: if the maximum is omitted it's derived from the minimum as the next major version, so downstream dependency resolution stays future-proof.
- `pinned_python` (optional) is the specific versions you test and target. `PythonVersions` takes the major version and an inclusive range of minor versions; pass a sequence for discontiguous ranges, e.g. `[PythonVersions(3, (8, 9)), PythonVersions(3, (11, 12))]`. Every pinned minor series must overlap `requires_python`.

To exclude known-broken minor versions, use `RequiresPython((3, 12), exclude=[(3, 13)])`, which adds `!=3.13.*`. Exclusions apply to whole minor versions only.

`min` and `max` also accept (major, minor, patch), e.g. when a dependency requires a specific patch release:

```python
requires_python = RequiresPython((3, 13, 7), max=(3, 14))  # requires-python = ">=3.13.7,<3.14"
pinned_python = PythonVersions(3, (13, 13))
```

Pinning 3.13 is valid here since part of the 3.13 series is in range. However, the exact patch release used for each pinned version (for nox and `.python-version`, including `patch_overrides`) must satisfy `requires_python`, else a `ConfigError` is raised.

```python
requires_python = RequiresPython((3, 12))  # requires-python = ">=3.12,<4.0"
pinned_python = PythonVersions(3, (12, 14))
```

`requires_python` drives `requires-python`. `pinned_python` drives:

- Trove classifiers (`Programming Language :: Python :: 3.12`, ...)
- black's `target-version` (`["py312", "py313", "py314"]`)
- mypy's `python_version` (`3.12`, the lowest pinned version)
- nox interpreter pins (`3.12.13`, `3.13.13`, `3.14.6`)
- with `python_version_file=True`, a `.python-version` file at the project root pinning the newest pinned version's exact patch release (`3.14.6`, the same as its nox pin), picked up by uv and pyenv

If `pinned_python` is omitted, classifiers, black's `target-version` and mypy's `python_version` are left unmanaged, and creating the nox test session (or setting `python_version_file=True`) raises a `ConfigError`.

The exact patch releases used for nox come from a mapping bundled with PyProjKit, updated with each release — so updating PyProjKit refreshes the pins across all your projects. Individual projects can override:

```python
pinned_python = PythonVersions(3, (12, 14), patch_overrides={(3, 14): "3.14.7"})
```

## Tools

Tool configurations are grouped by category under `ToolsConfig`. Every category defaults to `None`, so the default configuration is minimal: no tools are managed and only the `sync` task exists. Set a category to enable it:

- `workflow_tool`: `"uv"` or `"poetry"`, the tool managing the project environment; commands in the agent skill are run through it, e.g. `uv run doit test`
- `formatting`: ordered chain of formatters, e.g. autoflake &rarr; isort &rarr; docfmt &rarr; black &rarr; toml-sort
- `test`: pytest + coverage settings
- `doit`, `nox`: cache locations and backends
- `doc`: documentation tools — mkinit and sphinx (each opt-in within)
- `analysis`: mypy + pyright
- `publish`: build/publish output directory
- `release`: branch from which to make [releases](#releases)
- `skill`: a `pyprojkit-python` [agent skill](https://agentskills.io) generated from the configuration

`create_recommended_tools()` returns a `ToolsConfig` with everything enabled (except sphinx, which needs project-specific settings). Customize it with `dataclasses.replace`:

```python
from dataclasses import replace

from pyprojkit import (
    AnalysisConfig,
    DocConfig,
    ProjectConfig,
    PythonVersions,
    RequiresPython,
    SphinxConfig,
    create_recommended_tools,
)

config = ProjectConfig(
    packages="my_package",
    requires_python=RequiresPython((3, 12)),
    pinned_python=PythonVersions(3, (12, 14)),
    tools=replace(
        create_recommended_tools(),
        doc=DocConfig(sphinx=SphinxConfig()),
        analysis=None,
    ),
)
```

To tweak a managed value, replace it in the tool's config:

```python
tools=replace(
    create_recommended_tools(),
    test=TestConfig(pytest=PytestConfig(addopts="-x")),
)
```

To make the `test` task fail below a minimum coverage percentage, set `fail_under`:

```python
from pyprojkit import CoverageReportConfig, TestConfig

test = replace(
    TestConfig.create_recommended(),
    coverage_report=replace(CoverageReportConfig.create_recommended(), fail_under=100),
)
```

Any percentage is accepted, but `100` is recommended: with a lower threshold, deleting covered code (e.g. in a refactor) can cause a failure even if all new code is covered.

Anything PyProjKit doesn't manage — extra keys in managed tables, whole unmanaged tables — is simply edited directly in `pyproject.toml` and left untouched by the sync.
