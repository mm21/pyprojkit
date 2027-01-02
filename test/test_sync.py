import contextlib
import io
import runpy
import sys
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import tomlkit
from tomlkit.items import Array, Table

from pyprojkit import (
    DEFAULT_PATCH_VERSIONS,
    AnalysisConfig,
    ConfigError,
    FormattingConfig,
    PackageSpec,
    ProjectConfig,
    PythonVersions,
    ToolsConfig,
    sync,
)
from pyprojkit.cli import main
from pyprojkit.config.project import SkillConfig, SphinxConfig
from pyprojkit.config.tools import BlackConfig, PyrightConfig, TomlSortConfig
from pyprojkit.skill import render_skill
from pyprojkit.sync import _get_uv_version, render

HEADER = "# managed (in part) by pyprojkit: https://github.com/mm21/pyprojkit"

_PROJECT = '[project]\nname = "fixture-pkg"\nversion = "0.1.0"\n'

SKILL_PATH = Path(".claude") / "skills" / "pyprojkit-python" / "SKILL.md"


def test_render_managed_content(project: Path, config: ProjectConfig):
    text = (project / "pyproject.toml").read_text()
    new = render(config, text)
    doc = tomlkit.parse(new)

    # requires-python and classifiers
    project_table = _get_table(doc, "project")
    assert project_table["requires-python"] == ">=3.12,<4.0"
    classifiers_item = project_table["classifiers"]
    assert isinstance(classifiers_item, Array)
    classifiers = list(classifiers_item)
    assert "Programming Language :: Python :: 3.12" in classifiers
    assert "Programming Language :: Python :: 3.13" in classifiers
    assert "Programming Language :: Python :: 3.11" not in classifiers
    # non-version classifiers preserved
    assert "Development Status :: 3 - Alpha" in classifiers
    assert "Typing :: Typed" in classifiers

    # managed fields
    assert _get_table(doc, "tool.ruff")["cache-dir"] == "__cache__/ruff"
    assert _get_table(doc, "tool.ruff.lint")["select"] == [
        "I",
        "F",
        "UP",
        "B",
        "C4",
        "SIM",
    ]
    assert _get_table(doc, "tool.pytest").unwrap() == {
        "addopts": ["--import-mode=importlib", "-v", "-rap"],
        "cache_dir": "__cache__/pytest",
        "testpaths": ["test"],
    }
    assert _get_table(doc, "tool.coverage.run")["data_file"] == "__cache__/.coverage"
    assert _get_table(doc, "tool.doit")["dep_file"] == "__cache__/.doit.db"
    assert _get_table(doc, "tool.nox")["default_venv_backend"] == "uv"

    # no bookkeeping table
    assert "pyprojkit" not in _get_table(doc, "tool")

    # foreign content preserved
    assert _get_table(doc, "tool.custom")["keep"] is True
    dependencies = project_table["dependencies"]
    assert isinstance(dependencies, Array)
    assert list(dependencies) == ["requests>=2,<3"]


def test_managed_comments(project: Path, config: ProjectConfig):
    sync(config, project)
    text = (project / "pyproject.toml").read_text()

    # header comment at the top
    assert text.startswith(HEADER + "\n")

    # managed fields, requires-python, and version classifiers are marked
    assert 'requires-python = ">=3.12,<4.0"  # pyprojkit-managed' in text
    assert '"Programming Language :: Python :: 3.12",  # pyprojkit-managed' in text
    assert 'testpaths = ["test"]  # pyprojkit-managed' in text
    assert 'cache-dir = "__cache__/ruff"  # pyprojkit-managed' in text

    # tables are no longer marked as a whole
    assert "[tool.ruff]  #" not in text
    assert "managed by pyprojkit" not in text

    # unmanaged content is not marked
    for line in text.splitlines():
        if "Development Status" in line or "[tool.custom]" in line:
            assert "pyprojkit" not in line


def test_header_comment(project: Path, config: ProjectConfig):
    text = (project / "pyproject.toml").read_text()
    once = render(config, text)
    twice = render(config, once)
    assert once.count(HEADER) == 1
    assert twice.count(HEADER) == 1


def test_classifier_comments_preserved(config: ProjectConfig):
    text = """\
[project]
classifiers = [
  # Get the list of trove classifiers here: https://pypi.org/classifiers/
  "Development Status :: 3 - Alpha",
  "Programming Language :: Python :: 3.11",  # managed by pyprojkit
  # about cpython
  "Programming Language :: Python :: Implementation :: CPython",
  "Typing :: Typed"  # we ship py.typed
]
name = "fixture-pkg"
version = "0.1.0"
"""
    new = render(config, text)

    assert (
        "  # Get the list of trove classifiers here: https://pypi.org/classifiers/\n"
        '  "Development Status :: 3 - Alpha",' in new
    )
    assert (
        "  # about cpython\n"
        '  "Programming Language :: Python :: Implementation :: CPython",' in new
    )
    assert '"Typing :: Typed"  # we ship py.typed' in new

    # dropped version classifier takes its (legacy) managed marker with it
    assert "3.11" not in new
    assert "managed by pyprojkit" not in new
    assert render(config, new) == new


def test_classifier_comments_trailing(config: ProjectConfig):
    """
    Comments after the last remaining classifier are kept at the end.
    """
    text = """\
[project]
classifiers = [
  "Development Status :: 3 - Alpha",
  "Programming Language :: Python :: 3.11"  # oldest version
  # add more here
]
name = "fixture-pkg"
version = "0.1.0"
"""
    new = render(config, text)
    assert '3.13"  # pyprojkit-managed\n  # oldest version\n  # add more here\n]' in new
    assert "3.11" not in new
    assert render(config, new) == new


def test_idempotent(project: Path, config: ProjectConfig):
    text = (project / "pyproject.toml").read_text()
    once = render(config, text)
    twice = render(config, once)
    assert once == twice


def test_field_preservation(project: Path, config: ProjectConfig):
    sync(config, project)
    path = project / "pyproject.toml"

    # add a user-managed field with a comment inside a managed table
    text = path.read_text().replace(
        "[tool.ruff]",
        "[tool.ruff]\nline-length = 100  # ours",
    )
    path.write_text(text)
    sync(config, project)

    text = path.read_text()
    assert "line-length = 100  # ours" in text
    doc = tomlkit.parse(text)
    ruff = _get_table(doc, "tool.ruff")
    assert ruff["cache-dir"] == "__cache__/ruff"


def test_migration_legacy_format(config: ProjectConfig):
    legacy = """\
[project]
classifiers = [
  "Development Status :: 3 - Alpha",
  "Programming Language :: Python :: 3.11"  # managed by pyprojkit
]
name = "fixture-pkg"
requires-python = ">=3.11"  # managed by pyprojkit
version = "0.1.0"

[tool.black]  # managed by pyprojkit
preview = true
quiet = true
target-version = ["py311"]

[tool.custom]
keep = true

[tool.docfmt]  # managed by pyprojkit
line-length = 100
recursive = false

[tool.pyprojkit]  # managed by pyprojkit
managed = ["tool.black", "tool.docfmt", "tool.pyprojkit"]
"""
    new = render(config, legacy)

    assert "managed by pyprojkit" not in new
    doc = tomlkit.parse(new)
    tool = _get_table(doc, "tool")
    assert "pyprojkit" not in tool
    # legacy tables were fully owned: fields not in config are purged
    docfmt = _get_table(doc, "tool.docfmt")
    assert "line-length" not in docfmt
    assert docfmt["recursive"] is True
    # black is no longer among the recommended formatters
    assert "black" not in tool
    assert _get_table(doc, "tool.custom")["keep"] is True

    assert render(config, new) == new


def test_out_of_order_tables(config: ProjectConfig):
    text = """\
[project]
name = "fixture-pkg"
version = "0.1.0"

[tool.ruff]
cache-dir = "other"

[tool.custom]
keep = true

[tool.ruff.extra]
foo = 1
"""
    new = render(config, text)

    assert 'cache-dir = "__cache__/ruff"  # pyprojkit-managed' in new
    doc = tomlkit.parse(new)
    assert _get_table(doc, "tool.custom")["keep"] is True
    assert _get_table(doc, "tool.ruff.extra")["foo"] == 1
    assert render(config, new) == new


def test_sync_write_and_check(project: Path, config: ProjectConfig):
    # out of sync initially
    with _quiet():
        assert sync(config, project, check=True) is False

    # write, then in sync
    assert sync(config, project) is True
    assert sync(config, project, check=True) is True


def test_purge_dropped_tool(project: Path, config: ProjectConfig):
    sync(config, project)
    doc = tomlkit.parse((project / "pyproject.toml").read_text())
    assert "docfmt" in _get_table(doc, "tool")

    # drop all formatters except black and toml-sort
    slim = replace(
        config,
        tools=replace(
            config.tools,
            formatting=FormattingConfig(
                formatters=(
                    BlackConfig.create_recommended(),
                    TomlSortConfig.create_recommended(),
                )
            ),
        ),
    )
    sync(slim, project)

    doc = tomlkit.parse((project / "pyproject.toml").read_text())
    tool = _get_table(doc, "tool")
    assert "docfmt" not in tool
    assert "autoflake" not in tool
    assert "ruff" not in tool
    assert "black" in tool
    # foreign table survives purge
    assert _get_table(doc, "tool.custom")["keep"] is True


def test_purge_prunes_empty_parents(project: Path, config: ProjectConfig):
    sync(config, project)

    # disable testing -> pytest/coverage tables removed entirely
    no_test = replace(config, tools=replace(config.tools, test=None))
    sync(no_test, project)

    doc = tomlkit.parse((project / "pyproject.toml").read_text())
    tool = _get_table(doc, "tool")
    assert "pytest" not in tool
    assert "coverage" not in tool


def test_purge_split_table(project: Path, config: ProjectConfig):
    """
    A dropped tool's tables are purged even if they aren't adjacent.
    """
    marker = "# pyprojkit-managed"
    path = project / "pyproject.toml"
    path.write_text(
        f"""\
{path.read_text()}
[tool.ruff]
cache-dir = "__cache__/ruff"  {marker}

[tool.other]
keep = true

[tool.ruff.lint]
select = ["I"]  {marker}
"""
    )
    sync(replace(config, tools=ToolsConfig()), project)
    tool = _get_table(tomlkit.parse(path.read_text()), "tool")
    assert tool.unwrap() == {"custom": {"keep": True}, "other": {"keep": True}}


def test_missing_project_table(config: ProjectConfig):
    with pytest.raises(ConfigError, match=r"no \[project\] table"):
        render(config, "[tool.custom]\nkeep = true\n")


def test_missing_pyproject(tmp_path: Path, config: ProjectConfig):
    with pytest.raises(ConfigError, match="pyproject.toml' not found"):
        sync(config, tmp_path)


def test_purge_keeps_user_fields(project: Path, config: ProjectConfig):
    sync(config, project)
    path = project / "pyproject.toml"

    # user field inside a managed table survives purge of the managed fields
    path.write_text(
        path.read_text().replace(
            "[tool.pytest]",
            '[tool.pytest]\nmarkers = ["slow"]',
        )
    )
    no_test = replace(config, tools=replace(config.tools, test=None))
    sync(no_test, project)

    doc = tomlkit.parse(path.read_text())
    pytest_table = _get_table(doc, "tool.pytest")
    markers = pytest_table["markers"]
    assert isinstance(markers, Array)
    assert list(markers) == ["slow"]
    assert "addopts" not in pytest_table
    # empty foreign table is never pruned
    assert "coverage" not in _get_table(doc, "tool")


@pytest.mark.parametrize("marker", ["  # pyprojkit-managed", ""])
def test_migrate_pytest_ini(project: Path, config: ProjectConfig, marker: str):
    text = (project / "pyproject.toml").read_text()
    ini = f'\n[tool.pytest.ini_options]\naddopts = "-v"{marker}\n'
    new = render(config, text + ini)
    assert new == render(config, text)
    assert "ini_options" not in new


def test_migrate_pytest_ini_unmanaged(project: Path, config: ProjectConfig):
    """
    Settings which aren't managed are neither dropped nor left in a conflicting table.
    """
    text = (project / "pyproject.toml").read_text()
    text += '\n[tool.pytest.ini_options]\naddopts = "-v"\nxfail_strict = "true"\n'
    with pytest.raises(ConfigError, match="native TOML types: xfail_strict$"):
        render(config, text)

    # left alone if pytest isn't managed
    no_test = replace(config, tools=replace(config.tools, test=None))
    assert 'xfail_strict = "true"' in render(no_test, text)


@pytest.mark.parametrize("lint_first", [False, True])
def test_purge_split_tables(config: ProjectConfig, lint_first: bool):
    """
    Dropping a tool keeps the user's fields if its tables are separated by another one.
    """
    marker = "# pyprojkit-managed"
    tables = [
        f'[tool.ruff]\ncache-dir = "__cache__/ruff"  {marker}\n',
        f'[tool.ruff.lint]\nignore = ["E501"]\nselect = ["I"]  {marker}\n',
    ]
    first, last = reversed(tables) if lint_first else tables
    text = f"{_PROJECT}\n{first}\n[tool.custom]\nkeep = true\n\n{last}"

    new = render(replace(config, tools=ToolsConfig()), text)
    assert _get_table(tomlkit.parse(new), "tool").unwrap() == {
        "custom": {"keep": True},
        "ruff": {"lint": {"ignore": ["E501"]}},
    }
    assert "[tool.ruff]\n" not in new
    assert render(replace(config, tools=ToolsConfig()), new) == new


@pytest.mark.parametrize("user_first", [False, True])
def test_purge_split_parents(config: ProjectConfig, user_first: bool):
    """
    Emptied parents are also only removed where they don't have the user's fields.
    """
    tables = [
        '[tool.coverage.run]\ndata_file = ".coverage"  # pyprojkit-managed\n',
        "[tool.coverage.html]\nskip_empty = true\n",
    ]
    first, last = reversed(tables) if user_first else tables
    text = f"{first}\n{_PROJECT}\n{last}"

    new = render(replace(config, tools=ToolsConfig()), text)
    assert tomlkit.parse(new).unwrap()["tool"] == {
        "coverage": {"html": {"skip_empty": True}}
    }


@pytest.mark.parametrize("sub_first", [False, True])
def test_migrate_pytest_ini_split(config: ProjectConfig, sub_first: bool):
    """
    Settings to be moved by hand are found in all parts of a split table.
    """
    tables = [
        '[tool.pytest.ini_options]\ntestpaths = "test"\n',
        "[tool.pytest.ini_options.plugin]\nkeep = true\n",
    ]
    first, last = reversed(tables) if sub_first else tables
    text = f"{_PROJECT}\n{first}\n[tool.custom]\nkeep = true\n\n{last}"
    with pytest.raises(ConfigError, match="native TOML types: plugin$"):
        render(config, text)


def test_skills_sync(project: Path, config: ProjectConfig):
    sync(config, project)
    skill = project / SKILL_PATH
    assert skill.is_file()
    content = skill.read_text()

    # hand edits are overwritten
    skill.write_text("edited")
    assert sync(config, project) is True
    assert skill.read_text() == content

    # drift is reported in check mode
    skill.unlink()
    with _quiet():
        assert sync(config, project, check=True) is False
    sync(config, project)
    assert skill.is_file()

    # moving to another directory prunes the default one
    custom = replace(
        config,
        tools=replace(config.tools, skill=SkillConfig(skills_dir=".agents/skills")),
    )
    sync(custom, project)
    assert (project / ".agents" / "skills" / "pyprojkit-python" / "SKILL.md").is_file()
    assert not (project / ".claude").exists()
    sync(config, project)

    # disabling the skill prunes it (and emptied directories)
    no_skill = replace(config, tools=replace(config.tools, skill=None))
    sync(no_skill, project)
    assert not skill.exists()
    assert not (project / ".claude").exists()


def test_sphinx_assets(project: Path, config: ProjectConfig):
    def enable(sphinx: SphinxConfig | None) -> ProjectConfig:
        return replace(config, tools=replace(config.tools, sphinx=sphinx))

    static = project / "doc" / "_static"
    css = static / "pyprojkit" / "pyprojkit.css"
    js = static / "pyprojkit" / "pyprojkit.js"

    # off by default
    sync(enable(SphinxConfig()), project)
    assert not static.exists()

    enabled = enable(SphinxConfig.create_recommended())
    with _quiet():
        assert sync(enabled, project, check=True) is False
    assert not static.exists()
    sync(enabled, project)
    content = css.read_text()
    assert "em.sig-param" in content
    assert js.is_file()
    assert sync(enabled, project, check=True) is True

    # hand edits are overwritten, and stale files removed, but not the project's own
    css.write_text("edited")
    stale = css.with_name("stale.css")
    stale.touch()
    custom = static / "custom.css"
    custom.touch()
    sync(enabled, project)
    assert css.read_text() == content
    assert not stale.exists()

    for sphinx in (SphinxConfig(), None):
        sync(enabled, project)
        sync(enable(sphinx), project)
        assert not css.parent.exists()
        assert custom.is_file()

    sync(enable(SphinxConfig(source_dir="docs", builtin_extension=True)), project)
    assert (project / "docs/_static/pyprojkit/pyprojkit.css").is_file()


def test_skill_doc_setup(config: ProjectConfig):
    def render_setup(sphinx: SphinxConfig, **kwargs: Any) -> str:
        tools = replace(config.tools, sphinx=sphinx)
        content = render_skill(replace(config, tools=tools, **kwargs))
        return content.split("## Initial documentation setup")[1].split("\n## ")[0]

    assert "## Initial documentation setup" not in render_skill(config)

    content = render_setup(SphinxConfig())
    assert "pyprojkit.sphinx" not in content
    assert "`uv run doit sync` to fill in the markers" in content
    assert "sphinx_better_fieldlist" in content
    assert "`uv run doit doc`" in content

    content = render_setup(
        SphinxConfig(source_dir="docs/src", builtin_extension=True),
        documentation_url="https://docs.example.com/",
    )
    assert "`pyprojkit.sphinx` replaces `autodoc2`" in content
    assert "`docs/src/api` to `.gitignore`" in content
    assert "`api/fixture_pkg/fixture_pkg`" in content
    assert "`docs/src/_static/pyprojkit`" in content
    assert "sphinx_better_fieldlist" in content
    assert "# pyprojkit-html-start" in content
    assert "parents[2]" in content
    assert "tomllib.loads(" in content
    assert "intersphinx_mapping = {" in content


def test_skill_content(config: ProjectConfig):
    content = render_skill(config)
    assert content.startswith("---\nname: pyprojkit-python\n")
    assert "Python 3.12+" in content
    assert "Tested Python versions: 3.12, 3.13." in content
    for task in ("init", "format", "test"):
        assert f"`uv run doit {task}`" in content
    # analysis is disabled in the fixture config
    assert "doit analysis" not in content
    assert "## Conventions" in content

    # without a workflow tool, commands are run directly
    minimal = replace(config, tools=ToolsConfig(skill=SkillConfig()))
    content = render_skill(minimal)
    assert "## Before finishing a task" not in content
    assert "## Conventions" in content
    assert "`pyprojkit sync`" in content

    poetry = replace(config, tools=replace(config.tools, workflow_tool="poetry"))
    assert "`poetry run doit test`" in render_skill(poetry)

    # without doit, tasks aren't listed and sync is run via the CLI
    no_doit = replace(config, tools=replace(config.tools, doit=None))
    content = render_skill(no_doit)
    assert "doit" not in content
    assert "`uv run pyprojkit sync`" in content
    assert (
        "\nFor changes which may behave differently across Python versions, run "
        "`uv run nox`" in content
    )

    analysis = replace(
        config,
        tools=replace(config.tools, analysis=AnalysisConfig(pyright=PyrightConfig())),
    )
    assert "`uv run doit analysis`: runs static analysis (pyright)" in render_skill(
        analysis
    )

    # tracked fields are explained only when there are any
    assert "pyprojkit-tracked" not in render_skill(config)
    assert "pyprojkit-tracked" in render_skill(replace(config, uv_build_backend=True))


def test_skill_packages(config: ProjectConfig):
    packages = ("fixture_pkg", PackageSpec("other", source_path="lib"))
    content = render_skill(replace(config, packages=packages))
    assert (
        "- The project's packages live in:\n"
        "  - `fixture_pkg`: `src/fixture_pkg`\n"
        "  - `other`: `lib/other`\n"
    ) in content


def test_check_reports_all_drift(project: Path, config: ProjectConfig):
    sync(config, project)

    # introduce drift in both pyproject.toml and a skill file
    path = project / "pyproject.toml"
    path.write_text(
        path.read_text().replace('testpaths = ["test"]', 'testpaths = ["t"]')
    )
    (project / SKILL_PATH).unlink()

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert sync(config, project, check=True) is False
    assert "pyproject.toml" in out.getvalue()
    assert "SKILL.md" in out.getvalue()


def test_cli(project: Path):
    with _quiet():
        assert main(["sync", "--check"]) == 1
    assert main(["sync"]) == 0
    assert main(["sync", "--check"]) == 0


def test_cli_no_conf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    with _quiet():
        assert main(["sync"]) == 2


def test_cli_module(project: Path, monkeypatch: pytest.MonkeyPatch):
    """
    The CLI can be run as a module, exiting with its return code.
    """
    monkeypatch.setattr(sys, "argv", ["pyprojkit", "sync", "--check"])
    # run a new copy, leaving the imported one alone
    monkeypatch.delitem(sys.modules, "pyprojkit.cli")
    with _quiet(), pytest.raises(SystemExit) as e:
        runpy.run_module("pyprojkit.cli", run_name="__main__")
    assert e.value.code == 1


@contextlib.contextmanager
def _quiet() -> Iterator[None]:
    """
    Suppress stdout/stderr since pytest runs with capture disabled (-s).
    """
    with (
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        yield


def _get_table(doc: tomlkit.TOMLDocument, path: str) -> Table:
    item: Any = doc
    for key in path.split("."):
        item = item[key]
    assert isinstance(item, Table)
    return item


def test_sync_locks(project: Path, config: ProjectConfig, lock_calls: list[list[str]]):
    sync(config, project)
    assert lock_calls == [["uv", "lock"]]

    # locks even when already in sync (manual pyproject.toml edits)
    lock_calls.clear()
    sync(config, project)
    assert lock_calls == [["uv", "lock"]]

    lock_calls.clear()

    # check mode never locks
    (project / "pyproject.toml").write_text("[project]\nname = 'x'\n")
    sync(config, project, check=True)
    assert lock_calls == []

    # poetry
    poetry = replace(config, tools=replace(config.tools, workflow_tool="poetry"))
    sync(poetry, project)
    assert lock_calls == [["poetry", "lock"]]


def test_typed(project: Path, config: ProjectConfig):
    typed_config = replace(config, typed=True)
    marker = project / "src" / "fixture_pkg" / "py.typed"
    path = project / "pyproject.toml"

    assert sync(typed_config, project, check=True) is False
    assert not marker.exists()

    sync(typed_config, project)
    assert marker.is_file()
    assert marker.read_text() == ""
    text = path.read_text()
    assert '"Typing :: Typed"  # pyprojkit-managed' in text
    assert sync(typed_config, project, check=True) is True

    # existing marker is left untouched
    marker.write_text("partial\n")
    sync(typed_config, project)
    assert marker.read_text() == "partial\n"

    # disabling removes the managed classifier but keeps py.typed
    sync(config, project)
    assert "Typing :: Typed" not in path.read_text()
    assert marker.is_file()


def test_untyped_classifier_preserved(config: ProjectConfig):
    text = """\
[project]
classifiers = [
  "Typing :: Typed"  # ours
]
name = "fixture-pkg"
version = "0.1.0"
"""
    unpinned = replace(config, pinned_python=None)
    assert '"Typing :: Typed"  # ours' in render(config, text)
    assert '"Typing :: Typed"  # ours' in render(unpinned, text)


def test_python_version_file(project: Path, config: ProjectConfig):
    version_config = replace(
        config,
        pinned_python=[PythonVersions(3, (14, 14)), PythonVersions(3, (12, 12))],
        python_version_file=True,
    )
    path = project / ".python-version"

    # not written unless enabled
    sync(config, project)
    assert not path.exists()

    assert sync(version_config, project, check=True) is False
    assert not path.exists()

    sync(version_config, project)
    assert path.read_text() == f"{DEFAULT_PATCH_VERSIONS[(3, 14)]}\n"
    assert sync(version_config, project, check=True) is True

    # patch overrides apply
    override_config = replace(
        version_config,
        pinned_python=[
            PythonVersions(3, (14, 14), patch_overrides={(3, 14): "3.14.99"}),
            PythonVersions(3, (12, 12)),
        ],
    )
    sync(override_config, project)
    assert path.read_text() == "3.14.99\n"

    # stale contents are overwritten
    path.write_text("3.14\n")
    assert sync(override_config, project, check=True) is False
    sync(override_config, project)
    assert path.read_text() == "3.14.99\n"

    # disabling keeps the file
    sync(config, project)
    assert path.read_text() == "3.14.99\n"


def test_uv_build_backend(
    project: Path, config: ProjectConfig, monkeypatch: pytest.MonkeyPatch
):
    uv_config = replace(config, uv_build_backend=True)
    path = project / "pyproject.toml"

    def build_system() -> Any:
        return tomlkit.parse(path.read_text())["build-system"]

    def set_uv_version(version: tuple[int, int, int]):
        monkeypatch.setattr(
            sys.modules["pyprojkit.sync"], "_get_uv_version", lambda: version
        )

    # not updated unless enabled
    set_uv_version((0, 13, 5))
    sync(config, project)
    assert list(build_system()["requires"]) == ["uv_build>=0.11.6,<0.12.0"]

    # within range: values left as-is, but marked as tracked
    set_uv_version((0, 11, 9))
    assert sync(uv_config, project, check=True) is False
    sync(uv_config, project)
    assert list(build_system()["requires"]) == ["uv_build>=0.11.6,<0.12.0"]
    assert 'build-backend = "uv_build"  # pyprojkit-tracked' in path.read_text()
    assert '<0.12.0"]  # pyprojkit-tracked' in path.read_text()
    assert sync(uv_config, project, check=True) is True

    # older: never downgraded
    set_uv_version((0, 10, 0))
    assert sync(uv_config, project, check=True) is True

    # newer: updated
    set_uv_version((0, 13, 5))
    assert sync(uv_config, project, check=True) is False
    sync(uv_config, project)
    assert build_system()["build-backend"] == "uv_build"
    assert list(build_system()["requires"]) == ["uv_build>=0.13.5,<0.14.0"]
    assert sync(uv_config, project, check=True) is True

    # other build backends are replaced
    text = path.read_text().replace(
        'build-backend = "uv_build"', 'build-backend = "hatchling.build"'
    )
    path.write_text(text.replace("uv_build>=0.13.5,<0.14.0", "hatchling"))
    sync(uv_config, project)
    assert build_system()["build-backend"] == "uv_build"
    assert list(build_system()["requires"]) == ["uv_build>=0.13.5,<0.14.0"]

    # missing build-system is added; 1.x bumps the major version
    path.write_text(path.read_text().split("[build-system]")[0])
    set_uv_version((1, 2, 3))
    sync(uv_config, project)
    assert build_system()["build-backend"] == "uv_build"
    assert list(build_system()["requires"]) == ["uv_build>=1.2.3,<2.0.0"]
    assert path.read_text().count("# pyprojkit-tracked") == 2

    # disabling strips the markers but keeps the fields
    sync(config, project)
    assert "pyprojkit-tracked" not in path.read_text()
    assert build_system()["build-backend"] == "uv_build"
    assert list(build_system()["requires"]) == ["uv_build>=1.2.3,<2.0.0"]


@pytest.mark.parametrize("spec", ["", ">=0.11.6", ">=0.11.6,<=0.12"])
def test_uv_build_unbounded(
    project: Path, config: ProjectConfig, monkeypatch: pytest.MonkeyPatch, spec: str
):
    """
    A requirement without an exclusive upper bound covers any newer uv.
    """
    monkeypatch.setattr(
        sys.modules["pyprojkit.sync"], "_get_uv_version", lambda: (0, 13, 5)
    )
    path = project / "pyproject.toml"
    path.write_text(path.read_text().replace(">=0.11.6,<0.12.0", spec))
    sync(replace(config, uv_build_backend=True), project)
    build_system = _get_table(tomlkit.parse(path.read_text()), "build-system")
    assert build_system.unwrap()["requires"] == [f"uv_build{spec}"]


def test_get_uv_version():
    major, minor, patch = _get_uv_version()
    assert major >= 0 and minor >= 0 and patch >= 0


@pytest.mark.parametrize(
    ("script", "message"),
    [
        (None, "Failed to get uv version"),
        ("exit 1", "Failed to get uv version"),
        ("echo uv unknown", "Failed to parse uv version: 'uv unknown"),
    ],
)
def test_get_uv_version_invalid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str | None, message: str
):
    if script is not None:
        path = tmp_path / "uv"
        path.write_text(f"#!/bin/sh\n{script}\n")
        path.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(ConfigError, match=message):
        _get_uv_version()
