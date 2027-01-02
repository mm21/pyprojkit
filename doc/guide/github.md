(github-integration)=
# GitHub integration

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

## Native dependencies and setup steps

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

## Triggering workflows

Trigger workflows from GitHub's Actions tab or the command line:

```bash
gh workflow run pyprojkit-release.yml
gh workflow run pyprojkit-release.yml -f dry_run=true
gh workflow run pyprojkit-release.yml -f bump=minor
gh workflow run pyprojkit-release.yml -f resume=v0.9.2
gh workflow run pyprojkit-docs.yml -f ref=v0.9.2
```

## Initial repo setup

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

### Only allow squash merging

Each pull request then becomes a single commit whose message is the pull request's title, so the title determines the version bump and the entry in the release notes. With merge commits, these are based on the individual commits instead, and the pull request's title is ignored.

```bash
gh api -X PATCH "repos/{owner}/{repo}" \
  -F allow_squash_merge=true \
  -F allow_merge_commit=false \
  -F allow_rebase_merge=false \
  -f squash_merge_commit_title=PR_TITLE \
  -f squash_merge_commit_message=PR_BODY
```

### Protect the default branch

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

### Add a deploy key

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

### Require the preflight check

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

### Enable GitHub Pages

This sets the source of GitHub Pages to GitHub Actions, as needed by the docs workflow:

```bash
gh api -X POST "repos/{owner}/{repo}/pages" -f build_type=workflow
```

If Pages is already enabled, use `-X PUT` instead to change its source.

### Add a trusted publisher on PyPI

The release workflow has no PyPI token; instead, PyPI must be configured to accept releases from it, as a [trusted publisher](https://docs.pypi.org/trusted-publishers/). This can only be done on PyPI's website: in the project's publishing settings, or for a project which isn't on PyPI yet, as a pending publisher in [your account's publishing settings](https://pypi.org/manage/account/publishing/). Choose GitHub and enter:

- Owner and repository name: those in `GitHubConfig.repo`
- Workflow name: `pyprojkit-release.yml`
- Environment name: leave blank
