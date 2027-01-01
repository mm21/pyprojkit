import io
import json
import re
import subprocess
import sys
from dataclasses import replace
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError

import pytest
from doit.action import PythonAction
from doit.exceptions import TaskFailed
from doit.loader import load_tasks

from pyprojkit import (
    ConfigError,
    DocsWorkflowConfig,
    GitHubConfig,
    ProjectConfig,
    ReleaseConfig,
    SphinxConfig,
    TaskFactory,
    ToolsConfig,
    _release,
    sync,
)
from pyprojkit._release import ReleaseError, ReleaseOptions, Releaser


class Repo:
    """
    Fixture project in a git repository with a local remote, with commands having
    external effects recorded instead of run.
    """

    def __init__(
        self, root: Path, remote: Path, config: ProjectConfig, mp: pytest.MonkeyPatch
    ):
        self.root = root
        self.remote = remote
        self.config = config
        self.cmds: list[list[str]] = []
        self.fail: set[str] = set()
        self.published: set[str] = set()
        self.has_github_release = False
        self.checks_error: str | None = None
        self.checks_run = 0
        self.built_version = ""
        self.github_prs: dict[str, int] = {}
        """
        Pull request numbers by commit subject.
        """
        self.github_users: dict[str, str] = {}
        """
        GitHub usernames by email.
        """
        self.github_missing: set[str] = set()
        """
        Subjects of commits which GitHub doesn't have.
        """
        self.github_batches: list[int] = []

        capture = _release._capture

        def fake_capture(
            cmd: list[str], cwd: Path, env: dict[str, str] | None = None
        ) -> str:
            if cmd[0] == "gh":
                if cmd[1:3] == ["release", "view"] and not self.has_github_release:
                    raise ReleaseError("release not found")
                if cmd[1:3] == ["api", "graphql"]:
                    return self._query_authors(cmd)
                return "token"
            if "--github-repo" in cmd:
                # don't access network
                index = cmd.index("--github-repo")
                cmd = [*cmd[:index], *cmd[index + 2 :], "--offline"]
                return self._add_github(capture(cmd, cwd, env))
            return capture(cmd, cwd, env)

        mp.setattr(_release, "_capture", fake_capture)
        mp.setattr(_release, "run", self._run)
        mp.setattr(_release, "_get_published", lambda *_: self.published)
        mp.delenv("UV_PUBLISH_URL", raising=False)

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.root, check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, message: str, push: bool = True):
        self.git("commit", "--allow-empty", "-m", message)
        if push:
            self.git("push", "origin", "main")

    def release(self, **kwargs: object):
        options = ReleaseOptions(**{"yes": True, **kwargs})  # type: ignore[arg-type]
        Releaser(self.config, self.root, self._run_checks).release(options)

    def remote_tags(self) -> list[str]:
        refs = self.git("ls-remote", "--tags", "--refs", "origin").splitlines()
        return [ref.split("refs/tags/")[1] for ref in refs]

    def names(self) -> list[str]:
        """
        Get recorded commands as their first two or three words.
        """
        return [" ".join(cmd[: 3 if cmd[0] == "gh" else 2]) for cmd in self.cmds]

    def notes(self, version: str) -> str:
        return (self.root / f"__out__/release/v{version}.md").read_text()

    def enable_github(self):
        self.config = replace(self.config, github=GitHubConfig(repo="me/pkg"))

    def _add_github(self, output: str) -> str:
        """
        Add what git-cliff gets from GitHub to its context.
        """
        context = json.loads(output)
        for release in context:
            for commit in release["commits"]:
                subject = commit["raw_message"].split("\n")[0]
                commit["remote"] = commit["github"] = {
                    **commit["github"],
                    "username": self.github_users.get(commit["author"]["email"]),
                    "pr_number": self.github_prs.get(subject),
                }
            release["github"]["contributors"] = [
                {**commit["remote"], "is_first_time": True}
                for commit in release["commits"]
            ]
        return json.dumps(context)

    def _query_authors(self, cmd: list[str]) -> str:
        """
        Respond to a query for authors as GitHub does.
        """
        assert "owner=me" in cmd and "name=pkg" in cmd
        query = next(arg for arg in cmd if arg.startswith("query="))
        objects = re.findall(r'(\w+): object\(oid: "(\w+)"\)', query)
        self.github_batches.append(len(objects))
        result: dict[str, object] = {}
        for alias, sha in objects:
            message = self.git("log", "-1", "--format=%an <%ae>%n%B", sha)
            if message.split("\n")[1] in self.github_missing:
                result[alias] = None
                continue
            people = [message.split("\n")[0]]
            people += re.findall(r"(?im)^co-authored-by: (.*)$", message)
            nodes: list[dict[str, object]] = []
            for person in people:
                name, email = person.rstrip(">").split(" <")
                login = self.github_users.get(email)
                user = {"login": login} if login else None
                nodes.append({"name": name, "email": email, "user": user})
            result[alias] = {"authors": {"nodes": nodes}}
        return json.dumps({"data": {"repository": result}})

    def _run_checks(self) -> str | None:
        self.checks_run += 1
        return self.checks_error

    def _run(self, cmd: list[str], expect_rc: int = 0):
        self.cmds.append(cmd)
        if (name := " ".join(cmd[:2])) in self.fail:
            sys.exit(f"{name} failed")
        if cmd[:2] == ["uv", "build"]:
            self.built_version = _get_version(Path(cmd[2]))
            out_dir = Path(cmd[4])
            out_dir.mkdir(parents=True)
            (out_dir / "pkg.whl").touch()
            (out_dir / "pkg.tar.gz").touch()
            (out_dir / ".gitignore").touch()


@pytest.fixture
def repo(
    project: Path,
    config: ProjectConfig,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> Repo:
    # isolate from the user's git configuration
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Some Dev")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "dev@example.com")

    remote = tmp_path_factory.mktemp("remote")
    result = Repo(project, remote, config, monkeypatch)
    (project / ".gitignore").write_text("__cache__\n__out__\n")
    (project / "uv.lock").write_text("")
    result.git("init", "--initial-branch=main")
    result.git("init", "--bare", "--initial-branch=main", str(remote))
    result.git("remote", "add", "origin", str(remote))
    result.git("add", ".")
    result.commit("feat: initial")
    result.git("tag", "v0.1.0")
    result.git("push", "origin", "v0.1.0")
    return result


def test_release(repo: Repo):
    # ignored: not a release tag, and not in the branch's history
    repo.git("tag", "vnext")
    repo.git("switch", "--create", "other")
    repo.git("commit", "--allow-empty", "-m", "feat: other")
    repo.git("tag", "v5.0.0")
    repo.git("switch", "main")

    repo.commit("feat(cli): add thing")
    repo.commit("Unconventional change")
    repo.commit("chore: tidy")
    repo.release()

    assert repo.checks_run == 1
    assert _get_version(repo.root) == repo.built_version == "0.1.1"
    assert repo.git("log", "-1", "--format=%s") == "chore: release 0.1.1"
    assert repo.git("status", "--porcelain") == ""
    assert "v0.1.1" in repo.remote_tags()
    assert repo.git("rev-parse", "origin/main") == repo.git("rev-parse", "v0.1.1^{}")
    assert repo.git("worktree", "list").count("\n") == 0

    # nothing github-specific, and only distributions uploaded
    assert repo.names() == ["uv build", "uv publish"]
    assert [Path(p).name for p in repo.cmds[1][2:]] == ["pkg.tar.gz", "pkg.whl"]
    assert (repo.root / "__out__/release/v0.1.1.md").read_text() == (
        "## Features\n\n"
        "- **cli:** Add thing (Some Dev)\n\n"
        "## Maintenance\n\n"
        "- Tidy (Some Dev)\n\n"
        "## Other\n\n"
        "- Unconventional change (Some Dev)\n"
    )

    # version is bumped relative to the new release, whose commit isn't in the notes
    repo.commit("fix!: break thing")
    repo.release()
    assert _get_version(repo.root) == "0.2.0"
    assert (repo.root / "__out__/release/v0.2.0.md").read_text() == (
        "## Fixes\n\n- **Breaking:** Break thing (Some Dev)\n"
    )


@pytest.mark.parametrize(
    ("version", "messages", "expected"),
    [
        ("0.9.1", ["fix: a"], "0.9.2"),
        ("0.9.1", ["feat: a", "fix: b"], "0.9.2"),
        ("0.9.1", ["feat!: a", "feat: b"], "0.10.0"),
        ("0.9.1", ["fix: a\n\nBREAKING CHANGE: b"], "0.10.0"),
        ("0.9.1", ["whatever"], "0.9.2"),
        ("1.2.3", ["refactor: a"], "1.2.4"),
        ("1.2.3", ["feat(x): a", "fix: b"], "1.3.0"),
        ("1.2.3", ["chore!: a", "feat: b"], "2.0.0"),
        ("1.2.3", ["chore: a", "docs: b", "ci: c", "style: d", "test: e"], None),
        ("1.2.3", ["Merge pull request #1 from a/b"], None),
    ],
)
def test_version_bump(
    repo: Repo, version: str, messages: list[str], expected: str | None
):
    _set_version(repo, version)
    for message in messages:
        repo.commit(message, push=False)
    repo.git("push", "origin", "main")

    if expected is None:
        with pytest.raises(ReleaseError, match="No releasable changes"):
            repo.release()
        assert repo.checks_run == 0
        repo.release(bump="patch")
        expected = "1.2.4"
    else:
        repo.release()
    assert _get_version(repo.root) == expected


def test_first_release(repo: Repo):
    repo.git("tag", "--delete", "v0.1.0")
    repo.git("push", "origin", ":refs/tags/v0.1.0")
    head = repo.git("rev-parse", "HEAD")
    repo.release()

    # released as is, so there's nothing to commit
    assert repo.remote_tags() == ["v0.1.0"]
    assert repo.git("rev-parse", "HEAD") == head
    notes = (repo.root / "__out__/release/v0.1.0.md").read_text()
    assert notes == "## Features\n\n- Initial (Some Dev)\n"


def test_skip_notes(repo: Repo, capsys: pytest.CaptureFixture[str]):
    trailer = "\n\nRelease-Notes: skip\nCo-Authored-By: Other <other@example.com>"
    repo.commit(f"fix: hidden{trailer}")
    repo.commit(f"Hidden unconventional{trailer}")
    repo.release()

    # version is still bumped
    path = repo.root / "__out__/release"
    assert _get_version(repo.root) == "0.1.1"
    assert (path / "v0.1.1.md").read_text() == "No notable changes\n"
    out = capsys.readouterr().out
    sha = repo.git("rev-parse", "--short=7", "HEAD~1")
    assert f"Left out of release notes:\n- {sha} Hidden unconventional\n- " in out

    # breaking changes are listed regardless, and only trailers are considered
    repo.commit(f"fix!: break{trailer}")
    repo.commit("fix: mention\n\nRelease-Notes: skip\n\nMore text.")
    repo.commit(f"docs: hidden{trailer}")
    repo.release()
    assert _get_version(repo.root) == "0.2.0"
    assert (path / "v0.2.0.md").read_text() == (
        "## Fixes\n\n- **Breaking:** Break (Some Dev, Other)\n- Mention (Some Dev)\n"
    )

    # also applies when resuming
    repo.release(resume="v0.1.1")
    assert (path / "v0.1.1.md").read_text() == "No notable changes\n"


def test_skip_notes_first_release(repo: Repo):
    repo.git("tag", "--delete", "v0.1.0")
    repo.git("push", "origin", ":refs/tags/v0.1.0")
    repo.commit("fix: hidden\n\nRelease-Notes: skip")
    repo.release()
    notes = (repo.root / "__out__/release/v0.1.0.md").read_text()
    assert notes == "## Features\n\n- Initial (Some Dev)\n"


def test_dry_run(repo: Repo, capsys: pytest.CaptureFixture[str]):
    repo.commit("feat: thing")
    head = repo.git("rev-parse", "HEAD")
    repo.release(dry_run=True, bump="major")
    out = capsys.readouterr().out
    assert "v0.1.0 -> v1.0.0" in out and "- Thing (Some Dev)" in out
    assert repo.git("rev-parse", "HEAD") == head
    assert not repo.cmds and not repo.checks_run
    assert repo.remote_tags() == ["v0.1.0"]


def test_preconditions(repo: Repo):
    repo.commit("feat: thing", push=False)
    with pytest.raises(ReleaseError, match="pull or push first"):
        repo.release()
    repo.git("push", "origin", "main")

    (repo.root / "untracked").touch()
    with pytest.raises(ReleaseError, match="uncommitted changes"):
        repo.release()
    (repo.root / "untracked").unlink()

    with pytest.raises(ReleaseError, match="Invalid bump"):
        repo.release(bump="huge")
    with pytest.raises(ReleaseError, match="when resuming"):
        repo.release(bump="patch", resume="v0.1.0")
    with pytest.raises(ReleaseError, match="requires ProjectConfig.github"):
        repo.release(github=True)

    repo.git("tag", "v0.1.1")
    with pytest.raises(ReleaseError, match="version in pyproject.toml is 0.1.0"):
        repo.release()
    repo.git("tag", "--delete", "v0.1.1")

    repo.checks_error = "- test: failed"
    with pytest.raises(ReleaseError, match="- test: failed"):
        repo.release()

    repo.git("switch", "--create", "other")
    with pytest.raises(ReleaseError, match="from 'main'"):
        repo.release()
    assert not repo.cmds and repo.remote_tags() == ["v0.1.0"]


def test_existing_tag(repo: Repo):
    """
    Nothing is released if the tag exists outside of the branch's history.
    """
    repo.git("switch", "--create", "other")
    repo.commit("feat: other", push=False)
    repo.git("tag", "v0.1.1")
    repo.git("switch", "main")
    repo.commit("feat: thing")
    with pytest.raises(ReleaseError, match="Tag v0.1.1 already exists"):
        repo.release()
    assert not repo.checks_run and not repo.cmds


def test_changed_during_checks(repo: Repo, monkeypatch: pytest.MonkeyPatch):
    repo.commit("feat: thing")
    monkeypatch.setattr(repo, "_run_checks", (repo.root / "new").touch)
    with pytest.raises(ReleaseError, match="changed while running checks"):
        repo.release()
    assert not repo.cmds and repo.remote_tags() == ["v0.1.0"]


@pytest.mark.parametrize("version", [None, "1.0", "1.0.0rc1"])
def test_invalid_version(version: str | None):
    line = f'version = "{version}"\n' if version else ""
    with pytest.raises(ReleaseError, match=f"<patch>, got: {version!r}"):
        _release._get_version(f'[project]\nname = "pkg"\n{line}')


def test_confirm(repo: Repo, monkeypatch: pytest.MonkeyPatch):
    repo.commit("feat: thing")
    for answer in ("n\n", "\n", ""):
        monkeypatch.setattr(sys, "stdin", io.StringIO(answer))
        with pytest.raises(ReleaseError, match="Not confirmed"):
            repo.release(yes=False)
    assert repo.remote_tags() == ["v0.1.0"]

    monkeypatch.setattr(sys, "stdin", io.StringIO("y\n"))
    repo.release(yes=False)
    assert repo.remote_tags() == ["v0.1.0", "v0.1.1"]


@pytest.mark.parametrize("reason", ["build", "push"])
def test_undo(repo: Repo, reason: str):
    repo.commit("feat: thing")
    head = repo.git("rev-parse", "HEAD")

    if reason == "build":
        repo.fail = {"uv build"}
    else:
        hook = repo.remote / "hooks" / "pre-receive"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)

    with pytest.raises((ReleaseError, SystemExit)):
        repo.release()
    assert repo.git("rev-parse", "HEAD") == head
    assert repo.git("status", "--porcelain") == ""
    assert _get_version(repo.root) == "0.1.0"
    assert repo.git("tag") == "v0.1.0"
    assert repo.remote_tags() == ["v0.1.0"]
    assert "uv publish" not in repo.names()


@pytest.mark.parametrize("reachable", [True, False])
def test_push_interrupted(repo: Repo, monkeypatch: pytest.MonkeyPatch, reachable: bool):
    """
    If pushing fails after the remote was updated, the release is finished, or kept
    locally if the remote can't be checked.
    """
    repo.commit("feat: thing")
    capture = _release._capture
    pushed = False

    def fake_capture(
        cmd: list[str], cwd: Path, env: dict[str, str] | None = None
    ) -> str:
        nonlocal pushed
        if pushed and not reachable and "ls-remote" in cmd:
            raise ReleaseError("unreachable")
        result = capture(cmd, cwd, env)
        if "push" in cmd:
            pushed = True
            raise ReleaseError("connection lost")
        return result

    monkeypatch.setattr(_release, "_capture", fake_capture)
    if reachable:
        repo.release()
        assert repo.names() == ["uv build", "uv publish"]
    else:
        with pytest.raises(ReleaseError, match="check whether v0.1.1 was pushed") as e:
            repo.release()
        assert "connection lost" in str(e.value)
        assert repo.names() == ["uv build"]

    # not undone
    assert "v0.1.1" in repo.remote_tags()
    assert repo.git("rev-parse", "HEAD") == repo.git("rev-parse", "v0.1.1^{}")
    assert _get_version(repo.root) == "0.1.1"


def test_no_artifacts(repo: Repo, monkeypatch: pytest.MonkeyPatch):
    repo.commit("feat: thing")
    monkeypatch.setattr(_release, "run", lambda cmd: Path(cmd[4]).mkdir(parents=True))
    with pytest.raises(ReleaseError, match="No build artifacts in"):
        repo.release()


def test_undo_lock_failure(repo: Repo, monkeypatch: pytest.MonkeyPatch):
    """
    Edits are undone if the release fails before they're committed.
    """

    def fail(*_: object):
        sys.exit("lock failed")

    monkeypatch.setattr(_release, "refresh_lock", fail)
    repo.commit("feat: thing")
    with pytest.raises(SystemExit):
        repo.release()
    assert repo.git("status", "--porcelain") == ""


def test_resume(repo: Repo):
    repo.commit("feat: thing")
    repo.fail = {"uv publish"}
    with pytest.raises(ReleaseError, match="--resume v0.1.1"):
        repo.release()
    assert "v0.1.1" in repo.remote_tags()

    with pytest.raises(ReleaseError, match="nothing to bump"):
        repo.release(bump="patch")

    # rerunning resumes, uploading only missing files, without running checks again
    repo.fail.clear()
    repo.cmds.clear()
    repo.published = {"pkg.whl"}
    repo.release()
    assert repo.names() == ["uv build", "uv publish"]
    assert [Path(p).name for p in repo.cmds[1][2:]] == ["pkg.tar.gz"]
    assert repo.checks_run == 1

    # resume by tag once there are other commits, building the tagged version
    repo.commit("feat: other")
    repo.release()
    assert _get_version(repo.root) == "0.1.2"
    repo.cmds.clear()
    repo.published = {"pkg.whl", "pkg.tar.gz"}
    repo.release(resume="v0.1.1")
    assert repo.built_version == "0.1.1"
    assert repo.names() == ["uv build"]
    notes = (repo.root / "__out__/release/v0.1.1.md").read_text()
    assert notes == "## Features\n\n- Thing (Some Dev)\n"

    # first release has no parent commit
    repo.release(resume="v0.1.0")

    with pytest.raises(ReleaseError, match="Not a release tag"):
        repo.release(resume="main")
    with pytest.raises(ReleaseError, match="doesn't exist"):
        repo.release(resume="v9.9.9")


def test_resume_dry_run(repo: Repo, capsys: pytest.CaptureFixture[str]):
    repo.release(resume="v0.1.0", dry_run=True)
    assert capsys.readouterr().out == (
        "\nResuming release: v0.1.0\nDry run: nothing released\n"
    )
    assert not repo.cmds and not (repo.root / "__out__").exists()


def test_get_published(monkeypatch: pytest.MonkeyPatch):
    urls: list[str] = []
    response: bytes | int = b""

    def urlopen(url: str, timeout: float) -> io.BytesIO:
        urls.append(url)
        if isinstance(response, int):
            raise HTTPError(url, response, "error", Message(), None)
        return io.BytesIO(response)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)

    response = b'{"urls": [{"filename": "pkg.whl"}, {"filename": "pkg.tar.gz"}]}'
    assert _release._get_published("pkg", "0.1.0") == {"pkg.whl", "pkg.tar.gz"}
    assert urls == ["https://pypi.org/pypi/pkg/0.1.0/json"]

    # version doesn't exist yet
    response = 404
    assert _release._get_published("pkg", "0.1.0") == set()

    # unknown whether it's published
    response = 503
    with pytest.raises(HTTPError):
        _release._get_published("pkg", "0.1.0")


@pytest.mark.parametrize(
    ("cmd", "message"),
    [
        ("git-cliff", r"^git-cliff not found; install pyprojkit\[release\]$"),
        ("gh", "^gh not found$"),
    ],
)
def test_missing_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cmd: str, message: str
):
    monkeypatch.setattr(_release, "get_env", lambda: {"PATH": str(tmp_path)})
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(ReleaseError, match=message):
        _release._capture([cmd], tmp_path)


def test_github(repo: Repo):
    repo.config = replace(
        repo.config,
        tools=replace(repo.config.tools, sphinx=SphinxConfig()),
        github=GitHubConfig(repo="me/pkg", docs_workflow=DocsWorkflowConfig()),
    )
    repo.commit("feat: thing")
    repo.release(github=True)
    assert repo.names() == [
        "uv build",
        "uv publish",
        "gh release create",
        "gh workflow run",
    ]
    assert "--latest=true" in repo.cmds[2]
    assert "ref=v0.1.1" in repo.cmds[3]
    notes = (repo.root / "__out__/release/v0.1.1.md").read_text()
    assert "https://github.com/me/pkg/compare/v0.1.0...v0.1.1" in notes

    # resuming an old release doesn't replace the latest one or its docs
    repo.commit("feat: other")
    repo.release(github=True)
    repo.cmds.clear()
    repo.release(github=True, resume="v0.1.1")
    assert repo.names() == ["uv build", "uv publish", "gh release create"]
    assert "--latest=false" in repo.cmds[2]

    # existing release isn't created again
    repo.cmds.clear()
    repo.has_github_release = True
    repo.release(github=True)
    assert repo.names() == ["uv build", "uv publish", "gh workflow run"]


def test_coauthors(repo: Repo):
    repo.commit(
        "feat: many\n\nCo-authored-by: Alice <alice@example.com>\n"
        "CO-AUTHORED-BY: Bob <bob@example.com>\n"
        "co-authored-by: ALICE <alice@other.com>\n"
        "Co-authored-by: Robert <BOB@example.com>\n"
        "Co-authored-by: No Email"
    )
    repo.commit(
        "feat: main only\n\nCo-authored-by: Some Dev <other@example.com>\n"
        "Co-authored-by: Dev <dev@example.com>"
    )
    repo.commit(
        "feat: ignored\n\nCo-authored-by: Claude Opus 5.6 <noreply@anthropic.com>\n"
        "Co-authored-by: dependabot[bot] <1+dependabot[bot]@users.noreply.github.com>\n"
        "Co-authored-by: Copilot <1+Copilot@users.noreply.github.com>\n"
        "Co-authored-by: Carol <carol@example.com>"
    )
    repo.commit("feat: not a trailer\n\nCo-authored-by: A <a@b.c>\n\nMore text.")
    repo.commit(
        "feat: hidden\n\nRelease-Notes: skip\nCo-authored-by: Bob <bob@example.com>"
    )
    repo.release()
    assert repo.notes("0.1.1") == (
        "## Features\n\n"
        "- Many (Some Dev, Alice, Bob, No Email)\n"
        "- Main only (Some Dev)\n"
        "- Ignored (Some Dev, Carol)\n"
        "- Not a trailer (Some Dev)\n"
    )
    assert not repo.github_batches


def test_coauthors_first_release(repo: Repo):
    repo.git("tag", "--delete", "v0.1.0")
    repo.git("push", "origin", ":refs/tags/v0.1.0")
    repo.commit("fix: thing\n\nCo-authored-by: Alice <alice@example.com>")
    repo.release()
    assert "- Thing (Some Dev, Alice)\n" in repo.notes("0.1.0")


def test_ignored_coauthors(repo: Repo):
    ignored = ("CAROL@", "some dev")
    release = ReleaseConfig(ignored_coauthors=ignored)
    repo.config = replace(
        repo.config, tools=replace(repo.config.tools, release=release)
    )
    # main author is listed even if ignored
    repo.commit(
        "feat: thing\n\nCo-authored-by: Claude <noreply@anthropic.com>\n"
        "Co-authored-by: Carol <carol@example.com>"
    )
    repo.release()
    assert repo.notes("0.1.1") == "## Features\n\n- Thing (Some Dev, Claude)\n"


def test_coauthors_github(repo: Repo, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(_release, "_GITHUB_BATCH_SIZE", 2)
    repo.enable_github()
    repo.github_users = {
        "dev@example.com": "alice",
        "alice@other.com": "alice",
        "bob@example.com": "bob",
        "noreply@anthropic.com": "claude",
    }
    bob = "Co-authored-by: Bob <bob@example.com>"
    repo.github_prs = {"feat: both (#12)": 12, "feat: single": 13}
    repo.github_missing = {"feat: missing"}
    repo.commit(f"feat: both (#12)\n\n{bob}")
    repo.commit(f"feat: no pr\n\n{bob}")
    repo.commit(
        "feat: single\n\nCo-authored-by: Other Name <alice@other.com>\n"
        "Co-authored-by: Claude Opus 5.6 <noreply@anthropic.com>"
    )
    # linked account is preferred for the same person
    repo.commit(
        f"feat: emails\n\nCo-authored-by: Bob <bob@old.com>\n{bob}\n"
        "Co-authored-by: Carol <carol@example.com>"
    )
    repo.commit(f"feat: missing\n\n{bob}")
    repo.commit(f"feat: hidden\n\nRelease-Notes: skip\n{bob}")
    repo.release(github=True)
    assert repo.notes("0.1.1") == (
        "## Features\n\n"
        "- Both (#12; @alice, @bob)\n"
        "- No pr (@alice, @bob)\n"
        "- Single (#13; @alice)\n"
        "- Emails (@alice, @bob, Carol)\n"
        "- Missing (@alice, Bob)\n\n"
        "**Full changelog**: https://github.com/me/pkg/compare/v0.1.0...v0.1.1\n"
    )
    assert repo.github_batches == [2, 2, 1]


def test_release_task(repo: Repo, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("CI", raising=False)
    args = ["release", "--bump", "minor", "--github", "--dry-run", "--yes"]
    namespace = {"task_release": TaskFactory(config=repo.config).create_release_task()}
    task = {t.name: t for t in load_tasks(namespace, args=args)}["release"]
    action = task.actions[0]
    assert isinstance(action, PythonAction)
    assert action.args == (
        ReleaseOptions(bump="minor", github=True, dry_run=True, yes=True),
    )

    # errors are reported as task failures
    result = action.py_callable(*action.args)
    assert isinstance(result, TaskFailed)
    assert "requires ProjectConfig.github" in str(result.message)

    minimal = replace(repo.config, tools=replace(repo.config.tools, release=None))
    with pytest.raises(ConfigError, match="tools.release"):
        TaskFactory(config=minimal).create_release_task()


def test_release_task_checks(repo: Repo):
    """
    The task runs `preflight --check` before releasing, also without publishing.
    """
    config = replace(repo.config, tools=ToolsConfig(release=ReleaseConfig()))
    repo.commit("feat: thing")

    def release() -> object:
        task = TaskFactory(config=config).create_release_task()(yes=True)
        action = task.actions[0]
        assert isinstance(action, PythonAction)
        return action.py_callable(*action.args)

    result = release()
    assert isinstance(result, TaskFailed)
    assert "check: would change pyproject.toml" in str(result.message)
    assert repo.remote_tags() == ["v0.1.0"]

    sync(config, repo.root)
    repo.git("add", ".")
    repo.commit("chore: sync")
    assert release() is None
    assert repo.remote_tags() == ["v0.1.0", "v0.1.1"]

    # nothing is built, including when resuming
    assert release() is None
    assert not repo.cmds


def _get_version(root: Path) -> str:
    return _release._get_version((root / "pyproject.toml").read_text())


def _set_version(repo: Repo, version: str):
    path = repo.root / "pyproject.toml"
    path.write_text(_release._set_version(path.read_text(), version))
    repo.git("add", ".")
    repo.commit(f"chore: release {version}")
    repo.git("tag", f"v{version}")
