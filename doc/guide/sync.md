(syncing-pyprojecttoml)=
# Syncing `pyproject.toml`

Formatters and other tools read their settings from `pyproject.toml`, so PyProjKit writes them there — `pyproject.toml` remains the single source of truth for the tools themselves, while `pyprojconf.py` is the single source of truth for you.

## Managed content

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

(agent-skill)=
## Agent skill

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

(readme-processing)=
## README processing

With `ProjectConfig.process_readme=True`, sync replaces the content between pairs of marker comments in `README.md`. Each feature is only used if its markers are present, and everything outside of the markers is left alone. Markers in code, such as the examples below, are ignored.

### Badges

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

### Description

To insert `ProjectConfig.description` as a paragraph, add these markers, each on its own line:

```markdown
<!-- pyprojkit-description-start -->
<!-- pyprojkit-description-end -->
```

These also work in documentation pages, i.e. all `.md` files in the Sphinx source directory if `tools.sphinx` is set, even without `process_readme`.

(included-files)=
### Included files

To share content between the README and documentation, write it in a documentation page and include that in the README, with each marker on its own line:

```markdown
<!-- pyprojkit-include-start file="doc/guide/getting-started.md" level=2 -->
<!-- pyprojkit-include-end -->
```

- `file` is the file to include, relative to the project root
- `level` is the level at which to put the file's top-level (`#`) headings, with others shifted accordingly: with `level=2`, `#` becomes `##` and `##` becomes `###`. The default is 1, which leaves headings as they are

Front matter and MyST labels, e.g. `(getting-started)=`, are left out. To link to another page such that it works in both places, give the page a label matching its heading's anchor on GitHub, and link to that: `[Getting started](#getting-started)`.

Sync fails if the file has content which wouldn't work in the README: MyST directives and roles, relative links (besides images of [examples](#example-testcases)), headings which would exceed level 6, or underlined headings.

### Table of contents

To insert a table of contents linking to the README's headings, add these markers, each on its own line:

```markdown
<!-- pyprojkit-toc-start min=2 max=3 -->
<!-- pyprojkit-toc-end -->
```

- `min` and `max` are the heading levels to list, inclusive, from 1 to 6. The defaults are 2 and 3, which leave out the README's title

It's generated after badges and included files are inserted, so it covers the headings of included files. All headings within the given levels are listed, including any before the table of contents. Links use the same anchors as GitHub, with `-1`, `-2`, etc. added to those of repeated headings.

A README can only have one table of contents.

### Link to documentation

To insert a paragraph linking to the documentation, add these markers, each on its own line:

```markdown
<!-- pyprojkit-documentation-start -->
<!-- pyprojkit-documentation-end -->
```

It reads "View the full documentation here:", followed by the [documentation link](#documentation-link).

### Code examples

The code and output of testcases can be inserted as well. These are updated by `doit examples` instead of sync, since it requires running them; see [Example testcases](#example-testcases).

## Check mode

Verify a project is in sync without writing (e.g. in CI):

```bash
pyprojkit sync --check
```

Prints a diff and exits nonzero if `pyproject.toml` or any generated file is out of date.
