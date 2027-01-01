"""
`doit` task factories.

Usage in a project's `dodo.py`:

```python
from pyprojkit import TaskFactory

factory = TaskFactory()  # auto-loads ./pyprojconf.py

task_sync = factory.create_sync_task()
task_format = factory.create_format_task()
task_test = factory.create_test_task()
task_badges = factory.create_badges_task()
task_publish = factory.create_publish_task()
```

or equivalently: `globals().update(factory.create_all_tasks())`.
"""

from __future__ import annotations

import contextlib
import difflib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from doit import task_params
from doit.action import PythonAction
from doit.exceptions import BaseFail, TaskFailed
from doit.task import Task
from doit.tools import create_folder

from . import _paths
from ._examples import get_assets_dir, sync_examples
from ._format import format_readme
from ._readme import find_included_files
from ._release import ReleaseError, ReleaseOptions, Releaser
from ._run import capture_output, cleanup_dir, get_env, run
from ._workflows import WORKFLOWS_DIR, WORKFLOWS_PATTERN
from .config.base import ConfigError
from .config.project import ProjectConfig, SkillConfig
from .discovery import load_config
from .skill import SKILL_NAME
from .sync import sync

__all__ = [
    "TaskFactory",
]

type TaskCreator = Callable[..., Task]

type _Action = tuple[Callable[..., Any], Sequence[Any], dict[str, Any]]


def _run_all(commands: list[list[str]]) -> TaskFailed | None:
    """
    Run every command even if an earlier one fails, failing if any did.
    """
    failures: list[str] = []
    for cmd in commands:
        try:
            run(cmd)
        except SystemExit as e:
            failures.append(str(e.code))

    if failures:
        return TaskFailed("\n".join(failures))
    return None


def _run_actions(actions: list[_Action]) -> str | None:
    """
    Run actions in order with doit's semantics, stopping at the first failure.

    :return: Error message upon failure
    """
    for func, args, kwargs in actions:
        try:
            result = func(*args, **kwargs)
        except SystemExit as e:
            return str(e.code)
        except Exception as e:
            return f"{type(e).__name__}: {e}"

        if result is False:
            return "action returned False"
        if isinstance(result, BaseFail):
            return result.message

    return None


def _task_actions(creator: TaskCreator) -> list[_Action]:
    """
    Get the actions of the task created by the given creator.
    """
    return [
        (action.py_callable, action.args, action.kwargs)
        for action in creator().actions
        if isinstance(action, PythonAction)
    ]


def _list_nox_sessions(root: Path) -> list[str]:
    """
    Get the names of the sessions which nox runs by default.

    :return: Names, or empty list if they can't be determined
    """
    try:
        result = subprocess.run(
            ["nox", "--list", "--json"],
            cwd=root,
            env=get_env(),
            capture_output=True,
            check=True,
        )
        return [session["session"] for session in json.loads(result.stdout)]
    except (OSError, subprocess.CalledProcessError, ValueError):
        return []


def _in_ci() -> bool:
    """
    Check whether running in CI, per the `CI` environment variable set by most CI
    providers.
    """
    return os.environ.get("CI", "").lower() not in ("", "0", "false", "no")


@contextlib.contextmanager
def _log_section(title: str) -> Iterator[None]:
    """
    Print a heading for the output within the context, as a collapsible group if running
    in GitHub Actions.
    """
    if os.environ.get("GITHUB_ACTIONS") != "true":
        print(f"##### {title}", flush=True)
        yield
        return

    print(f"::group::{title}", flush=True)
    try:
        yield
    finally:
        print("::endgroup::", flush=True)


def _print_output(output: str):
    """
    Print captured output, replacing characters which stdout can't encode.
    """
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    text = output.encode(encoding, errors="replace").decode(encoding)
    if text and not text.endswith("\n"):
        text += "\n"
    print(text, end="", flush=True)


def _write_job_summary(results: dict[str, str], failures: list[str]):
    """
    Add the result of each preflight step to the job summary if running in GitHub
    Actions.
    """
    if not (path := os.environ.get("GITHUB_STEP_SUMMARY")):
        return

    lines = ["### Preflight", "", "| Step | Result |", "| --- | --- |"]
    lines += [f"| {name} | {result} |" for name, result in results.items()]
    if failures:
        lines += ["", "```text", *failures, "```"]
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _populate_sandbox(config: ProjectConfig, root: Path, sandbox: Path):
    """
    Copy the files which preflight steps may edit into the sandbox: root files, code
    paths, the package, documentation, images of examples, badges, and generated skills
    and workflows.
    """
    # ruff only respects .gitignore in what looks like a git repository
    (sandbox / ".git").mkdir()

    for path in root.iterdir():
        if path.is_file():
            shutil.copy2(path, sandbox / path.name)

    for path in (root / WORKFLOWS_DIR).glob(WORKFLOWS_PATTERN):
        if path.is_file():
            dest = sandbox / path.relative_to(root)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)

    skills_dirs = {SkillConfig().skills_dir}
    if skill := config.tools.skill:
        skills_dirs.add(skill.skills_dir)

    dirs = [
        *config.get_code_paths(root),
        *(package.path for package in config.resolved_packages),
        _paths.BADGES_PATH,
        *(Path(d) / SKILL_NAME for d in skills_dirs),
    ]
    if sphinx := config.tools.sphinx:
        dirs.append(Path(sphinx.source_dir))
    if config.tools.examples:
        # upon error, the examples step fails with the same one
        with contextlib.suppress(ConfigError):
            dirs.append(Path(get_assets_dir(config)))

    # sorted so parents come first and nested dirs are skipped
    copied: list[Path] = []
    for rel in sorted(dirs):
        if any(rel.is_relative_to(c) for c in copied) or not (root / rel).is_dir():
            continue
        shutil.copytree(
            root / rel, sandbox / rel, ignore=shutil.ignore_patterns("__pycache__")
        )
        copied.append(rel)

    readme = root / "README.md"
    if config.process_readme and readme.is_file():
        # upon error, the sync step fails with the same one
        with contextlib.suppress(ConfigError):
            for path in find_included_files(root, readme.read_text()):
                dest = sandbox / path.relative_to(root.resolve())
                if not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, dest)


def _snapshot(root: Path) -> dict[str, bytes]:
    """
    Get the contents of all files under the given root, keyed by relative path,
    excluding caches and outputs.
    """
    # ruff creates its default cache directory if not configured to use another
    excluded = {_paths.CACHE_PATH, _paths.OUT_PATH, Path(".ruff_cache")}
    return {
        rel.as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
        and "__pycache__" not in (rel := path.relative_to(root)).parts
        and Path(rel.parts[0]) not in excluded
    }


def _compare(old: dict[str, bytes], new: dict[str, bytes]) -> list[str]:
    """
    Print a diff of each changed file, or just its name if binary, returning their
    paths.
    """
    changed = sorted(p for p in old.keys() | new.keys() if old.get(p) != new.get(p))
    for path in changed:
        if any(_is_binary(files.get(path, b"")) for files in (old, new)):
            action = (
                "created"
                if path not in old
                else "removed"
                if path not in new
                else "changed"
            )
            print(f"Binary file {path} would be {action}", flush=True)
            continue
        diff = difflib.unified_diff(
            old.get(path, b"").decode(errors="replace").splitlines(keepends=True),
            new.get(path, b"").decode(errors="replace").splitlines(keepends=True),
            fromfile=f"{path} (on disk)",
            tofile=f"{path} (edited)",
        )
        # terminate lines lacking a newline (at end of file) so they don't run together
        print("".join(line.rstrip("\n") + "\n" for line in diff), end="", flush=True)
    return changed


def _is_binary(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return b"\0" in data


def _split_code_paths(paths: list[Path]) -> tuple[list[str], list[str]]:
    """
    Split code paths into python paths (directories and non-TOML files) and TOML files.
    """
    py_paths: list[str] = []
    toml_paths: list[str] = []
    for path in paths:
        (toml_paths if path.suffix == ".toml" else py_paths).append(str(path))
    return py_paths, toml_paths


def _has_python_files(path: Path) -> bool:
    """
    Check whether the directory contains any python source or stub files, recursively.
    """
    return any(p.suffix in (".py", ".pyi") for p in path.rglob("*"))


def _get_project_files(root: Path) -> list[str]:
    """
    Get all tracked and untracked files in the project which aren't ignored by git,
    relative to the given root.

    Excludes paths written by tasks, as badges are normally tracked and the others may
    not be ignored.

    :return: Files, or empty list if not in a git repository
    """
    cmd = ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    try:
        result = subprocess.run(cmd, cwd=root, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return []

    generated = (_paths.CACHE_PATH, _paths.OUT_PATH, _paths.BADGES_PATH)
    files = {Path(os.fsdecode(f)) for f in result.stdout.split(b"\0") if f}
    return sorted(
        str(file)
        for file in files
        # tracked files may have been deleted
        if (root / file).is_file()
        and not any(file.is_relative_to(g) for g in generated)
    )


def _write_coverage_badge(xml_path: Path, badge_path: Path):
    """
    Write badge with the total coverage rounded down to a whole percent, so that 100%
    means everything is covered.
    """
    # only installed with the `test` extra
    from genbadge import Badge
    from genbadge.utils_coverage import get_color, get_coverage_stats

    stats: Any = get_coverage_stats(str(xml_path))  # attributes are untyped
    covered = stats.lines_covered + stats.branches_covered
    valid = stats.lines_valid + stats.branches_valid
    percent = 100 * covered // valid if valid else 0

    badge = Badge("coverage", f"{percent}%", get_color(stats))
    badge.write_to(badge_path, use_shields=True)


def _normalize_svg(path: Path | str):
    """
    Rewrite SVG with attributes sorted, as genbadge doesn't order them
    deterministically.
    """
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    tree = ET.parse(path)
    for elem in tree.iter():
        attrib = sorted(elem.attrib.items())
        elem.attrib.clear()
        elem.attrib.update(attrib)
    tree.write(path, encoding="unicode")


class TaskFactory:
    """
    Factory for `doit` tasks, configured by the project's `pyprojconf.py`.
    """

    _config: ProjectConfig
    _root: Path
    _test_root: Path

    def __init__(
        self,
        config: ProjectConfig | None = None,
        root: Path | str | None = None,
    ):
        self._root = Path(root) if root else Path.cwd()
        self._test_root = self._root
        self._config = config or load_config(self._root)
        _paths.CACHE_PATH.mkdir(parents=True, exist_ok=True)

    def create_sync_task(self) -> TaskCreator:
        """
        Create `sync` task which updates `pyproject.toml` from `pyprojconf.py`.
        """
        config, root = self._config, self._root

        def task_sync() -> Task:
            return Task(
                "sync",
                actions=[(sync, (config, root))],
                targets=[],
                file_dep=[],
                doc="Sync pyproject.toml from pyprojconf.py",
            )

        return task_sync

    def create_format_task(self) -> TaskCreator:
        """
        Create `format` task which runs the configured formatters, then updates files
        included in `README.md`.
        """
        config, root = self._config, self._root
        formatting = self._require(config.tools.formatting, "tools.formatting")

        def task_format() -> Task:
            # aggregate files to format
            py_paths, toml_paths = _split_code_paths(config.get_code_paths(root))

            actions: list[_Action] = [
                (
                    run,
                    (formatter.command(py_paths, toml_paths), set(formatter.expect_rc)),
                    {},
                )
                for formatter in formatting.formatters
            ]
            # included files may have been formatted
            actions.append((format_readme, (config, root), {}))

            return Task(
                "format",
                actions=actions,
                targets=[],
                file_dep=[],
                doc="Run formatters",
            )

        return task_format

    def create_test_task(self) -> TaskCreator:
        """
        Create `test` task which runs pytest and generates coverage reports.

        The task depends on all project files not ignored by git, so it's skipped if
        nothing changed since the last successful run. Outside of a git repository, it
        always runs.
        """
        self._require(self._config.tools.test, "tools.test")

        def task_test() -> Task:
            args = [
                "pytest",
                *(
                    f"--cov={package.name}"
                    for package in self._config.resolved_packages
                ),
                f"--cov-report=html:{_paths.COV_HTML_PATH}",
                f"--cov-report=xml:{_paths.COV_XML_PATH}",
                f"--junitxml={_paths.JUNIT_PATH}",
            ]

            return Task(
                "test",
                actions=[
                    (create_folder, [_paths.COV_PATH]),
                    (run, (args,)),
                ],
                targets=[
                    f"{_paths.COV_HTML_PATH}/index.html",
                    str(_paths.COV_XML_PATH),
                    str(_paths.JUNIT_PATH),
                ],
                file_dep=_get_project_files(self._root),
                clean=[(cleanup_dir, [_paths.TESTS_PATH])],
                doc="Run pytest and generate coverage reports",
            )

        return task_test

    def create_examples_task(self) -> TaskCreator:
        """
        Create `examples` task which runs the testcases referenced by example markers in
        `README.md` and documentation pages, and inserts their code and output.
        """
        self._require(self._config.tools.examples, "tools.examples")
        self._require(self._config.tools.test, "tools.test")
        args = (self._config, self._root, self._test_root)

        def task_examples() -> Task:
            return Task(
                "examples",
                actions=[(sync_examples, args)],
                targets=[],
                file_dep=[],
                doc="Update examples in README.md and documentation from testcases",
            )

        return task_examples

    def create_badges_task(self) -> TaskCreator:
        """
        Create `badges` task which generates a coverage badge from test results.
        """
        self._require(self._config.tools.test, "tools.test")

        def task_badges() -> Task:
            return Task(
                "badges",
                actions=[
                    (create_folder, [_paths.BADGES_PATH]),
                    (
                        _write_coverage_badge,
                        [_paths.COV_XML_PATH, _paths.COV_BADGE_PATH],
                    ),
                    (_normalize_svg, [_paths.COV_BADGE_PATH]),
                ],
                targets=[str(_paths.COV_BADGE_PATH)],
                file_dep=[str(_paths.COV_XML_PATH)],
                doc="Generate coverage badge from test results",
            )

        return task_badges

    def create_publish_task(self) -> TaskCreator:
        """
        Create `publish` task which builds and publishes the package via uv.
        """
        publish = self._require(self._config.tools.publish, "tools.publish")
        out_dir = Path(publish.out_dir or "dist")

        def _publish():
            artifacts = [str(p) for p in sorted(out_dir.iterdir())]
            assert artifacts, f"No build artifacts in {out_dir}"
            run(["uv", "publish", *artifacts])

        def task_publish() -> Task:
            return Task(
                "publish",
                actions=[
                    # clean first so stale artifacts are never published
                    (cleanup_dir, [out_dir]),
                    (run, (["uv", "build", "--out-dir", str(out_dir)],)),
                    (_publish,),
                ],
                targets=[],
                file_dep=[],
                doc="Build and publish package via uv",
            )

        return task_publish

    def create_release_task(self) -> TaskCreator:
        """
        Create `release` task which makes a release from the configured branch: runs
        `preflight --check`, bumps the version based on commits since the last release,
        commits, tags, builds and pushes it, then publishes it to PyPI.

        If the current commit is already released, finishes any remaining steps instead.
        Pass `--github` to also create a GitHub release and publish docs.
        """
        self._require(self._config.tools.release, "tools.release")

        def _run_checks() -> str | None:
            # equivalent of `preflight --check`
            task = self.create_preflight_task()(check=True, no_test=False)
            return _run_actions(
                [
                    (action.py_callable, action.args, action.kwargs)
                    for action in task.actions
                    if isinstance(action, PythonAction)
                ]
            )

        def _release(options: ReleaseOptions) -> TaskFailed | None:
            try:
                Releaser(self._config, self._root, _run_checks).release(options)
            except ReleaseError as e:
                return TaskFailed(str(e))
            return None

        @task_params(
            [
                {
                    "name": "bump",
                    "long": "bump",
                    "type": str,
                    "default": "",
                    "help": "Version part to bump: major, minor or patch (default: "
                    "based on commits)",
                },
                {
                    "name": "resume",
                    "long": "resume",
                    "type": str,
                    "default": "",
                    "help": "Finish the release with the given tag, e.g. v1.2.3",
                },
                {
                    "name": "github",
                    "long": "github",
                    "type": bool,
                    "default": False,
                    "help": "Create GitHub release and publish docs, if configured",
                },
                {
                    "name": "yes",
                    "long": "yes",
                    "type": bool,
                    "default": _in_ci(),
                    "help": "Don't ask for confirmation (default when CI is set)",
                },
                {
                    "name": "dry_run",
                    "long": "dry-run",
                    "type": bool,
                    "default": False,
                    "help": "Only show the version and notes",
                },
            ]
        )
        def task_release(
            bump: str = "",
            resume: str = "",
            github: bool = False,
            yes: bool = False,
            dry_run: bool = False,
        ) -> Task:
            options = ReleaseOptions(
                bump=bump, resume=resume, github=github, yes=yes, dry_run=dry_run
            )
            return Task(
                "release",
                actions=[(_release, (options,))],
                targets=[],
                file_dep=[],
                verbosity=2,
                doc="Bump version, tag, publish, and generate release notes",
            )

        return task_release

    def create_init_task(self) -> TaskCreator:
        """
        Create `init` task which generates `__init__.py` files using mkinit.
        """
        mkinit = self._require(self._config.tools.mkinit, "tools.mkinit")
        packages = self._config.resolved_packages

        def task_init() -> Task:
            return Task(
                "init",
                actions=[
                    (run, (["mkinit", str(package.path), *mkinit.args],))
                    for package in packages
                ],
                targets=[],
                file_dep=[],
                doc="Generate __init__.py files using mkinit",
            )

        return task_init

    def create_doc_task(self) -> TaskCreator:
        """
        Create `doc` task which builds documentation using sphinx.
        """
        sphinx = self._require(self._config.tools.sphinx, "tools.sphinx")

        def task_doc() -> Task:
            args = [
                "sphinx-build",
                "-T",  # show full traceback upon error
                "-W",  # fail build upon warning
                sphinx.source_dir,
                str(_paths.DOC_HTML_PATH),
            ]

            return Task(
                "doc",
                actions=[
                    (create_folder, [_paths.DOC_HTML_PATH]),
                    (run, (args,)),
                ],
                targets=[
                    f"{_paths.DOC_HTML_PATH}/index.html",
                ],
                file_dep=[],
                clean=[(cleanup_dir, [_paths.DOC_HTML_PATH])],
                doc="Generate documentation",
            )

        return task_doc

    def create_analysis_task(self) -> TaskCreator:
        """
        Create `analysis` task which runs static analysis tools.
        """
        analysis = self._require(self._config.tools.analysis, "tools.analysis")
        # skip directories without python files, which mypy rejects
        code_paths, _ = _split_code_paths(
            [
                path
                for path in self._config.get_code_paths(self._root)
                if not (self._root / path).is_dir()
                or _has_python_files(self._root / path)
            ]
        )

        commands: list[list[str]] = []

        if analysis.mypy:
            commands.append(
                [
                    "mypy",
                    "--html-report",
                    str(_paths.MYPY_HTML_PATH),
                    "--cobertura-xml-report",
                    str(_paths.MYPY_XML_PATH),
                    *code_paths,
                ]
            )

        if analysis.pyright:
            commands.append(["pyright", *code_paths])

        def task_analysis() -> Task:
            return Task(
                "analysis",
                actions=[(_run_all, (commands,))],
                targets=[],
                file_dep=[],
                doc="Run static analysis tools",
            )

        return task_analysis

    def create_all_tasks(self) -> dict[str, TaskCreator]:
        """
        Create all tasks enabled by the configuration, keyed by `task_<name>` suitable
        for `globals().update(...)` in `dodo.py`.
        """
        tools = self._config.tools

        creators: dict[str, TaskCreator] = {
            "task_sync": self.create_sync_task(),
        }

        if tools.formatting:
            creators["task_format"] = self.create_format_task()

        if tools.publish:
            creators["task_publish"] = self.create_publish_task()

        if tools.test:
            creators["task_test"] = self.create_test_task()
            creators["task_badges"] = self.create_badges_task()
            if tools.examples:
                creators["task_examples"] = self.create_examples_task()

        if tools.mkinit:
            creators["task_init"] = self.create_init_task()

        if tools.sphinx:
            creators["task_doc"] = self.create_doc_task()

        if tools.analysis:
            creators["task_analysis"] = self.create_analysis_task()

        if tools.release:
            creators["task_release"] = self.create_release_task()

        creators["task_preflight"] = self.create_preflight_task()

        return creators

    def create_preflight_task(self) -> TaskCreator:
        """
        Create `preflight` task which runs every enabled step: sync, init, format,
        analysis, examples, doc, test, badges, and nox.

        All steps run even if earlier ones fail; the task then fails once, listing the
        failed steps. Pass `--no-test` to skip the test steps (examples, test, badges,
        nox).

        By default, steps which edit files (sync, init, format, examples, badges) do so
        in place. Pass `--check` (the default when the `CI` environment variable is set)
        to instead run them on a temporary copy of the project and fail if any file
        would change.

        Steps which don't edit files (analysis, doc, test, nox) run in parallel, using
        up to `--jobs` jobs (default: number of CPU cores). Each one's output is shown
        once it finishes. Pass `--jobs 1` to run all steps one at a time. Unless
        `TestConfig.parallel_safe` is set, test and nox don't overlap each other.
        """
        config, tools = self._config, self._config.tools

        # in run order; actions are created lazily so each step sees the effects of
        # previous ones, e.g. files generated by init
        steps: list[_Step] = [
            _Step("sync", lambda f: _task_actions(f.create_sync_task()), edits=True),
        ]

        if tools.mkinit:
            steps.append(
                _Step("init", lambda f: _task_actions(f.create_init_task()), edits=True)
            )

        if tools.formatting:
            steps.append(
                _Step(
                    "format",
                    lambda f: _task_actions(f.create_format_task()),
                    edits=True,
                )
            )

        if tools.analysis:
            steps.append(
                _Step("analysis", lambda f: _task_actions(f.create_analysis_task()))
            )

        # before docs are built from the updated pages
        if tools.examples and tools.test:
            steps.append(
                _Step(
                    "examples",
                    lambda f: _task_actions(f.create_examples_task()),
                    edits=True,
                    test=True,
                )
            )

        if tools.sphinx:
            steps.append(_Step("doc", lambda f: _task_actions(f.create_doc_task())))

        if tools.test:
            steps.append(
                _Step("test", lambda f: _task_actions(f.create_test_task()), test=True)
            )
            steps.append(
                _Step(
                    "badges",
                    lambda f: _task_actions(f.create_badges_task()),
                    edits=True,
                    test=True,
                    inputs=(_paths.JUNIT_PATH, _paths.COV_XML_PATH),
                )
            )

            if tools.nox and config.pinned_versions is not None:
                steps.append(_Step("nox", lambda _: [(run, (["nox"],), {})], test=True))

        default_jobs = os.cpu_count() or 1

        def _preflight(check: bool, no_test: bool, jobs: int) -> TaskFailed | None:
            if jobs < 1:
                return TaskFailed(f"--jobs must be at least 1, got {jobs}")
            if check:
                with tempfile.TemporaryDirectory() as tmp:
                    return self._run_preflight(steps, no_test, jobs, Path(tmp))
            return self._run_preflight(steps, no_test, jobs, None)

        @task_params(
            [
                {
                    "name": "check",
                    "long": "check",
                    "type": bool,
                    "default": _in_ci(),
                    "help": "Fail if any file would be edited, instead of editing it "
                    "(default when CI is set)",
                },
                {
                    "name": "no_test",
                    "long": "no-test",
                    "type": bool,
                    "default": False,
                    "help": "Skip test steps (examples, test, badges, nox)",
                },
                {
                    "name": "jobs",
                    "long": "jobs",
                    "type": int,
                    "default": default_jobs,
                    "help": "Number of steps to run in parallel, where possible "
                    "(default: number of CPU cores)",
                },
            ]
        )
        def task_preflight(
            check: bool = False, no_test: bool = False, jobs: int = default_jobs
        ) -> Task:
            return Task(
                "preflight",
                actions=[(_preflight, (check, no_test, jobs))],
                targets=[],
                file_dep=[],
                verbosity=2,
                doc="Run all development workflow steps, reporting failures at the end",
            )

        return task_preflight

    @property
    def _parallel_safe(self) -> bool:
        test = self._config.tools.test
        return test is not None and test.parallel_safe

    def _run_preflight(
        self, steps: list[_Step], no_test: bool, jobs: int, sandbox: Path | None
    ) -> TaskFailed | None:
        """
        Run preflight steps, editing files in the given sandbox (check mode) if any.
        """
        # error of each step which ran, if any
        errors: dict[str, str | None] = {}

        def record(name: str, error: str | None):
            errors[name] = error
            if error is not None:
                print(f"##### Failed: {name}: {error}", flush=True)

        # in check mode, edits are made in the sandbox and compared once all steps have
        # run, as a later step may undo an earlier one's changes (e.g. format reformats
        # files generated by init)
        sandbox_factory: TaskFactory | None = None
        original: dict[str, bytes] = {}
        if sandbox is not None:
            _populate_sandbox(self._config, self._root, sandbox)
            sandbox_factory = TaskFactory(config=self._config, root=sandbox)
            # tests may use files which aren't in the sandbox
            sandbox_factory._test_root = self._root
            original = _snapshot(sandbox)

        def run_serial(step: _Step):
            with _log_section(f"Step: {step.name}"):
                if sandbox_factory is not None and step.edits:
                    assert sandbox is not None
                    for path in step.inputs:
                        if (self._root / path).is_file():
                            (sandbox / path).parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(self._root / path, sandbox / path)
                    with contextlib.chdir(sandbox):
                        error = _run_actions(step.get_actions(sandbox_factory))
                else:
                    error = _run_actions(step.get_actions(self))

            record(step.name, error)

        if jobs > 1 and not no_test and self._parallel_safe:
            steps = self._split_nox_step(steps)

        enabled: list[_Step] = []
        for step in steps:
            if no_test and step.test:
                print(f"##### Skipping: {step.name}", flush=True)
            else:
                enabled.append(step)

        if jobs > 1:
            # steps which edit files can't overlap with others: they change files which
            # others read, and the working directory of the whole process in check mode
            for step in enabled:
                if step.edits and not step.inputs:
                    run_serial(step)
            self._run_parallel([s for s in enabled if not s.edits], jobs, record)
            for step in enabled:
                if step.edits and step.inputs:
                    run_serial(step)
        else:
            for step in enabled:
                run_serial(step)

        names = [step.name for step in steps]
        if sandbox is not None:
            with _log_section("Check: comparing edits"):
                changed = _compare(original, _snapshot(sandbox))
            record("check", f"would change {', '.join(changed)}" if changed else None)
            names.append("check")

        # report in step order, regardless of the order in which they finished
        results: dict[str, str] = {}
        failures: list[str] = []
        for name in names:
            if name not in errors:
                results[name] = "skipped"
            elif (error := errors[name]) is None:
                results[name] = "✅ passed"
            else:
                results[name] = "❌ failed"
                failures.append(f"{name}: {error}")

        _write_job_summary(results, failures)

        print()
        if failures:
            return TaskFailed("Failed steps:\n" + "\n".join(f"- {f}" for f in failures))

        print("##### All steps passed")
        return None

    def _run_parallel(
        self,
        steps: list[_Step],
        jobs: int,
        record: Callable[[str, str | None], None],
    ):
        """
        Run steps which don't edit files in parallel, printing the output of each and
        recording its result once it finishes.

        Test steps only overlap each other if configured as safe to do so.
        """
        if not steps:
            return

        test_lock = threading.Lock()

        def run_step(step: _Step) -> tuple[str | None, str]:
            exclusive = step.test and not self._parallel_safe
            guard = test_lock if exclusive else contextlib.nullcontext()
            with guard, capture_output() as f:
                error = _run_actions(step.get_actions(self))
                f.seek(0)
                return error, f.read().decode(errors="replace")

        names = ", ".join(step.name for step in steps)
        print(f"##### Running up to {jobs} at a time: {names}", flush=True)

        with ThreadPoolExecutor(max_workers=jobs) as executor:
            futures = {executor.submit(run_step, step): step for step in steps}
            try:
                for future in as_completed(futures):
                    step = futures[future]
                    error, output = future.result()
                    with _log_section(f"Step: {step.name}"):
                        _print_output(output)
                    record(step.name, error)
            except BaseException:
                # don't start remaining steps, e.g. upon keyboard interrupt
                executor.shutdown(wait=False, cancel_futures=True)
                raise

    def _split_nox_step(self, steps: list[_Step]) -> list[_Step]:
        """
        Replace the nox step, if any, with one for each Python version so they can run
        in parallel.

        It's kept as is if nox would run any session besides those created by
        `NoxFactory`, as sessions may depend on each other.
        """
        versions = self._config.pinned_versions
        if versions is None or not any(step.name == "nox" for step in steps):
            return steps

        known = {f"test-{versions.patch(v)}" for v in versions.versions}
        sessions = _list_nox_sessions(self._root)
        if len(sessions) < 2 or not known.issuperset(sessions):
            return steps

        def create_step(session: str) -> _Step:
            return _Step(
                f"nox ({session})",
                lambda _: [(run, (["nox", "--session", session],), {})],
                test=True,
            )

        result: list[_Step] = []
        for step in steps:
            if step.name == "nox":
                result += [create_step(session) for session in sessions]
            else:
                result.append(step)
        return result

    def _require[T](self, value: T | None, name: str) -> T:
        if value is None:
            raise ConfigError(f"Configuration does not set `{name}`")
        return value


@dataclass(frozen=True)
class _Step:
    """
    Step of the `preflight` task.
    """

    name: str

    get_actions: Callable[[TaskFactory], list[_Action]]
    """
    Get the step's actions from a factory, which is rooted at the sandbox for steps
    which edit files in check mode.
    """

    edits: bool = False
    """
    Whether the step edits files.
    """

    test: bool = False
    """
    Whether the step is skipped with `--no-test`.
    """

    inputs: tuple[Path, ...] = ()
    """
    Files the step reads which earlier steps write to the project, copied into the
    sandbox in check mode.
    """
