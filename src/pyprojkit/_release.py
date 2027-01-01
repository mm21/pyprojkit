"""
Release logic for the `release` task.

Everything up to pushing the release commit and tag is undone upon failure. Subsequent
steps can't be undone, so each of them is skipped if already done, allowing an
unfinished release to be resumed.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast, get_args

import tomlkit

from . import _paths
from ._run import cleanup_dir, get_env, run
from ._workflows import DOCS_WORKFLOW
from .config.project import ProjectConfig, ReleaseConfig
from .sync import refresh_lock

type Bump = Literal["major", "minor", "patch"]

LOCK_FILES = ("uv.lock", "poetry.lock")

_TAG_RE = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
_COMMIT_TYPE_RE = re.compile(r"(\w+)")
_COAUTHOR_RE = re.compile(r"([^<]*)(?:<([^>]*)>)?.*")

_GITHUB_BATCH_SIZE = 100
"""
Number of commits for which to get authors in each request to GitHub.
"""

_UNRELEASED_TYPES = {"chore", "ci", "docs", "style", "test"}
"""
Types of commits which don't warrant a release by themselves.
"""

_CLIFF_CONFIG = Path(__file__).parent / "_cliff.toml"


class ReleaseError(Exception):
    """
    Raised if a release can't be made or finished.
    """


@dataclass(frozen=True, kw_only=True)
class ReleaseOptions:
    """
    Options passed to the `release` task.
    """

    bump: str = ""
    """
    Version part to bump, or empty to determine it from commits.
    """

    resume: str = ""
    """
    Tag of the unfinished release to finish, if any.
    """

    github: bool = False
    yes: bool = False
    dry_run: bool = False


class Releaser:
    """
    Makes and resumes releases of the project at the given root.
    """

    _config: ProjectConfig
    _release: ReleaseConfig
    _root: Path
    _run_checks: Callable[[], str | None]

    def __init__(
        self,
        config: ProjectConfig,
        root: Path,
        run_checks: Callable[[], str | None],
    ):
        """
        :param run_checks: Runs all checks gating the release, returning an error \
        message upon failure
        """
        assert config.tools.release
        self._config = config
        self._release = config.tools.release
        self._root = root
        self._run_checks = run_checks

    def release(self, options: ReleaseOptions):
        """
        Make a new release, or finish an existing one if the current commit is already
        released.
        """
        if options.bump and options.bump not in get_args(Bump.__value__):
            raise ReleaseError(f"Invalid bump: {options.bump!r}")
        if options.bump and options.resume:
            raise ReleaseError("bump can't be passed when resuming a release")

        if options.github:
            self._check_github()

        if options.resume:
            self._git("fetch", "--tags", "origin")
            self._resume(options.resume, options)
            return

        self._check_repo()
        head = self._git("rev-parse", "HEAD")
        version = _get_version((self._root / "pyproject.toml").read_text())
        previous = self._find_release("HEAD")

        if previous and self._git("rev-parse", f"{previous}^{{commit}}") == head:
            self._check_tag_matches(previous, version)
            if options.bump:
                raise ReleaseError(
                    f"Current commit is already released as {previous}, so there's "
                    "nothing to bump; omit bump to finish that release"
                )
            self._resume(previous, options)
            return

        if previous:
            self._check_tag_matches(previous, version)
            bump = cast(
                "Bump | None", options.bump or self._find_bump(previous, version)
            )
            if bump is None:
                raise ReleaseError(
                    f"No releasable changes since {previous}, only "
                    f"{'/'.join(sorted(_UNRELEASED_TYPES))} commits; pass bump to "
                    "release anyway"
                )
            new_version = _bump_version(version, bump)
        else:
            # first release: use version as is unless told otherwise
            new_version = (
                _bump_version(version, cast(Bump, options.bump))
                if options.bump
                else version
            )

        tag = f"v{new_version}"
        if self._git("tag", "--list", tag):
            raise ReleaseError(f"Tag {tag} already exists")

        notes = self._render_notes(previous, "HEAD", tag, options.github)
        print(f"\nRelease: {previous or '(none)'} -> {tag}\n\n{notes}\n", flush=True)
        if hidden := self._find_hidden(previous, "HEAD"):
            print("Left out of release notes:")
            print(
                "".join(f"- {sha[:7]} {title}\n" for sha, title in hidden), flush=True
            )
        if options.dry_run:
            print("Dry run: nothing released")
            return

        if error := self._run_checks():
            raise ReleaseError(f"Checks failed, nothing released\n{error}")
        # checks take a while, so ensure nothing changed meanwhile
        if self._git("rev-parse", "HEAD") != head or self._git("status", "--porcelain"):
            raise ReleaseError("Project changed while running checks")

        _confirm(f"Release {tag}?", options)
        self._create(tag, new_version, head)
        self._finish(tag, notes, options)

    def _resume(self, tag: str, options: ReleaseOptions):
        """
        Finish the release with the given tag, skipping any steps already done.
        """
        if not _TAG_RE.fullmatch(tag):
            raise ReleaseError(f"Not a release tag: {tag!r}")
        if not self._git("ls-remote", "origin", f"refs/tags/{tag}"):
            raise ReleaseError(f"Tag {tag} doesn't exist on the remote")
        self._check_tag_matches(
            tag, _get_version(self._git("show", f"{tag}:pyproject.toml"))
        )

        print(f"\nResuming release: {tag}", flush=True)
        if options.dry_run:
            print("Dry run: nothing released")
            return
        _confirm(f"Finish release {tag}?", options)

        has_parent = self._git_ok("rev-parse", "--verify", "--quiet", f"{tag}^")
        previous = self._find_release(f"{tag}^") if has_parent else None
        notes = self._render_notes(previous, tag, tag, options.github)
        with self._worktree(tag) as source:
            self._build(source)
        self._finish(tag, notes, options)

    def _create(self, tag: str, version: str, head: str):
        """
        Create the release commit and tag, build it, and push it. Undone upon failure,
        unless pushed.
        """
        paths = ["pyproject.toml"]
        paths += [name for name in LOCK_FILES if self._git("ls-files", name)]
        originals = {
            path: path.read_bytes() for path in (self._root / name for name in paths)
        }

        def undo():
            self._git_ok("tag", "--delete", tag)
            # restores files in the release commit, but fails rather than discarding
            # any other changes made meanwhile
            if self._git("rev-parse", "HEAD") != head:
                self._git("reset", "--keep", head)
            else:
                self._git("reset", "--quiet", "--", *paths)
                for path, content in originals.items():
                    path.write_bytes(content)

        try:
            pyproject = self._root / "pyproject.toml"
            pyproject.write_text(_set_version(pyproject.read_text(), version))
            refresh_lock(self._config, self._root)

            # unchanged for a first release
            if self._git("status", "--porcelain", "--", *paths):
                self._git("commit", "-m", f"chore: release {version}", "--", *paths)
            self._git("tag", "--annotate", tag, "-m", f"Release {version}")

            with self._worktree(tag) as source:
                self._build(source)

            self._push(tag)
        except _PushUnknownError:
            raise
        except BaseException:
            print("Undoing local release commit and tag", flush=True)
            undo()
            raise

    def _push(self, tag: str):
        """
        Push the release commit and tag together.
        """
        branch = self._release.branch
        refs = [f"HEAD:refs/heads/{branch}", f"refs/tags/{tag}"]
        try:
            self._git("push", "--atomic", "origin", *refs)
        except ReleaseError as e:
            # may have been pushed even so, e.g. if the connection was lost
            try:
                pushed = self._git("ls-remote", "origin", f"refs/tags/{tag}")
            except ReleaseError:
                raise _PushUnknownError(
                    f"Failed to push, and to check whether {tag} was pushed. If it "
                    "was, rerun to finish the release; otherwise delete the local tag "
                    f"and release commit.\n{e}"
                ) from e
            if not pushed:
                raise
        print(f"Pushed {tag}", flush=True)

    def _finish(self, tag: str, notes: str, options: ReleaseOptions):
        """
        Run steps following the push, each of which is skipped if already done.
        """
        try:
            path = _paths.RELEASE_PATH / f"{tag}.md"
            (self._root / path).parent.mkdir(parents=True, exist_ok=True)
            (self._root / path).write_text(notes + "\n")
            print(f"Wrote release notes: {path}", flush=True)

            self._publish(tag)
            if options.github:
                self._finish_github(tag, path)
        except (Exception, SystemExit) as e:
            flag = " --github" if options.github else ""
            raise ReleaseError(
                f"{tag} was pushed, but not all steps finished: {e}\n"
                f"To finish it: doit release{flag} --resume {tag}"
            ) from e
        print(f"\nReleased {tag}", flush=True)

    def _finish_github(self, tag: str, notes_path: Path):
        """
        Create the GitHub release and trigger the docs workflow.
        """
        assert (github := self._config.github)
        repo = ["--repo", github.repo]
        branch = self._release.branch
        # a newer release may exist if resuming an old one
        is_latest = self._find_release(f"origin/{branch}") in (tag, None)

        if self._succeeds(["gh", "release", "view", tag, *repo]):
            print(f"GitHub release {tag} already exists", flush=True)
        else:
            run(
                [
                    *("gh", "release", "create", tag, *repo),
                    *("--title", tag, "--verify-tag"),
                    *("--notes-file", str(self._root / notes_path)),
                    f"--latest={str(is_latest).lower()}",
                ]
            )

        if github.docs_workflow and is_latest:
            run(
                [
                    *("gh", "workflow", "run", DOCS_WORKFLOW, *repo),
                    *("--ref", branch, "--raw-field", f"ref={tag}"),
                ]
            )

    def _build(self, source: Path):
        """
        Build artifacts from the given checkout, if publishing is configured.
        """
        if self._config.tools.publish is None:
            return
        cleanup_dir(self._artifacts_dir)
        run(["uv", "build", str(source), "--out-dir", str(self._artifacts_dir)])

    def _publish(self, tag: str):
        """
        Publish artifacts which aren't published yet, if publishing is configured.
        """
        if self._config.tools.publish is None:
            return
        pyproject = tomlkit.parse((self._root / "pyproject.toml").read_text()).unwrap()

        artifacts = [
            path
            for path in sorted(self._artifacts_dir.iterdir())
            if path.name.endswith((".whl", ".tar.gz"))
        ]
        if not artifacts:
            raise ReleaseError(f"No build artifacts in {self._artifacts_dir}")

        # with a custom index, leave it to the user's uv configuration
        uv_config = pyproject.get("tool", {}).get("uv", {})
        if "UV_PUBLISH_URL" not in os.environ and "publish-url" not in uv_config:
            published = _get_published(pyproject["project"]["name"], tag[1:])
            artifacts = [path for path in artifacts if path.name not in published]

        if artifacts:
            run(["uv", "publish", *map(str, artifacts)])
        else:
            print(f"{tag} already published to PyPI", flush=True)

    @property
    def _artifacts_dir(self) -> Path:
        assert (publish := self._config.tools.publish)
        return self._root / (publish.out_dir or "dist")

    @contextmanager
    def _worktree(self, ref: str) -> Iterator[Path]:
        """
        Temporarily check out the given ref, so that only what's committed is used.
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source"
            self._git("worktree", "add", "--detach", str(path), ref)
            try:
                yield path
            finally:
                self._git("worktree", "remove", "--force", str(path))

    def _check_repo(self):
        """
        Ensure the release branch is checked out, clean and in sync with the remote.
        """
        branch = self._release.branch
        if (current := self._git("branch", "--show-current")) != branch:
            raise ReleaseError(
                f"Releases are made from {branch!r}, but current branch is {current!r}"
            )
        if changes := self._git("status", "--porcelain"):
            raise ReleaseError(f"There are uncommitted changes:\n{changes}")

        self._git(
            "fetch",
            "--tags",
            "origin",
            f"+refs/heads/{branch}:refs/remotes/origin/{branch}",
        )
        if self._git("rev-parse", "HEAD") != self._git("rev-parse", f"origin/{branch}"):
            raise ReleaseError(
                f"{branch!r} differs from 'origin/{branch}'; pull or push first"
            )

    def _check_github(self):
        """
        Ensure the GitHub CLI can access the configured repository.
        """
        if (github := self._config.github) is None:
            raise ReleaseError("--github requires ProjectConfig.github")
        _capture(["gh", "repo", "view", github.repo, "--json", "name"], self._root)

    def _check_tag_matches(self, tag: str, version: str):
        if tag != f"v{version}":
            raise ReleaseError(
                f"Latest release tag is {tag}, but the version in pyproject.toml is "
                f"{version}. If {version} was already released, tag its commit as "
                f"v{version} and push the tag; otherwise set the version to {tag[1:]}, "
                "as it's bumped by the release"
            )

    def _find_release(self, ref: str) -> str | None:
        """
        Find the release tag closest to the given ref in its history.
        """
        tags = self._git("tag", "--merged", ref).splitlines()
        if not (releases := [tag for tag in tags if _TAG_RE.fullmatch(tag)]):
            return None
        matches = [f"--match={tag}" for tag in releases]
        return self._git("describe", "--tags", "--abbrev=0", *matches, ref)

    def _find_bump(self, previous: str, version: str) -> Bump | None:
        """
        Determine the version part to bump from commits since the previous release.
        """
        commits = self._get_commits(previous, "HEAD")
        is_zero = version.startswith("0.")

        bumps: set[Bump] = set()
        for commit in commits:
            match = _COMMIT_TYPE_RE.match(commit["raw_message"])
            type_ = match[1].lower() if commit.get("conventional") and match else None
            if commit.get("breaking"):
                bumps.add("minor" if is_zero else "major")
            elif type_ == "feat":
                bumps.add("patch" if is_zero else "minor")
            elif type_ not in _UNRELEASED_TYPES:
                bumps.add("patch")

        order: tuple[Bump, ...] = ("major", "minor", "patch")
        return next((bump for bump in order if bump in bumps), None)

    def _render_notes(
        self, previous: str | None, ref: str, tag: str, github: bool
    ) -> str:
        """
        Render notes for commits since the previous release, attributed to GitHub users
        if enabled, else to git authors.
        """
        args = ["--tag", tag]
        env: dict[str, str] = {}
        if github:
            assert self._config.github
            args += ["--github-repo", self._config.github.repo]
            env["GITHUB_TOKEN"] = _capture(["gh", "auth", "token"], self._root)
        else:
            args.append("--offline")

        for sha, _ in self._find_hidden(previous, ref):
            args += ["--skip-commit", sha]

        # add co-authors to git-cliff's context, then render notes from it
        context = json.loads(
            self._cliff_range(previous, ref, *args, "--context", env=env)
        )
        commits = [commit for release in context for commit in release["commits"]]
        authors = self._get_trailer_authors(previous, ref)
        if github:
            authors |= self._get_github_authors([commit["id"] for commit in commits])
        for commit in commits:
            coauthors = self._find_coauthors(commit, authors.get(commit["id"], []))
            commit["extra"] = {"coauthors": [str(author) for author in coauthors]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "context.json"
            path.write_text(json.dumps(context), encoding="utf-8")
            notes = self._cliff("--offline", "--from-context", str(path))
        notes = notes or "No notable changes"

        if github and previous:
            assert self._config.github
            url = f"https://github.com/{self._config.github.repo}"
            notes += f"\n\n**Full changelog**: {url}/compare/{previous}...{tag}"
        return notes.strip()

    def _find_coauthors(
        self, commit: dict[str, Any], authors: list[_Author]
    ) -> list[_Author]:
        """
        Find co-authors to credit for a commit among its authors, listing each person
        once and leaving out the main author.
        """
        main = _Author(
            name=commit["author"]["name"] or "",
            email=commit["author"]["email"] or "",
            username=(commit.get("remote") or {}).get("username"),
        )
        people = [main]
        for author in authors:
            if any(
                ignored.lower() in f"{author.name} <{author.email}>".lower()
                for ignored in self._release.ignored_coauthors
            ):
                continue
            index = next((i for i, p in enumerate(people) if p.is_same(author)), None)
            if index is None:
                people.append(author)
            elif author.username and not people[index].username:
                people[index] = author
        return people[1:]

    def _get_trailer_authors(
        self, previous: str | None, ref: str
    ) -> dict[str, list[_Author]]:
        """
        Get co-authors from `Co-authored-by` trailers by commit.
        """
        trailers = "key=Co-authored-by,valueonly,unfold,separator=%x00"
        range_ = f"{previous}..{ref}" if previous else ref
        output = self._git("log", f"--format=%H%x00%(trailers:{trailers})", range_)
        result: dict[str, list[_Author]] = {}
        for line in output.split("\n"):
            sha, *values = line.split("\0")
            matches = [_COAUTHOR_RE.fullmatch(value.strip()) for value in values]
            result[sha] = [
                _Author(name=match[1].strip(), email=(match[2] or "").strip())
                for match in matches
                if match and match[1].strip()
            ]
        return result

    def _get_github_authors(self, shas: list[str]) -> dict[str, list[_Author]]:
        """
        Get all authors from GitHub by commit, leaving out commits it doesn't have.
        """
        assert self._config.github
        owner, name = self._config.github.repo.split("/")
        fields = (
            "... on Commit { authors(first: 100) "
            "{ nodes { name email user { login } } } }"
        )
        result: dict[str, list[_Author]] = {}
        for start in range(0, len(shas), _GITHUB_BATCH_SIZE):
            objects = " ".join(
                f'_{sha}: object(oid: "{sha}") {{ {fields} }}'
                for sha in shas[start : start + _GITHUB_BATCH_SIZE]
            )
            query = (
                "query($owner: String!, $name: String!) "
                f"{{ repository(owner: $owner, name: $name) {{ {objects} }} }}"
            )
            output = _capture(
                [
                    *("gh", "api", "graphql", "--raw-field", f"query={query}"),
                    *("--raw-field", f"owner={owner}", "--raw-field", f"name={name}"),
                ],
                self._root,
            )
            for key, commit in json.loads(output)["data"]["repository"].items():
                if commit:
                    result[key[1:]] = [
                        _Author(
                            name=node["name"] or "",
                            email=node["email"] or "",
                            username=(node["user"] or {}).get("login"),
                        )
                        for node in commit["authors"]["nodes"]
                    ]
        return result

    def _find_hidden(self, previous: str | None, ref: str) -> list[tuple[str, str]]:
        """
        Find commits left out of the release notes by a `Release-Notes: skip` trailer,
        as `(sha, subject)`. Breaking changes are never left out.
        """
        fields = "%H%x00%(trailers:key=Release-Notes,valueonly,separator=%x2C)%x00%s"
        range_ = f"{previous}..{ref}" if previous else ref
        marked: list[tuple[str, str]] = []
        for line in self._git("log", f"--format={fields}", range_).splitlines():
            sha, value, subject = line.split("\0")
            if value.strip().lower() == "skip":
                marked.append((sha, subject))
        if not marked:
            return []

        commits = self._get_commits(previous, ref)
        breaking = {commit["id"] for commit in commits if commit.get("breaking")}
        return [(sha, subject) for sha, subject in marked if sha not in breaking]

    def _get_commits(self, previous: str | None, ref: str) -> list[dict[str, Any]]:
        """
        Get commits since the previous release as parsed by git-cliff.
        """
        output = self._cliff_range(previous, ref, "--offline", "--context")
        return [
            commit for release in json.loads(output) for commit in release["commits"]
        ]

    def _cliff_range(
        self,
        previous: str | None,
        ref: str,
        *args: str,
        env: dict[str, str] | None = None,
    ) -> str:
        """
        Run git-cliff for commits since the previous release, or all if there's none.
        """
        if previous:
            return self._cliff(f"{previous}..{ref}", *args, env=env)
        # git-cliff has no way to specify a range from the first commit, so check out
        # the ref to get its whole history
        with self._worktree(ref) as source:
            return self._cliff(*args, cwd=source, env=env)

    def _cliff(
        self, *args: str, cwd: Path | None = None, env: dict[str, str] | None = None
    ) -> str:
        cmd = ["git-cliff", "--config", str(_CLIFF_CONFIG), *args]
        return _capture(cmd, cwd or self._root, env)

    def _git(self, *args: str) -> str:
        return _capture(["git", *args], self._root)

    def _git_ok(self, *args: str) -> bool:
        return self._succeeds(["git", *args])

    def _succeeds(self, cmd: list[str]) -> bool:
        try:
            _capture(cmd, self._root)
        except ReleaseError:
            return False
        return True


@dataclass(frozen=True, kw_only=True)
class _Author:
    """
    Author or co-author of a commit.
    """

    name: str
    email: str
    username: str | None = None
    """
    GitHub username, if known.
    """

    def __str__(self) -> str:
        return f"@{self.username}" if self.username else self.name

    def is_same(self, other: _Author) -> bool:
        """
        Whether both are the same person, who may use multiple emails.
        """
        if self.username and other.username:
            return self.username.lower() == other.username.lower()
        return any(
            a and a.lower() == b.lower()
            for a, b in ((self.email, other.email), (self.name, other.name))
        )


class _PushUnknownError(ReleaseError):
    """
    Raised if it can't be determined whether the release was pushed.
    """


def _capture(cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> str:
    """
    Run command and get its output, without surrounding whitespace.
    """
    try:
        result = subprocess.run(
            cmd,
            cwd=cwd,
            env={**get_env(), **(env or {})},
            capture_output=True,
            encoding="utf-8",
        )
    except FileNotFoundError as e:
        hint = "; install pyprojkit[release]" if cmd[0] == "git-cliff" else ""
        raise ReleaseError(f"{cmd[0]} not found{hint}") from e
    if result.returncode != 0:
        raise ReleaseError(f"{' '.join(cmd)} failed:\n{result.stderr.strip()}")
    return result.stdout.strip()


def _confirm(question: str, options: ReleaseOptions):
    if options.yes:
        return
    print(f"{question} [y/N] ", end="", flush=True)
    if sys.stdin.readline().strip().lower() not in ("y", "yes"):
        raise ReleaseError("Not confirmed, nothing released")


def _get_version(pyproject: str) -> str:
    version = tomlkit.parse(pyproject).unwrap().get("project", {}).get("version")
    if version is None or not _TAG_RE.fullmatch(f"v{version}"):
        raise ReleaseError(
            "pyproject.toml must set project.version as <major>.<minor>.<patch>, got: "
            f"{version!r}"
        )
    return version


def _set_version(pyproject: str, version: str) -> str:
    doc = tomlkit.parse(pyproject)
    cast(dict[str, Any], doc["project"])["version"] = version
    return tomlkit.dumps(doc)


def _bump_version(version: str, bump: Bump) -> str:
    major, minor, patch = (int(part) for part in version.split("."))
    match bump:
        case "major":
            return f"{major + 1}.0.0"
        case "minor":
            return f"{major}.{minor + 1}.0"
        case "patch":
            return f"{major}.{minor}.{patch + 1}"


def _get_published(name: str, version: str) -> set[str]:
    """
    Get names of files already published to PyPI for the given version.
    """
    try:
        with urllib.request.urlopen(
            f"https://pypi.org/pypi/{name}/{version}/json", timeout=30
        ) as response:
            return {file["filename"] for file in json.load(response)["urls"]}
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return set()
        raise
