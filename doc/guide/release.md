(releases)=
# Releases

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
