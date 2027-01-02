# PyProjKit

<!-- pyprojkit-description-start -->
Development workflow toolkit for Python projects
<!-- pyprojkit-description-end -->

<!-- pyprojkit-badges-start -->
[![Python versions](https://img.shields.io/pypi/pyversions/pyprojkit.svg)](https://pypi.org/project/pyprojkit)
[![PyPI](https://img.shields.io/pypi/v/pyprojkit?color=%2334D058&label=pypi%20package)](https://pypi.org/project/pyprojkit)
[![Coverage](./badges/cov.svg?dummy=8484744)]()
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Preflight](https://github.com/mm21/pyprojkit/actions/workflows/pyprojkit-preflight.yml/badge.svg?branch=main)](https://github.com/mm21/pyprojkit/actions/workflows/pyprojkit-preflight.yml)
[![Release](https://github.com/mm21/pyprojkit/actions/workflows/pyprojkit-release.yml/badge.svg)](https://github.com/mm21/pyprojkit/actions/workflows/pyprojkit-release.yml)
[![Docs](https://github.com/mm21/pyprojkit/actions/workflows/pyprojkit-docs.yml/badge.svg)](https://github.com/mm21/pyprojkit/actions/workflows/pyprojkit-docs.yml) <!-- pyprojkit-badges-end -->

<!-- pyprojkit-documentation-start -->
View the full documentation here: <https://mm21.github.io/pyprojkit/>
<!-- pyprojkit-documentation-end -->

<!-- pyprojkit-toc-start -->
- [Motivation](#motivation)
- [Getting started](#getting-started)
- [Declaring configuration](#declaring-configuration)
  - [Python versions](#python-versions)
  - [Project description](#project-description)
  - [Tools](#tools)
  - [Documentation link](#documentation-link)
- [Syncing `pyproject.toml`](#syncing-pyprojecttoml)
  - [Managed content](#managed-content)
  - [Agent skill](#agent-skill)
  - [README processing](#readme-processing)
  - [Check mode](#check-mode)
- [doit tasks](#doit-tasks)
- [Example testcases](#example-testcases)
  - [Writing examples](#writing-examples)
  - [Showing examples](#showing-examples)
  - [Updating examples](#updating-examples)
- [Releases](#releases)
- [GitHub integration](#github-integration)
  - [Native dependencies and setup steps](#native-dependencies-and-setup-steps)
  - [Triggering workflows](#triggering-workflows)
  - [Initial repo setup](#initial-repo-setup)
- [nox sessions](#nox-sessions)
- [Sphinx extension](#sphinx-extension)
  - [Settings in `conf.py`](#settings-in-confpy)
  - [Field lists](#field-lists)
- [Path conventions](#path-conventions)
- [Sharing configuration](#sharing-configuration)
<!-- pyprojkit-toc-end -->

## Motivation

<!-- pyprojkit-include-start file="doc/_motivation.md" -->
Every Python project accumulates the same development workflow boilerplate: formatter settings in `pyproject.toml`, supported Python versions repeated across classifiers, `requires-python`, mypy's `python_version`, and the testing matrix, plus a `dodo.py` and `noxfile.py` that look nearly identical from project to project. Keeping all of it consistent — and keeping it up to date as tools and Python versions evolve — is tedious and error-prone.

PyProjKit centralizes all of this. Each project declares its configuration exactly once in a `pyprojconf.py` at the project root; PyProjKit then:

1. **Syncs `pyproject.toml`**: writes the managed parts (version classifiers, `requires-python`, individual `[tool.*]` fields marked with `# pyprojkit-managed` comments) while preserving everything else, with a `--check` mode for CI.
2. **Provides `doit` task factories**: format, test, badges, publish, and more, pre-wired to sensible conventions.
3. **Provides `nox` session factories**: a test session across all supported Python versions, pinned to exact patch releases.

Supported Python versions are declared once and drive everything: classifiers, `requires-python`, mypy's `python_version`, and the nox interpreter matrix.
<!-- pyprojkit-include-end -->

<!-- pyprojkit-include-start file="doc/guide/getting-started.md" level=2 -->
## Getting started

Install from PyPI:

```bash
pip install pyprojkit
```

Or add it to your project's dev dependencies (tools are available as extras):

```toml
[dependency-groups]
dev = [
  "pyprojkit[all]"
]
```

Use `pyprojkit[essentials]` instead to leave out the dependencies for building documentation with Sphinx.

Then drop three small files into your project root.

`pyprojconf.py`:

```python
from pyprojkit import ProjectConfig, PythonVersions, RequiresPython

config = ProjectConfig(
    packages="my_package",
    requires_python=RequiresPython((3, 12)),
    pinned_python=PythonVersions(3, (12, 14)),
)
```

`dodo.py`:

```python
import pyprojkit

__all__ = [
    # pyprojkit-all-start
    # pyprojkit-all-end
]

# pyprojkit-tasks-start
# pyprojkit-tasks-end
```

`noxfile.py`:

```python
from pyprojkit import NoxFactory

test = NoxFactory().create_test_session()
```

Then sync your `pyproject.toml`, which also fills in the [tasks](#doit-tasks) in `dodo.py`, and run your workflow:

```bash
pyprojkit sync    # afterwards, also available as: doit sync
doit format
doit test
doit badges
nox
```

or run everything at once with `doit preflight`.
<!-- pyprojkit-include-end -->

<!-- pyprojkit-include-start file="doc/guide/configuration.md" level=2 -->
## Declaring configuration

`pyprojconf.py` must define a module-level `config: ProjectConfig`. `TaskFactory`, `NoxFactory`, and the `pyprojkit` CLI load it automatically from the current directory.

### Python versions

Two separate concepts are configured:

- `requires_python` (required) is the minimum and optional exclusive maximum of interpreters the package can be installed on. It's independent of what you test: if the maximum is omitted it's derived from the minimum as the next major version, so downstream dependency resolution stays future-proof.
- `pinned_python` (optional) is the specific versions you test and target. `PythonVersions` takes the major version and an inclusive range of minor versions; pass a sequence for discontiguous ranges, e.g. `[PythonVersions(3, (8, 9)), PythonVersions(3, (11, 12))]`. Every pinned minor series must overlap `requires_python`.

To exclude known-broken minor versions, use `RequiresPython((3, 12), exclude=[(3, 13)])`, which adds `!=3.13.*`. Exclusions apply to whole minor versions only.

`min` and `max` also accept (major, minor, patch), e.g. when a dependency requires a specific patch release:

```python
# requires-python = ">=3.13.7,<3.14"
requires_python = RequiresPython((3, 13, 7), max=(3, 14))
pinned_python = PythonVersions(3, (13, 13))
```

Pinning 3.13 is valid here since part of the 3.13 series is in range. However, the exact patch release used for each pinned version (for nox and `.python-version`, including `patch_overrides`) must satisfy `requires_python`, else a `ConfigError` is raised.

```python
requires_python = RequiresPython((3, 12))  # requires-python = ">=3.12,<4.0"
pinned_python = PythonVersions(3, (12, 14))
```

`requires_python` drives `requires-python`. `pinned_python` drives:

- Trove classifiers (`Programming Language :: Python :: 3.12`, ...)
- black's `target-version` (`["py312", "py313", "py314"]`), if used; ruff infers it from `requires-python` instead
- mypy's `python_version` (`3.12`, the lowest pinned version)
- nox interpreter pins (`3.12.13`, `3.13.13`, `3.14.6`)
- with `python_version_file=True`, a `.python-version` file at the project root pinning the newest pinned version's exact patch release (`3.14.6`, the same as its nox pin), picked up by uv and pyenv

If `pinned_python` is omitted, classifiers, black's `target-version` and mypy's `python_version` are left unmanaged, and creating the nox test session (or setting `python_version_file=True`) raises a `ConfigError`.

The exact patch releases used for nox come from a mapping bundled with PyProjKit, updated with each release — so updating PyProjKit refreshes the pins across all your projects. Individual projects can override:

```python
pinned_python = PythonVersions(3, (12, 14), patch_overrides={(3, 14): "3.14.7"})
```

### Project description

Declare the project's brief description once, to use it in `pyproject.toml`, `README.md`, and documentation pages:

```python
config = ProjectConfig(
    packages="my_package",
    requires_python=RequiresPython((3, 12)),
    description="Does something useful",
    tools=create_recommended_tools(),
)
```

The description is a single line. It's written to `pyproject.toml` as `project.description` if `tools.project_metadata` is set, which is off by default, but on in `create_recommended_tools()`. If there's no `description`, the existing one is left alone.

To show it in `README.md` and documentation pages, add [markers](#readme-processing).

### Tools

Tool configurations are grouped by category under `ToolsConfig`. Every category defaults to `None`, so the default configuration is minimal: no tools are managed and only the `sync` task exists. Set a category to enable it:

- `workflow_tool`: `"uv"` or `"poetry"`, the tool managing the project environment; commands in the agent skill are run through it, e.g. `uv run doit test`
- `project_metadata`: whether to write the [description](#project-description) and [documentation link](#documentation-link) to `pyproject.toml`
- `formatting`: ordered chain of formatters, e.g. ruff (linter) &rarr; docfmt &rarr; ruff (formatter) &rarr; toml-sort
- `test`: pytest + coverage settings
- `examples`: where to put images generated by [examples](#example-testcases)
- `doit`, `nox`: cache locations and backends
- `mkinit`: generation of `__init__.py` files
- `sphinx`: location of documentation sources, and whether to use the [built-in extension](#sphinx-extension)
- `analysis`: mypy + pyright
- `publish`: build/publish output directory
- `release`: branch from which to make [releases](#releases)
- `skill`: a `pyprojkit-python` [agent skill](https://agentskills.io) generated from the configuration

`create_recommended_tools()` returns a `ToolsConfig` with everything enabled (except sphinx, which needs project-specific settings). Customize it with `dataclasses.replace`:

```python
from dataclasses import replace

from pyprojkit import (
    AnalysisConfig,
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
        sphinx=SphinxConfig.create_recommended(),
        analysis=None,
    ),
)
```

To tweak a managed value, replace it in the tool's config:

```python
config = ProjectConfig(
    ...,
    tools=replace(
        create_recommended_tools(),
        test=TestConfig(pytest=PytestConfig(addopts=("-x",))),
    ),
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

The `format` task uses ruff to fix violations of these [rules](https://docs.astral.sh/ruff/rules/) by default: `I` (import sorting), `F`, `UP`, `B`, `C4`, and `SIM`. It fails if there are any which can't be fixed automatically, such as unused variables. To choose different rules, set `RuffLintConfig.select`:

```python
from pyprojkit import (
    DocfmtConfig,
    FormattingConfig,
    RuffFormatConfig,
    RuffLintConfig,
    TomlSortConfig,
)

formatting = FormattingConfig(
    formatters=(
        RuffLintConfig(select=("I", "F")),
        DocfmtConfig.create_recommended(),
        RuffFormatConfig.create_recommended(),
        TomlSortConfig.create_recommended(),
    )
)
```

To ignore individual rules, add `ignore` to `[tool.ruff.lint]` in `pyproject.toml`.

Ruff also formats Python code blocks in `README.md` and in Markdown files within the formatted directories, e.g. `doc`. Each block is formatted like a module, so an argument such as `tools=...` on its own becomes an assignment: show it within a call instead. To leave a block as it is, put it between `<!-- fmt: off -->` and `<!-- fmt: on -->`. To leave all Markdown files as they are, exclude them in `pyproject.toml`:

```toml
[tool.ruff]
extend-exclude = ["*.md"]
```

To use autoflake, black, or isort instead of ruff, use `AutoflakeConfig`, `BlackConfig`, or `IsortConfig`, and add the tools to your development dependencies: the `format` extra doesn't include them.

Anything PyProjKit doesn't manage — extra keys in managed tables, whole unmanaged tables — is simply edited directly in `pyproject.toml` and left untouched by the sync.

### Documentation link

If the [docs workflow](#github-integration) is enabled, the link to the project's documentation defaults to the repository's GitHub Pages site, e.g. `https://me.github.io/my-package/`. Set `documentation_url` if it's elsewhere, such as at a custom domain:

```python
config = ProjectConfig(
    packages="my_package",
    requires_python=RequiresPython((3, 12)),
    documentation_url="https://docs.example.com/",
    tools=create_recommended_tools(),
)
```

It's written to `project.urls` in `pyproject.toml` if `tools.project_metadata` is set, which is off by default, but on in `create_recommended_tools()`. An existing link labeled `documentation` or `docs`, in any case, keeps its label; otherwise it's added as `Documentation`.

To show it in `README.md`, add [markers](#readme-processing).
<!-- pyprojkit-include-end -->

<!-- pyprojkit-include-start file="doc/guide/sync.md" level=2 -->
## Syncing `pyproject.toml`

Formatters and other tools read their settings from `pyproject.toml`, so PyProjKit writes them there — `pyproject.toml` remains the single source of truth for the tools themselves, while `pyprojconf.py` is the single source of truth for you.

### Managed content

The sync engine owns:

- A header comment at the top of `pyproject.toml` noting the file is managed (in part) by PyProjKit
- `project.requires-python`
- With `tools.project_metadata=True`, which is part of the recommended tools, the [documentation link](#documentation-link) in `project.urls`
- Python version classifiers (other classifiers are untouched)
- With `tools.project_metadata=True`, which is part of the recommended tools, `project.description`; see [Description](#project-description)
- Individual key/value pairs within tool tables, each marked with an inline `# pyprojkit-managed` comment
- With `uv_build_backend=True`, `build-system.build-backend` and `build-system.requires`, each marked with an inline `# pyprojkit-tracked` comment: when the installed uv is newer than the required range (or the project isn't on `uv_build` yet), they're updated to `build-backend = "uv_build"` and `uv_build>=X.Y.Z,<X.Y+1.0` for the installed version, the same form `uv init` generates. A requirement whose range already covers the installed uv is left alone, and an older uv never downgrades it. Unlike managed fields, tracked fields can be edited by hand, and disabling the option strips the marker but keeps the fields

The marker comment doubles as bookkeeping: a marked field dropped from your configuration is deleted on the next sync, and a table emptied that way is pruned. (All `# pyprojkit-*` comments are reserved — don't put them on your own fields.)

Everything else — dependencies, `[tool.uv.sources]`, build system (unless `uv_build_backend` is enabled), unmanaged fields inside managed tables, whole unmanaged tables, comments — is preserved. Output is normalized with toml-sort using the same settings as the managed `[tool.tomlsort]` table, so syncing and formatting never fight.

Files synced by PyProjKit < 0.4 (whole-table ownership with a `[tool.pyprojkit]` bookkeeping table) are migrated automatically in a single sync.

Pytest settings are written to the native `[tool.pytest]` table, which requires pytest 9 or later. Managed settings in `[tool.pytest.ini_options]`, used by earlier versions of PyProjKit, are moved there automatically. Pytest doesn't allow using both tables, so sync fails if there are other settings in `[tool.pytest.ini_options]`: move them to `[tool.pytest]` by hand, using native TOML types, e.g. `xfail_strict = true` rather than `"true"`.

Sync also fills in the content between marker comments in other files, if present: [tasks](#doit-tasks) in `dodo.py`, [settings](#sphinx-extension) in Sphinx's `conf.py`, and [parts of the README](#readme-processing).

### Agent skill

PyProjKit generates a `pyprojkit-python` skill in the [Agent Skills](https://agentskills.io) format, usable by any agent which supports it (Claude Code, Codex, Cursor, etc). Its content is derived from your configuration: the Python versions to target, conventions such as placing internal (`_`-prefixed) symbols after public ones of the same kind, and, when `doit` is enabled, a checklist of the workflow tasks you've enabled to run before finishing a task — `doit init` with mkinit, `doit format` with formatting, `doit analysis` with analysis, `doit test` with testing. Commands are prefixed with `<workflow_tool> run` when a workflow tool is configured.

```python
config = ProjectConfig(
    ...,
    tools=replace(ToolsConfig(), skill=SkillConfig()),
)
```

The skill is written to `.claude/skills/pyprojkit-python/SKILL.md` by default; set `SkillConfig.skills_dir` to write it elsewhere, e.g. `skills_dir=".agents/skills"` for agents reading the cross-agent location.

The generated skill file is overwritten on every sync (so it tracks both your configuration and PyProjKit updates) and removed when dropped from the configuration; disable entirely with `skill=None`. The `pyprojkit-` prefix namespaces the skill, so it never collides with your own skills.

With `sphinx` set, the skill also lists the steps to set up documentation; see [Sphinx extension](#sphinx-extension).

### README processing

With `ProjectConfig.process_readme=True`, sync replaces the content between pairs of marker comments in `README.md`. Each feature is only used if its markers are present, and everything outside of the markers is left alone. Markers in code, such as the examples below, are ignored.

#### Badges

To insert badges chosen based on the rest of the configuration, add these markers on consecutive lines, each at the end of a line:

```markdown
<!-- pyprojkit-badges-start -->
<!-- pyprojkit-badges-end -->
```

| Badges | Included if |
| --- | --- |
| Python versions, PyPI version | `tools.publish` or `tools.release` is set |
| Coverage | `tools.test` is set; the image is generated by `doit badges` |
| Ruff | `tools.formatting` includes `RuffLintConfig` or `RuffFormatConfig` |
| Code style: black | `tools.formatting` includes `BlackConfig` |
| Preflight, release, docs workflows | The respective [GitHub workflow](#github-integration) is configured |

You can add other badges outside of the markers. To show them inline with the generated ones, put the start marker on the same line as the preceding badge: a comment at the start of a line begins a new paragraph.

#### Description

To insert `ProjectConfig.description` as a paragraph, add these markers, each on its own line:

```markdown
<!-- pyprojkit-description-start -->
<!-- pyprojkit-description-end -->
```

These also work in documentation pages, i.e. all `.md` files in the Sphinx source directory if `tools.sphinx` is set, even without `process_readme`.

#### Included files

To share content between the README and documentation, write it in a documentation page and include that in the README, with each marker on its own line:

```markdown
<!-- pyprojkit-include-start file="doc/guide/getting-started.md" level=2 -->
<!-- pyprojkit-include-end -->
```

- `file` is the file to include, relative to the project root
- `level` is the level at which to put the file's top-level (`#`) headings, with others shifted accordingly: with `level=2`, `#` becomes `##` and `##` becomes `###`. The default is 1, which leaves headings as they are

Front matter and MyST labels, e.g. `(getting-started)=`, are left out. To link to another page such that it works in both places, give the page a label matching its heading's anchor on GitHub, and link to that: `[Getting started](#getting-started)`.

Sync fails if the file has content which wouldn't work in the README: MyST directives and roles, relative links (besides images of [examples](#example-testcases)), headings which would exceed level 6, or underlined headings.

#### Table of contents

To insert a table of contents linking to the README's headings, add these markers, each on its own line:

```markdown
<!-- pyprojkit-toc-start min=2 max=3 -->
<!-- pyprojkit-toc-end -->
```

- `min` and `max` are the heading levels to list, inclusive, from 1 to 6. The defaults are 2 and 3, which leave out the README's title

It's generated after badges and included files are inserted, so it covers the headings of included files. All headings within the given levels are listed, including any before the table of contents. Links use the same anchors as GitHub, with `-1`, `-2`, etc. added to those of repeated headings.

A README can only have one table of contents.

#### Link to documentation

To insert a paragraph linking to the documentation, add these markers, each on its own line:

```markdown
<!-- pyprojkit-documentation-start -->
<!-- pyprojkit-documentation-end -->
```

It reads "View the full documentation here:", followed by the [documentation link](#documentation-link).

#### Code examples

The code and output of testcases can be inserted as well. These are updated by `doit examples` instead of sync, since it requires running them; see [Example testcases](#example-testcases).

### Check mode

Verify a project is in sync without writing (e.g. in CI):

```bash
pyprojkit sync --check
```

Prints a diff and exits nonzero if `pyproject.toml` or any generated file is out of date.
<!-- pyprojkit-include-end -->

<!-- pyprojkit-include-start file="doc/guide/tasks.md" level=2 -->
## doit tasks

`TaskFactory` creates `doit` tasks pre-wired to the configuration. Add these markers to `dodo.py`, and sync inserts every task enabled by the configuration:

```python
import pyprojkit

__all__ = [
    # pyprojkit-all-start
    # pyprojkit-all-end
]

# pyprojkit-tasks-start
# pyprojkit-tasks-end
```

For example, after sync, with a task of your own:

```python
import pyprojkit

__all__ = [
    # pyprojkit-all-start
    "task_sync",
    "task_format",
    "task_preflight",
    # pyprojkit-all-end
    "task_hello",
]

# pyprojkit-tasks-start
factory = pyprojkit.TaskFactory()
task_sync = factory.create_sync_task()
task_format = factory.create_format_task()
task_preflight = factory.create_preflight_task()
# pyprojkit-tasks-end


def task_hello():
    return {"actions": ["echo hello"]}
```

- The `all` markers go inside of the `__all__` list, so that linters and type checkers don't report the tasks as unused. The `tasks` markers go at the top level, below `import pyprojkit`, which the inserted code uses
- Everything outside of the markers is left alone. To replace an inserted task, assign it again after the end marker
- Run `pyprojkit sync` the first time, as `doit sync` isn't defined yet. Also do so after disabling a tool: until its task is removed from `dodo.py`, `doit` fails to load

Both pairs of markers are optional. To only create some tasks, leave them out and create each one yourself, e.g. `task_sync = pyprojkit.TaskFactory().create_sync_task()`.

| Task | Description |
| --- | --- |
| `sync` | Update `pyproject.toml` from `pyprojconf.py` |
| `format` | Run the configured formatter chain over the project, then update [files included](#included-files) in `README.md` |
| `test` | Run pytest with coverage (HTML + XML) and JUnit output |
| `examples` | Update [examples](#example-testcases) in `README.md` and documentation from testcases |
| `badges` | Generate coverage badge via genbadge, rounded down to a whole percent |
| `publish` | Build and publish via uv (output dir is cleaned first, so stale artifacts are never published) |
| `init` | Generate `__init__.py` files via mkinit |
| `release` | Bump version, tag, publish, and generate release notes (see [Releases](#releases)) |
| `doc` | Build documentation via sphinx (opt-in) |
| `analysis` | Run mypy (with HTML/cobertura reports) and pyright (opt-in) on the project's code paths |
| `preflight` | Run every enabled step (see below) |

The `test` task depends on all tracked and untracked project files which aren't ignored by git (besides `__cache__/`, `__out__/`, and `badges/`), so it's skipped if nothing changed since the last successful run, including when run as a dependency of `badges`. Outside of a git repository, it always runs. Use `doit -a test` to run it regardless.

The `preflight` task runs every enabled step — sync, init, format, analysis, examples, doc, test, badges, nox — continuing past failures, then fails once listing the failed steps. It's meant to be used by developers and CI alike:

```bash
doit preflight             # edit files in place (sync, init, format, examples, badges)
doit preflight --no-test   # skip examples, test, badges and nox
doit preflight --check     # fail if any file would be edited, printing diffs
doit preflight --jobs 1    # run one step at a time
```

Steps which don't edit files (analysis, doc, test, nox) run in parallel after sync, init, format, and examples, and before badges. At most `--jobs` run at a time, by default the number of CPU cores, and the output of each is shown once it finishes. Use `--jobs 1` to run every step one at a time in the order above, showing output as it's produced. This is separate from doit's own `-n` option, which has no effect within `preflight`.

Most of the time saved comes from running the test suite for multiple Python versions at once: the `test` step and each nox session run in parallel if `TestConfig.parallel_safe` is set, as it is by the recommended configuration. If `noxfile.py` has other sessions which run by default, all sessions run one at a time alongside the other steps. Disable `parallel_safe` if your tests can't run alongside another run of themselves in the same checkout, e.g. because they use a fixed port, a shared database, or fixed paths in the project:

```python
test = replace(TestConfig.create_recommended(), parallel_safe=False)
```

The `test` and nox steps then run one after the other, still alongside analysis and doc. This also applies to CI and releases, which run `preflight --check`.

In check mode, the editing steps run on a temporary copy of the project, which is then compared with the original, so the check is exactly "would an edit run change anything" — including interactions between tools, like formatters rewriting files generated by mkinit. Badges are generated from the test results and compared too, so committed badges must be up to date. The same goes for the text and images of [examples](#example-testcases). Check mode is the default when the `CI` environment variable is set, as it is by most CI providers. In GitHub Actions, the output of each step is a collapsible group, and the results are listed in the job summary.

The `format` task passes an explicit list of paths to each formatter — the existing package directories plus the paths in `ProjectConfig.test_paths` and `extra_code_paths` (`src/<package>`, `test`, `doc`, `examples`, root `*.py` and `*.toml` files by default), the latter two accepting glob patterns — so formatters never wander into `.venv` or other unrelated trees. `ProjectConfig.get_code_paths()` resolves the same list for other uses.
<!-- pyprojkit-include-end -->

<!-- pyprojkit-include-start file="doc/guide/examples.md" level=2 -->
## Example testcases

With `tools.examples` and `tools.test` set, both of which are part of the recommended tools, the code and output of testcases can be shown in `README.md` and documentation pages. Since the code shown is the code tested, examples can't go stale unnoticed.

### Writing examples

Load the pytest plugin in the top-level `conftest.py`, e.g. `test/conftest.py`:

```python
pytest_plugins = ["pyprojkit.pytest"]
```

Then write each example as a testcase marked with `@mark.example`:

```python
from pytest import mark


@mark.example
def test_greeting():
    from pathlib import Path

    print("Hello!")
    Path("greeting.md").write_text("Hello, **world**!")
```

The body of the testcase is what's shown, without its signature and docstring, so put imports inside it. It runs in an empty temporary directory, both here and in normal test runs, so it can write files without affecting the project. Fixtures are set up from the original directory. Examples can be in a class, but can't be parametrized.

These comments, each on its own line, control which code is shown:

| Comment | Effect |
| --- | --- |
| `# example: off` | Hide the code which follows, until `# example: on` if any |
| `# example: on` | Show code again |
| `# example: part <name>` | Begin a part which can be shown separately, until the next part if any |

For example, to use a file from the project without showing where it comes from:

```python
@mark.example
def test_read_file(pytestconfig):
    # example: off
    import shutil

    shutil.copy(pytestconfig.rootpath / "assets/logo.svg", "logo.svg")
    # example: on
    from pathlib import Path

    print(len(Path("logo.svg").read_text()))
```

With the recommended formatters, the `format` task fails if there are variables which are never used, such as one assigned on the last line of an example. To keep one, use it in hidden code.

### Showing examples

Add these markers, each on its own line, to `README.md` or a documentation page, then run `doit examples`:

```markdown
<!-- pyprojkit-example-start test="test/test_examples.py::test_greeting" show="code text:greeting.md" -->
<!-- pyprojkit-example-end -->
```

- `test` is the testcase, as given to pytest
- `show` lists what to show, in order, separated by spaces. The default is `code stdout`
- `part` is the part of the code to show, instead of all of it
- `alt` is the alternative text of images, by default based on the file name
- `width` is the width of images, in pixels or percent, e.g. `300` or `50%`

| Item | Shows |
| --- | --- |
| `code` | The testcase's code |
| `stdout` | What it printed from Python, if anything |
| `text:<file>` | The content of a file it wrote, as a code block |
| `image:<file>` | An image it wrote, displayed as an image |

To set the language of a code block, add it in brackets, e.g. `stdout[json]` or `text[html]:page.tmpl`, with `plain` for no highlighting. By default, it's based on the extension for `text`, and is `plain` for `stdout`. An `.svg` file can be shown either way, or both: `show="text:logo.svg image:logo.svg"`.

A testcase can be shown in several places, e.g. to have other text between its code and output. It only runs once.

### Updating examples

The `examples` task runs the testcases which are referenced by markers, then updates `README.md`, the files it includes, and all `.md` files in the Sphinx source directory. Examples in `README.md` require `process_readme=True`. When a page with examples is [included](#included-files) in the README, it's updated there too.

Nothing is written if a testcase fails or is skipped, or if a marker is invalid, e.g. if it refers to a testcase, part or file which doesn't exist.

If formatting uses ruff, the code of examples is formatted as it is by the `format` task. Output is shown exactly as is: if it's Python code, `<!-- fmt: off -->` and `<!-- fmt: on -->` are added around it.

Images are written to `doc/_static/examples` if Sphinx is enabled, else `assets/examples`; set `ExamplesConfig.assets_dir` to use another directory. Commit them along with the pages. Files there which aren't used by any example are listed in a warning, but not removed.

`doit preflight --check` fails if anything generated from an example would change: its code, text, or images. Files are compared exactly, so an example's output must be the same each time and on each machine running the check. Rendered images such as `.png` files may depend on the version of the tool which renders them; if so, use the same version everywhere, or show an `.svg` file instead.

Sphinx only processes images with a `width` if MyST's `html_image` extension is enabled in `conf.py`:

```python
myst_enable_extensions = ["html_image"]
```
<!-- pyprojkit-include-end -->

<!-- pyprojkit-include-start file="doc/guide/release.md" level=2 -->
## Releases

`doit release` makes a release from the branch set by `ReleaseConfig.branch` (default `"main"`), which must be clean and in sync with the remote. It requires the `release` extra, which provides [git-cliff](https://git-cliff.org).

1. Determine the new version and release notes from commits since the last release
2. Run `preflight --check`
3. Ask for confirmation, unless `--yes` is passed or `CI` is set
4. Update the version in `pyproject.toml` and the lock file, commit, tag, and build
5. Push the commit and tag together
6. Publish to PyPI, if `publish` is configured
7. With `--github`, create a GitHub release and trigger the docs workflow

The last release is the closest tag of the form `v<major>.<minor>.<patch>` in the branch's history, and must match the version in `pyproject.toml`. If there's none, the version is released as is. The new version is based on [Conventional Commits](https://www.conventionalcommits.org):

| Commits since the last release | 0.x | 1.0 and later |
| --- | --- | --- |
| Breaking change | minor | major |
| `feat` | patch | minor |
| `fix`, `refactor`, `perf`, `build`, any other | patch | patch |
| Only `chore`, `ci`, `docs`, `style`, `test` | error | error |

To leave a commit out of the release notes, add a `Release-Notes: skip` trailer to its message:

```bash
git commit -m "refactor: rename section" --trailer "Release-Notes: skip"
```

This only affects the notes, not the version, and breaking changes are always listed. Commits left out are printed by `doit release` before it asks for confirmation.

Each line of the notes credits the commit's author, followed by any co-authors from `Co-authored-by` trailers, e.g. `Add command (#12; @alice, @bob)`. AI tools and bots are left out of the co-authors by default. To leave out others, extend `ReleaseConfig.ignored_coauthors`, which is matched against `Name <email>`, ignoring case:

```python
ReleaseConfig(
    ignored_coauthors=(*ReleaseConfig.ignored_coauthors, "<ci@example.com>"),
)
```

```bash
doit release --dry-run         # only show the version and notes
doit release --bump major      # choose the version part to bump, e.g. to go to 1.0
doit release --resume v0.9.2   # finish the release with the given tag
```

A failure before the push undoes the commit and tag. After it, the release can be finished by resuming it, which skips steps already done; while the release commit is the latest on the branch, simply rerunning `doit release` does so.

Without `--github`, nothing depends on GitHub: contributors are credited by the names in commits, and notes are written to `__out__/release/`. With it, they're credited by GitHub username, or by name if they have no matching account, which requires the [GitHub CLI](https://cli.github.com) to be logged in.

To publish from the generated GitHub release workflow, the project must first be configured on PyPI to accept releases from it; see "Initial repo setup" under [GitHub integration](#github-integration).
<!-- pyprojkit-include-end -->

<!-- pyprojkit-include-start file="doc/guide/github.md" level=2 -->
## GitHub integration

Set `ProjectConfig.github` to generate workflows in `.github/workflows` upon sync. Each is opt-in, and they require `workflow_tool="uv"` and `doit`:

```python
from pyprojkit import (
    DocsWorkflowConfig,
    GitHubConfig,
    PreflightWorkflowConfig,
    ReleaseWorkflowConfig,
)

github = GitHubConfig(
    repo="me/my-package",
    preflight_workflow=PreflightWorkflowConfig(
        branches=("main",),
        extra_os=("macos-latest",),
        overrides={"jobs": {"preflight": {"timeout-minutes": 30}}},
    ),
    release_workflow=ReleaseWorkflowConfig(),
    docs_workflow=DocsWorkflowConfig(),
)
```

- `pyprojkit-preflight.yml` runs `doit preflight --check` upon push and for pull requests, i.e. the same checks as a release, and just the tests on any `extra_os`
- `pyprojkit-release.yml` runs `doit release --github` when triggered manually; with `ReleaseWorkflowConfig(use_deploy_key=True)`, it pushes using a [deploy key](#add-a-deploy-key), which allows [requiring the preflight check](#require-the-preflight-check)
- `pyprojkit-docs.yml` builds documentation and deploys it to GitHub Pages, triggered by `doit release --github` or manually

Anything without a dedicated option can be set via `overrides`, which is merged into the generated workflow. Like the agent skill, these files are overwritten on sync and removed when dropped from the configuration. The `pyprojkit-` prefix is reserved: sync removes any `pyprojkit-*.yml` workflow it doesn't generate, such as those from older versions of pyprojkit. Actions are pinned by commit, and uv to the minimum version allowed by the `uv_build` requirement (or `GitHubConfig.uv_version`), so new releases of them don't break existing workflows.

### Native dependencies and setup steps

If the project needs anything which isn't installed by uv, such as native libraries, set `apt_packages` and `setup_steps`:

```python
github = GitHubConfig(
    repo="me/my-package",
    apt_packages=("libcairo2", "ffmpeg"),
    setup_steps=(
        {
            "uses": "actions/setup-node@<commit>",
            "with": {"node-version": "24"},
        },
        {"run": "npm ci"},
    ),
    preflight_workflow=PreflightWorkflowConfig(),
)
```

- `apt_packages` are installed using `apt-get`, without recommended packages. On any `extra_os`, they're only installed if it's Linux
- `setup_steps` are GitHub Actions steps for anything else, added as given. To limit one to certain runners, give it a condition, e.g. `"if": "runner.os == 'macOS'"`

They're added to every job which checks out the project, i.e. those of the preflight and release workflows, and the one which builds documentation. They run in this order, after uv is installed and before the project's own commands. Use these instead of overriding `steps`, which replaces all steps of a job, as lists aren't merged.

Setup steps in the release job run with its permissions, which allow pushing to the repository and publishing to PyPI. Only use third-party actions you trust, and pin them by commit, as tags can be moved.

### Triggering workflows

Trigger workflows from GitHub's Actions tab or the command line:

```bash
gh workflow run pyprojkit-release.yml
gh workflow run pyprojkit-release.yml -f dry_run=true
gh workflow run pyprojkit-release.yml -f bump=minor
gh workflow run pyprojkit-release.yml -f resume=v0.9.2
gh workflow run pyprojkit-docs.yml -f ref=v0.9.2
```

### Initial repo setup

Some features need one-time setup of the repository, using the [GitHub CLI](https://cli.github.com) as an admin of it. The generated agent skill lists the steps which apply to your configuration.

| Step | Needed with |
| --- | --- |
| [Only allow squash merging](#only-allow-squash-merging) (recommended) | `ToolsConfig.release` |
| [Protect the default branch](#protect-the-default-branch) (recommended) | `ProjectConfig.github` |
| [Add a deploy key](#add-a-deploy-key) | `ReleaseWorkflowConfig.use_deploy_key` |
| [Require the preflight check](#require-the-preflight-check) (optional) | `ReleaseWorkflowConfig.use_deploy_key` and `PreflightWorkflowConfig.pull_request` |
| [Enable GitHub Pages](#enable-github-pages) | `GitHubConfig.docs_workflow` |
| [Add a trusted publisher on PyPI](#add-a-trusted-publisher-on-pypi) | `GitHubConfig.release_workflow` and `ToolsConfig.publish` |

Run the commands from a clone of the repository: `gh` fills in `{owner}` and `{repo}`.

#### Only allow squash merging

Each pull request then becomes a single commit whose message is the pull request's title, so the title determines the version bump and the entry in the release notes. With merge commits, these are based on the individual commits instead, and the pull request's title is ignored.

```bash
gh api -X PATCH "repos/{owner}/{repo}" \
  -F allow_squash_merge=true \
  -F allow_merge_commit=false \
  -F allow_rebase_merge=false \
  -f squash_merge_commit_title=PR_TITLE \
  -f squash_merge_commit_message=PR_BODY
```

#### Protect the default branch

This disallows deleting the branch, force pushing to it, and pushing or merging merge commits to it:

```bash
gh api -X POST "repos/{owner}/{repo}/rulesets" \
  -f name='Protect default branch' \
  -f target=branch \
  -f enforcement=active \
  -f 'conditions[ref_name][include][]=~DEFAULT_BRANCH' \
  -F 'conditions[ref_name][exclude][]' \
  -f 'rules[][type]=deletion' \
  -f 'rules[][type]=non_fast_forward' \
  -f 'rules[][type]=required_linear_history'
```

Commits can still be pushed directly, as done by the release workflow. Don't add status checks or required pull requests to this ruleset, as they'd block that workflow. To require the preflight check, set `ReleaseWorkflowConfig.use_deploy_key` and use a [separate ruleset](#require-the-preflight-check) which the workflow can bypass. Private repositories need a paid GitHub plan for rulesets.

#### Add a deploy key

With `ReleaseWorkflowConfig(use_deploy_key=True)`, the release workflow pushes over SSH using a deploy key instead of `GITHUB_TOKEN`, as rulesets can let deploy keys bypass them. The private key is stored only as a GitHub Actions secret named `PYPROJKIT_DEPLOY_KEY`; never put it in `pyprojconf.py` or anywhere else in the repository. The workflow fails right away if the secret is missing.

```bash
(
  set -e

  # 1. generate a key pair in a new temporary directory outside of the repository,
  #    which is deleted at the end, even upon failure (step 4)
  dir=$(mktemp -d)
  trap 'rm -rf "$dir"' EXIT
  ssh-keygen -q -t ed25519 -N '' -C pyprojkit-release -f "$dir/key"

  # 2. add the public key
  gh repo deploy-key add "$dir/key.pub" --allow-write --title pyprojkit-release

  # 3. store the private key, passed via stdin so it's never in arguments or output
  gh secret set PYPROJKIT_DEPLOY_KEY < "$dir/key"

  # 4. the temporary directory is deleted here
)
```

If this fails after adding the public key, delete that using `gh repo deploy-key list` and `gh repo deploy-key delete` before retrying. GitHub also removes the key if you revoke the GitHub CLI's access to your account, in which case repeat these steps.

Unlike pushes made with `GITHUB_TOKEN`, those made with a deploy key trigger workflows. The preflight workflow therefore also runs on the release commit, which is harmless: it only has read access, and doesn't trigger a release. Check any workflows of your own which run upon pushing to the branch or a tag.

#### Require the preflight check

Do this only after [adding the deploy key](#add-a-deploy-key) and pushing the generated workflows to the default branch. It adds a separate ruleset, "Require preflight", which requires the `preflight` job to have passed for a commit before the default branch can be updated to it, but lets deploy keys bypass this:

```bash
app_id=$(gh api apps/github-actions --jq .id)
gh api -X POST "repos/{owner}/{repo}/rulesets" --input - <<< '{
  "name": "Require preflight",
  "target": "branch",
  "enforcement": "active",
  "bypass_actors": [
    {"actor_type": "DeployKey", "actor_id": null, "bypass_mode": "always"}
  ],
  "conditions": {
    "ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}
  },
  "rules": [
    {
      "type": "required_status_checks",
      "parameters": {
        "strict_required_status_checks_policy": false,
        "required_status_checks": [
          {"context": "preflight", "integration_id": '"$app_id"'}
        ]
      }
    }
  ]
}'
```

The ID is that of the GitHub Actions app, so that the check can't be satisfied by a status reported by anything else.

- The bypass applies to every deploy key with write access to the repository, not just this one.
- Commits can no longer be pushed directly to the default branch unless they already passed `preflight`, so changes normally go through pull requests. This also applies to admins, and to running `doit release` locally, which can't push its release commit: use the release workflow instead.
- With `PreflightWorkflowConfig.extra_os`, the separate `test (<os>)` checks aren't covered by requiring `preflight`.

#### Enable GitHub Pages

This sets the source of GitHub Pages to GitHub Actions, as needed by the docs workflow:

```bash
gh api -X POST "repos/{owner}/{repo}/pages" -f build_type=workflow
```

If Pages is already enabled, use `-X PUT` instead to change its source.

#### Add a trusted publisher on PyPI

The release workflow has no PyPI token; instead, PyPI must be configured to accept releases from it, as a [trusted publisher](https://docs.pypi.org/trusted-publishers/). This can only be done on PyPI's website: in the project's publishing settings, or for a project which isn't on PyPI yet, as a pending publisher in [your account's publishing settings](https://pypi.org/manage/account/publishing/). Choose GitHub and enter:

- Owner and repository name: those in `GitHubConfig.repo`
- Workflow name: `pyprojkit-release.yml`
- Environment name: leave blank
<!-- pyprojkit-include-end -->

<!-- pyprojkit-include-start file="doc/guide/nox.md" level=2 -->
## nox sessions

`NoxFactory.create_test_session()` registers a `test` session which, for each pinned interpreter, syncs the project's dev dependency group via uv into the session environment and runs pytest:

```bash
$ nox -l
* test-3.12.13
* test-3.13.13
* test-3.14.6
```

Extra arguments pass through to pytest: `nox -s test-3.12.13 -- -k my_test`.
<!-- pyprojkit-include-end -->

<!-- pyprojkit-include-start file="doc/guide/sphinx.md" level=2 -->
## Sphinx extension

`pyprojkit.sphinx` is a Sphinx extension for API documentation written in MyST and generated by [autodoc2](https://sphinx-autodoc2.readthedocs.io). Install it using the `sphinx` extra, which is part of `all` but not `essentials`, then enable it in `pyprojconf.py`:

```python
config = ProjectConfig(
    ...,
    tools=replace(
        create_recommended_tools(),
        sphinx=SphinxConfig(builtin_extension=True),
    ),
)
```

This is also set by `SphinxConfig.create_recommended()`. Lastly, add [markers](#settings-in-confpy) to `conf.py` and run `doit sync`, which inserts the settings to use it, at least:

```python
extensions = [
    # pyprojkit-extensions-start
    # pyprojkit-extensions-end
]

# pyprojkit-autodoc2-start
# pyprojkit-autodoc2-end
```

- Each symbol is documented only in the module which defines it, and only if it's listed in the module's `__all__` (if any)
- Each module has an index of its classes, functions, etc., separating those it defines (canonical) from those it imports and lists in its `__all__`
- Each symbol lists its aliases, i.e. the other paths from which it can be imported, such as `my_package.MyClass`
- References resolve from any path by which a symbol can be imported, e.g. `my_package.MyClass`, or just `MyClass` if it's exported by the top-level package
- Types from your own packages are shortened to their name in signatures
- Module pages are titled by their full name, but listed in the sidebar by their short name; submodules are only listed there, not on the page of their package

With `builtin_extension=True`:

- Sync installs the extension's CSS and JavaScript in `_static/pyprojkit` in the Sphinx source directory, to be committed along with your documentation. The extension adds them to each page by itself. They're overwritten on sync, and removed when the option is disabled; to override styles, add your own file using `html_css_files`, which is loaded afterwards
- The [agent skill](#agent-skill) includes these steps under "Initial documentation setup", so you can ask an agent to follow them to set up or migrate a project's documentation

### Settings in `conf.py`

Sync replaces the content between these pairs of marker comments in `conf.py` with the recommended settings, so they're kept up to date in each project. Each is optional, and everything outside of the markers is left alone.

| Marker | Inserts |
| --- | --- |
| `general` | `default_role` and `toc_object_entries_show_parents` |
| `extensions` | Recommended extensions, within the `extensions` list. Includes `pyprojkit.sphinx` if `builtin_extension` is set |
| `myst-extensions` | Recommended MyST extensions, within the `myst_enable_extensions` list |
| `autodoc2` | Settings for autodoc2, including the paths of your packages. Requires `builtin_extension` |
| `html` | `html_theme`, `html_title`, `html_baseurl` if the [documentation link](#documentation-link) is known, and `html_static_path` if `builtin_extension` is set. Requires `project` and `release` to be defined above it |

For example, after sync:

```python
extensions = [
    # pyprojkit-extensions-start
    "myst_parser",
    "pyprojkit.sphinx",
    "sphinx.ext.githubpages",
    "sphinx.ext.intersphinx",
    "sphinx_better_fieldlist",
    "sphinx_copybutton",
    # pyprojkit-extensions-end
    "sphinx.ext.todo",
]

# pyprojkit-html-start
html_baseurl = "https://me.github.io/my-package/"
html_theme = "furo"
html_title = f"{project} {release}"
html_static_path = ["_static"]
# pyprojkit-html-end
```

Put your own items outside of the markers, as above. To change a setting, assign it again after the end marker. The theme, [furo](https://pradyunsg.me/furo/), and extensions which aren't part of Sphinx are installed by the `sphinx` extra.

### Field lists

[sphinx-better-fieldlist](https://mm21.github.io/sphinx-better-fieldlist/), one of the recommended extensions, renders field lists such as "Parameters" and "Raises" as definition lists. It requires Python 3.13 or later and isn't installed on older versions, so build documentation using a newer one.

It needs MyST's `fieldlist` extension to parse field lists in docstrings, which the `myst-extensions` marker includes.
<!-- pyprojkit-include-end -->

<!-- pyprojkit-include-start file="doc/guide/paths.md" level=2 -->
## Path conventions

All tasks share the same layout:

- `__cache__/`: caches (doit db, pytest cache, coverage data, nox envs)
- `__out__/`: generated artifacts (`test/` coverage + JUnit results, `doc/html`, `analysis/`, `uv/` build artifacts)
- `badges/`: generated badge SVGs
- `src/<package>`: package sources consumed by the `init` task; the containing directory is configurable via `ProjectConfig.source_path` (default `"src"`, `"."` for a flat layout), and per package via `PackageSpec`, e.g. `packages=("my_package", PackageSpec("my_plugin", source_path="plugins"))`; tests live in `ProjectConfig.test_paths` (default `("test",)`), which is also synced to pytest's `testpaths`
<!-- pyprojkit-include-end -->

<!-- pyprojkit-include-start file="doc/guide/sharing.md" level=2 -->
## Sharing configuration

There is no profile registry: a shared configuration is just a function or global in a module you control, which each project imports.

```python
# in your shared module, e.g. mycompany_config.py
from dataclasses import replace

from pyprojkit import AnalysisConfig, ToolsConfig, create_recommended_tools


def create_mycompany_tools() -> ToolsConfig:
    return replace(create_recommended_tools(), analysis=AnalysisConfig())
```

```python
# in each project's pyprojconf.py
from mycompany_config import create_mycompany_tools

from pyprojkit import ProjectConfig, PythonVersions, RequiresPython

config = ProjectConfig(
    packages="my_package",
    requires_python=RequiresPython((3, 12)),
    pinned_python=PythonVersions(3, (12, 14)),
    tools=create_mycompany_tools(),
)
```

New formatters are equally pluggable: subclass `BaseFormatterConfig` (declaring the tool's `[tool.X]` table and command line) and include it in a `FormattingConfig` — the sync engine and format task pick it up automatically.
<!-- pyprojkit-include-end -->
