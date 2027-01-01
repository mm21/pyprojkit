(path-conventions)=
# Path conventions

All tasks share the same layout:

- `__cache__/`: caches (doit db, pytest cache, coverage data, nox envs)
- `__out__/`: generated artifacts (`test/` coverage + JUnit results, `doc/html`, `analysis/`, `uv/` build artifacts)
- `badges/`: generated badge SVGs
- `src/<package>`: package sources consumed by the `init` task; the containing directory is configurable via `ProjectConfig.source_path` (default `"src"`, `"."` for a flat layout), and per package via `PackageSpec`, e.g. `packages=("my_package", PackageSpec("my_plugin", source_path="plugins"))`; tests live in `ProjectConfig.test_paths` (default `("test",)`), which is also synced to pytest's `testpaths`
