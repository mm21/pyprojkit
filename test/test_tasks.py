import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from doit.action import PythonAction
from doit.exceptions import TaskFailed
from doit.loader import load_tasks
from doit.task import Task
from genbadge import Badge

from pyprojkit import (
    AnalysisConfig,
    ConfigError,
    MkinitConfig,
    NoxConfig,
    PackageSpec,
    ProjectConfig,
    PythonVersions,
    RuffFormatConfig,
    SphinxConfig,
    TaskFactory,
    TestConfig,
    ToolsConfig,
    tasks,
)
from pyprojkit._run import run


def test_disabled_task(project: Path, config: ProjectConfig):
    minimal = replace(config, tools=ToolsConfig())
    with pytest.raises(ConfigError, match="tools.formatting.*pyprojkit sync"):
        TaskFactory(config=minimal).create_format_task()


def test_format_task(project: Path):
    factory = TaskFactory()
    task = factory.create_format_task()()
    assert task.name == "format"

    # actions in formatter order
    cmds = [_py_action(action).args[0] for action in task.actions[:-1]]
    assert [cmd[0] for cmd in cmds] == [
        "ruff",
        "docfmt",
        "ruff",
        "toml-sort",
    ]

    # docfmt returns 0 when it writes changes in-place
    assert _py_action(task.actions[1]).args[1] == {0}

    # existing dirs and root files aggregated
    assert cmds[0][:3] == ["ruff", "check", "--fix"]
    assert cmds[2][:2] == ["ruff", "format"]

    lint_cmd = cmds[0]
    assert "src/fixture_pkg" in lint_cmd and "test" in lint_cmd
    assert "pyprojconf.py" in lint_cmd
    assert "pyproject.toml" not in lint_cmd
    assert cmds[3] == ["toml-sort", "-i", "pyproject.toml"]


def test_test_task(project: Path):
    task = TaskFactory().create_test_task()()
    assert task.name == "test"
    pytest_cmd = _py_action(task.actions[1]).args[0]
    assert "--cov=fixture_pkg" in pytest_cmd
    assert str(Path("__out__/test/junit.xml")) in " ".join(pytest_cmd)


def test_test_task_file_dep(project: Path):
    """
    Test task depends on all files not ignored by git, besides generated ones.
    """

    def git(*args: str):
        subprocess.run(["git", *args], cwd=project, check=True, capture_output=True)

    def get_file_dep() -> set[str]:
        return set(TaskFactory().create_test_task()().file_dep)

    def write(name: str, content: str = ""):
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    # not a git repo: no dependencies, so the task always runs
    assert get_file_dep() == set()

    git("init")
    write(".gitignore", "ignored/\n__pycache__/\n")
    write("ignored/file.txt")
    write("test/deleted.py")
    write("badges/cov.svg")
    git("add", ".")
    (project / "test/deleted.py").unlink()

    # untracked, with generated files not ignored
    write("test/data/untracked é.json")
    write("__cache__/.coverage")
    write("__out__/test/junit.xml")

    assert get_file_dep() == {
        ".gitignore",
        "pyproject.toml",
        "pyprojconf.py",
        "src/fixture_pkg/__init__.py",
        "test/data/untracked é.json",
    }


def test_badges_task(project: Path):
    task = TaskFactory().create_badges_task()()
    assert task.name == "badges"
    assert task.targets == ["badges/cov.svg"]
    assert task.file_dep == {"__out__/test/cov/coverage.xml"}


@pytest.mark.parametrize(
    ("lines", "branches", "text"),
    [
        ((1999, 2000), (0, 0), "99%"),  # not rounded up
        ((2000, 2000), (0, 0), "100%"),
        ((2000, 2000), (999, 1000), "99%"),
        ((29, 100), (0, 0), "29%"),  # exact despite 0.29 * 100 < 29
        ((0, 0), (0, 0), "0%"),
    ],
)
def test_coverage_badge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    lines: tuple[int, int],
    branches: tuple[int, int],
    text: str,
):
    # render locally instead of using shields.io
    as_svg = Badge.as_svg
    monkeypatch.setattr(Badge, "as_svg", lambda self, use_shields: as_svg(self))

    def format_attrs(name: tuple[str, str], covered: int, valid: int) -> str:
        rate = covered / valid if valid else 0
        return f'{name[0]}-rate="{rate}" {name[1]}-covered="{covered}" {name[1]}-valid="{valid}"'

    xml_path, badge_path = tmp_path / "coverage.xml", tmp_path / "cov.svg"
    xml_path.write_text(
        f'<coverage complexity="0" {format_attrs(("line", "lines"), *lines)} '
        f"{format_attrs(('branch', 'branches'), *branches)}/>"
    )
    tasks._write_coverage_badge(xml_path, badge_path)
    assert f">{text}<" in badge_path.read_text()


def test_publish_task(project: Path):
    task = TaskFactory().create_publish_task()()
    assert task.name == "publish"
    # first action cleans the output dir
    assert _py_action(task.actions[0]).args[0] == Path("__out__/uv")
    build_cmd = _py_action(task.actions[1]).args[0]
    assert build_cmd[:3] == ["uv", "build", "--out-dir"]


def test_normalize_svg(tmp_path: Path):
    """
    Attributes are sorted, so that the same badge is always the same file.
    """
    path = tmp_path / "badge.svg"
    path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="2" height="1">'
        '<rect y="2" x="1" /></svg>'
    )
    tasks._normalize_svg(path)
    assert path.read_text() == (
        '<svg xmlns="http://www.w3.org/2000/svg" height="1" width="2">'
        '<rect x="1" y="2" /></svg>'
    )


def test_run_publish_task(project: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Only newly built artifacts are published.
    """
    out_dir = Path("__out__/uv")
    out_dir.mkdir(parents=True)
    (out_dir / "stale.whl").touch()
    cmds: list[list[str]] = []

    def fake_run(cmd: list[str]):
        cmds.append(cmd)
        if cmd[1] == "build":
            out_dir.mkdir()
            (out_dir / "pkg.whl").touch()
            (out_dir / "pkg.tar.gz").touch()

    monkeypatch.setattr(tasks, "run", fake_run)
    actions = tasks._task_actions(TaskFactory().create_publish_task())
    assert tasks._run_actions(actions) is None
    assert cmds == [
        ["uv", "build", "--out-dir", str(out_dir)],
        ["uv", "publish", str(out_dir / "pkg.tar.gz"), str(out_dir / "pkg.whl")],
    ]


def test_opt_in_tasks(
    project: Path, config: ProjectConfig, monkeypatch: pytest.MonkeyPatch
):
    factory = TaskFactory()

    # analysis not configured
    with pytest.raises(ConfigError, match="tools.analysis"):
        factory.create_analysis_task()

    # sphinx not configured
    with pytest.raises(ConfigError, match="tools.sphinx"):
        factory.create_doc_task()

    # mkinit enabled by recommended config
    task = factory.create_init_task()()
    assert _py_action(task.actions[0]).args[0][:2] == ["mkinit", "src/fixture_pkg"]

    # enable analysis
    enabled = replace(
        config,
        tools=replace(config.tools, analysis=AnalysisConfig.create_recommended()),
    )
    (project / "doc").mkdir()
    (project / "examples" / "sub").mkdir(parents=True)
    (project / "examples" / "sub" / "example.py").write_text("")
    task = TaskFactory(config=enabled).create_analysis_task()()
    cmds = _run_task(task, monkeypatch)
    assert [cmd[0] for cmd in cmds] == ["mypy", "pyright"]
    # top-level files are included, toml files and dirs without python files aren't
    # (the fixture's test dir is empty)
    expected = ["src/fixture_pkg", "examples", "pyprojconf.py"]
    assert cmds[0][-3:] == expected
    assert cmds[1][-3:] == expected

    # override packages location
    flat = replace(enabled, source_path=".")
    factory = TaskFactory(config=flat)
    task = factory.create_init_task()()
    assert _py_action(task.actions[0]).args[0][:2] == ["mkinit", "fixture_pkg"]

    # multiple packages: mkinit runs on each, coverage covers each
    multi = replace(
        enabled, packages=("fixture_pkg", PackageSpec("other", source_path="lib"))
    )
    factory = TaskFactory(config=multi)
    task = factory.create_init_task()()
    assert [_py_action(a).args[0][1] for a in task.actions] == [
        "src/fixture_pkg",
        "lib/other",
    ]
    pytest_cmd = _py_action(factory.create_test_task()().actions[1]).args[0]
    assert "--cov=fixture_pkg" in pytest_cmd and "--cov=other" in pytest_cmd


def test_preflight_task(
    project: Path,
    config: ProjectConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    # record commands instead of running them, failing format and pytest
    cmds = _fake_run(monkeypatch, fail={"ruff", "pytest"})
    monkeypatch.setattr(tasks, "sync", lambda *_: None)
    monkeypatch.setattr(
        tasks,
        "_write_coverage_badge",
        lambda *_: cmds.append(("genbadge", Path.cwd())),
    )
    monkeypatch.setattr(tasks, "_normalize_svg", lambda _: None)

    task_creator = TaskFactory(config=_enable_all(config)).create_preflight_task()
    task = task_creator(check=False, no_test=False, jobs=1)
    assert task.name == "preflight"

    # all steps run in order despite failures, which are reported at the end
    result = _run_preflight(task)
    assert isinstance(result, TaskFailed)
    assert result.message == (
        "Failed steps:\n- format: ruff failed\n- test: pytest failed"
    )
    assert [cmd for cmd, _ in cmds] == [
        "mkinit",
        "ruff",  # remaining formatters skipped
        "mypy",
        "pyright",
        "sphinx-build",
        "pytest",
        "genbadge",
        "nox",
    ]

    # edits made in place
    assert {cwd for _, cwd in cmds} == {project}

    # test steps skipped
    cmds.clear()
    result = _run_preflight(task_creator(check=False, no_test=True, jobs=1))
    assert isinstance(result, TaskFailed)
    assert result.message == "Failed steps:\n- format: ruff failed"
    assert [cmd for cmd, _ in cmds] == [
        "mkinit",
        "ruff",
        "mypy",
        "pyright",
        "sphinx-build",
    ]
    assert "Skipping: nox" in capsys.readouterr().out


def test_preflight_check_ruff(
    project: Path, config: ProjectConfig, tmp_path_factory: pytest.TempPathFactory
):
    """
    Files ignored by git are left alone in the sandbox, as they are in the project.
    """
    package = project / "src/fixture_pkg"
    (project / ".gitignore").write_text("_generated.py\n")
    (package / "_generated.py").write_text("x  = 1\n")
    (package / "module.py").write_text("x  = 1\n")

    sandbox = tmp_path_factory.mktemp("sandbox")
    tasks._populate_sandbox(config, project, sandbox)
    original = tasks._snapshot(sandbox)
    cmd = RuffFormatConfig().command(["src"], [])
    run(cmd, cwd=sandbox)

    # the default cache directory isn't considered a change
    assert (sandbox / ".ruff_cache").is_dir()
    assert tasks._compare(original, tasks._snapshot(sandbox)) == [
        "src/fixture_pkg/module.py"
    ]


def test_preflight_check(
    project: Path,
    config: ProjectConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    init_path = Path("src/fixture_pkg/__init__.py")
    sync_path = Path(".claude/skills/pyprojkit-python/SKILL.md")

    def format_init(cmd: list[str]):
        init_path.write_text("x = 1\n")

    def write_results(cmd: list[str]):
        for path in (
            Path("__out__/test/junit.xml"),
            Path("__out__/test/cov/coverage.xml"),
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("<results/>")

    def write_badge(xml_path: Path, badge_path: Path):
        # reads results from the test step
        assert xml_path.is_file()
        badge_path.write_text("<svg/>")
        cmds.append(("genbadge", Path.cwd()))

    cmds = _fake_run(
        monkeypatch,
        effects={
            "ruff": format_init,
            "pytest": write_results,
        },
    )
    monkeypatch.setattr(tasks, "_write_coverage_badge", write_badge)
    monkeypatch.setattr(tasks, "_normalize_svg", lambda _: None)
    task_creator = TaskFactory(config=_enable_all(config)).create_preflight_task()
    stale_path = Path(".github/workflows/pyprojkit-old.yml")
    stale_path.parent.mkdir(parents=True)
    stale_path.touch()
    original = _snapshot(project)

    # edits made in sandbox and compared, real sync included
    result = _run_preflight(task_creator(check=True, no_test=False))
    assert isinstance(result, TaskFailed)
    assert result.message == (
        "Failed steps:\n- check: would change "
        f"{sync_path.as_posix()}, {stale_path.as_posix()}, badges/cov.svg, pyproject.toml, "
        f"{init_path.as_posix()}"
    )
    out = capsys.readouterr().out
    assert f"+++ {init_path.as_posix()} (edited)\n" in out
    assert "\n+<svg/>\n" in out  # no trailing newline

    # project untouched besides test results; edits made elsewhere, others in project
    assert {
        p: c for p, c in _snapshot(project).items() if "__out__" not in p.parts
    } == original
    cwds = dict(cmds)
    assert cwds["mkinit"] != project
    assert cwds["ruff"] == cwds["genbadge"] == cwds["mkinit"]
    assert cwds["mypy"] == cwds["pytest"] == cwds["nox"] == project

    # passes once edits are applied
    _run_preflight(task_creator(check=False, no_test=False))
    capsys.readouterr()
    assert _run_preflight(task_creator(check=True, no_test=False)) is None
    assert "would change" not in capsys.readouterr().out


def test_preflight_parallel(
    project: Path,
    config: ProjectConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    """
    Steps which don't edit files run at the same time, between those which do, without
    interleaving their output.
    """
    sessions = ["test-3.12.1", "test-3.13.1"]
    parallel = {"mypy", "sphinx-build", "pytest", *sessions}
    barrier = threading.Barrier(len(parallel), timeout=30)
    cmds: list[str] = []

    def fake_run(cmd: list[str], expect_rc: int | set[int] = 0):
        name = cmd[-1] if cmd[0] == "nox" else cmd[0]
        cmds.append(name)
        if name in parallel:
            # only passes once all are running
            barrier.wait()
            code = f"print('{name} 1', flush=True); print('{name} 2')"
            run([sys.executable, "-c", code])
        if name in ("sphinx-build", sessions[0]):
            sys.exit(f"{name} failed")

    monkeypatch.setattr(tasks, "run", fake_run)
    monkeypatch.setattr(tasks, "sync", lambda *_: None)
    monkeypatch.setattr(tasks, "_list_nox_sessions", lambda _: sessions)
    monkeypatch.setattr(
        tasks, "_write_coverage_badge", lambda *_: cmds.append("genbadge")
    )
    monkeypatch.setattr(tasks, "_normalize_svg", lambda _: None)
    config = replace(
        _enable_all(config),
        pinned_python=PythonVersions(
            3, (12, 13), patch_overrides={(3, 12): "3.12.1", (3, 13): "3.13.1"}
        ),
    )
    task_creator = TaskFactory(config=config).create_preflight_task()

    # failures reported in step order
    result = _run_preflight(
        task_creator(check=False, no_test=False, jobs=len(parallel))
    )
    assert isinstance(result, TaskFailed)
    assert result.message == (
        "Failed steps:\n- doc: sphinx-build failed\n"
        "- nox (test-3.12.1): test-3.12.1 failed"
    )

    start = next(i for i, c in enumerate(cmds) if c in parallel)
    assert cmds[0] == "mkinit"
    assert "ruff" in cmds[1:start]
    assert set(cmds[start:-1]) == {*parallel, "pyright"}
    assert cmds[-1] == "genbadge"

    out = capsys.readouterr().out
    for name in parallel:
        assert f"\n{name} 1\n{name} 2\n" in out.replace("\r\n", "\n")


def test_preflight_not_parallel_safe(
    project: Path, config: ProjectConfig, monkeypatch: pytest.MonkeyPatch
):
    """
    Test steps don't overlap each other, but do overlap other steps.
    """
    assert not TestConfig().parallel_safe
    assert TestConfig.create_recommended().parallel_safe

    lock = threading.Lock()
    barrier = threading.Barrier(3, timeout=30)
    cmds: list[list[str]] = []

    def fake_run(cmd: list[str], expect_rc: int | set[int] = 0):
        cmds.append(cmd)
        if cmd[0] in ("pytest", "nox"):
            assert lock.acquire(blocking=False), "test steps overlap"
            # give the other step a chance to overlap
            time.sleep(0.2)
            if cmd[0] == "pytest":
                barrier.wait()
            lock.release()
        elif cmd[0] in ("mypy", "sphinx-build"):
            barrier.wait()

    monkeypatch.setattr(tasks, "run", fake_run)
    monkeypatch.setattr(tasks, "sync", lambda *_: None)
    monkeypatch.setattr(tasks, "_write_coverage_badge", lambda *_: None)
    monkeypatch.setattr(tasks, "_normalize_svg", lambda _: None)
    config = _enable_all(config)
    config = replace(config, tools=replace(config.tools, test=TestConfig()))
    task_creator = TaskFactory(config=config).create_preflight_task()

    assert _run_preflight(task_creator(check=False, no_test=False, jobs=8)) is None
    assert ["nox"] in cmds  # not split by version


@pytest.mark.parametrize(
    ("sessions", "split"),
    [
        (["test-3.12.1", "test-3.13.1"], True),
        (["test-3.12.1"], False),
        (["test-3.12.1", "test-3.13.1", "lint"], False),
        ([], False),
    ],
)
def test_split_nox_step(
    project: Path,
    config: ProjectConfig,
    monkeypatch: pytest.MonkeyPatch,
    sessions: list[str],
    split: bool,
):
    """
    Sessions only run separately if they're all known to be independent.
    """
    versions = PythonVersions(
        3, (12, 13), patch_overrides={(3, 12): "3.12.1", (3, 13): "3.13.1"}
    )
    monkeypatch.setattr(tasks, "_list_nox_sessions", lambda _: sessions)
    factory = TaskFactory(config=replace(config, pinned_python=versions))
    steps = [tasks._Step("test", lambda _: []), tasks._Step("nox", lambda _: [])]

    names = [step.name for step in factory._split_nox_step(steps)]
    expected = [f"nox ({s})" for s in sessions] if split else ["nox"]
    assert names == ["test", *expected]


def test_list_nox_sessions(project: Path):
    assert tasks._list_nox_sessions(project) == []  # no noxfile

    (project / "noxfile.py").write_text(
        "import nox\n\n"
        "@nox.session(python=['3.12.1', '3.13.1'])\ndef test(session): ...\n\n"
        "@nox.session(default=False)\ndef other(session): ...\n"
    )
    assert tasks._list_nox_sessions(project) == ["test-3.12.1", "test-3.13.1"]


def test_preflight_invalid_jobs(project: Path, config: ProjectConfig):
    task = TaskFactory(config=config).create_preflight_task()(jobs=0)
    result = _run_preflight(task)
    assert isinstance(result, TaskFailed)
    assert result.message == "--jobs must be at least 1, got 0"


def test_run_actions():
    """
    Actions fail as they do in doit, and later ones aren't run.
    """
    ran: list[str] = []

    def error():
        raise ValueError("invalid")

    def run_actions(func: Callable[[], object]) -> str | None:
        return tasks._run_actions([(func, (), {}), (ran.append, ("next",), {})])

    assert run_actions(error) == "ValueError: invalid"
    assert run_actions(lambda: False) == "action returned False"
    assert run_actions(lambda: TaskFailed("failed")) == "failed"
    assert not ran
    assert run_actions(lambda: None) is None
    assert ran == ["next"]


def test_print_output(capsys: pytest.CaptureFixture[str]):
    """
    Output always ends with a newline, so that what follows is on its own line.
    """
    for output in ("a", "b\n", ""):
        tasks._print_output(output)
    assert capsys.readouterr().out == "a\nb\n"


def test_preflight_sync_only(
    project: Path, config: ProjectConfig, capsys: pytest.CaptureFixture[str]
):
    """
    There may not be any steps to run in parallel.
    """
    minimal = replace(config, tools=ToolsConfig())
    task_creator = TaskFactory(config=minimal).create_preflight_task()
    assert _run_preflight(task_creator(check=False, no_test=False, jobs=2)) is None
    out = capsys.readouterr().out
    assert "##### Step: sync\n" in out
    assert "at a time" not in out


def test_preflight_interrupt(
    project: Path, config: ProjectConfig, monkeypatch: pytest.MonkeyPatch
):
    """
    Interrupting a parallel step stops preflight instead of being reported as a failure.
    """

    def interrupt(cmd: list[str]):
        raise KeyboardInterrupt

    _fake_run(monkeypatch, effects={"mypy": interrupt})
    badges: list[object] = []
    monkeypatch.setattr(tasks, "sync", lambda *_: None)
    monkeypatch.setattr(tasks, "_write_coverage_badge", lambda *a: badges.append(a))

    task_creator = TaskFactory(config=_enable_all(config)).create_preflight_task()
    with pytest.raises(KeyboardInterrupt):
        _run_preflight(task_creator(check=False, no_test=False, jobs=2))
    assert not badges


def test_compare(capsys: pytest.CaptureFixture[str]):
    """
    Binary files are listed rather than diffed.
    """
    old = {"a.png": b"\x89a", "b.png": b"\0", "c.txt": b"a\n", "d": b"\0"}
    new = {"a.png": b"\x89b", "c.txt": b"b\n", "d": b"\0", "e.png": b"\xff"}
    assert tasks._compare(old, new) == ["a.png", "b.png", "c.txt", "e.png"]
    assert capsys.readouterr().out == (
        "Binary file a.png would be changed\n"
        "Binary file b.png would be removed\n"
        "--- c.txt (on disk)\n+++ c.txt (edited)\n@@ -1 +1 @@\n-a\n+b\n"
        "Binary file e.png would be created\n"
    )


def test_preflight_github_actions(
    project: Path,
    config: ProjectConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    summary = project / "summary.md"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    _fake_run(monkeypatch, fail={"mypy"})
    monkeypatch.setattr(tasks, "sync", lambda *_: None)

    task_creator = TaskFactory(config=_enable_all(config)).create_preflight_task()
    result = _run_preflight(task_creator(check=False, no_test=True, jobs=1))
    assert isinstance(result, TaskFailed)

    # failures are printed outside of the group, which is collapsed
    out = capsys.readouterr().out
    assert "::group::Step: format\n::endgroup::\n::group::Step: analysis\n" in out
    assert "::endgroup::\n##### Failed: analysis: mypy failed\n" in out
    assert summary.read_text(encoding="utf-8") == (
        "### Preflight\n\n| Step | Result |\n| --- | --- |\n"
        "| sync | ✅ passed |\n| init | ✅ passed |\n| format | ✅ passed |\n"
        "| analysis | ❌ failed |\n| examples | skipped |\n| doc | ✅ passed |\n"
        "| test | skipped |\n| badges | skipped |\n| nox | skipped |\n"
        "\n```text\nanalysis: mypy failed\n```\n"
    )


@pytest.mark.parametrize(
    ("args", "env", "params"),
    [
        (["preflight"], None, (False, False, os.cpu_count())),
        (["preflight", "--check", "--no-test"], None, (True, True, os.cpu_count())),
        (["preflight", "--jobs", "2"], None, (False, False, 2)),
        (["preflight"], "true", (True, False, os.cpu_count())),
        (["preflight"], "false", (False, False, os.cpu_count())),
    ],
)
def test_preflight_params(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    args: list[str],
    env: str | None,
    params: tuple[bool, bool, int],
):
    """
    doit passes command-line parameters to the `preflight` task, with check mode
    defaulting to whether running in CI and jobs to the number of CPU cores.
    """
    if env is None:
        monkeypatch.delenv("CI", raising=False)
    else:
        monkeypatch.setenv("CI", env)

    namespace = {"task_preflight": TaskFactory().create_preflight_task()}
    loaded = {task.name: task for task in load_tasks(namespace, args=args)}
    assert _py_action(loaded["preflight"].actions[0]).args == params


def _enable_all(config: ProjectConfig) -> ProjectConfig:
    return replace(
        config,
        tools=replace(
            config.tools,
            analysis=AnalysisConfig.create_recommended(),
            nox=NoxConfig.create_recommended(),
            mkinit=MkinitConfig.create_recommended(),
            sphinx=SphinxConfig(),
        ),
    )


def _fake_run(
    monkeypatch: pytest.MonkeyPatch,
    fail: set[str] | None = None,
    effects: dict[str, Callable[[list[str]], None]] | None = None,
) -> list[tuple[str, Path]]:
    """
    Record commands with their working directory instead of running them, failing or
    applying effects for the given commands.
    """
    cmds: list[tuple[str, Path]] = []

    def run(cmd: list[str], expect_rc: int | set[int] = 0):
        cmds.append((cmd[0], Path.cwd()))
        if effects and cmd[0] in effects:
            effects[cmd[0]](cmd)
        if fail and cmd[0] in fail:
            sys.exit(f"{cmd[0]} failed")

    monkeypatch.setattr(tasks, "run", run)
    return cmds


def _run_preflight(task: Task) -> object:
    """
    Run task's action through doit, which replaces stdout while running it.
    """
    task.init_options()
    return _py_action(task.actions[0]).execute(out=sys.stdout)


def _snapshot(root: Path) -> dict[Path, bytes]:
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _run_task(task: Task, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """
    Run task's actions, recording commands instead of running them.
    """
    cmds: list[list[str]] = []
    monkeypatch.setattr(tasks, "run", lambda cmd, expect_rc=0: cmds.append(cmd))
    for action in task.actions:
        action = _py_action(action)
        action.py_callable(*action.args, **action.kwargs)
    return cmds


def _py_action(action: object) -> PythonAction:
    assert isinstance(action, PythonAction)
    return action
