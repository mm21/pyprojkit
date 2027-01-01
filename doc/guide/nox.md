(nox-sessions)=
# nox sessions

`NoxFactory.create_test_session()` registers a `test` session which, for each pinned interpreter, syncs the project's dev dependency group via uv into the session environment and runs pytest:

```bash
$ nox -l
* test-3.12.13
* test-3.13.13
* test-3.14.6
```

Extra arguments pass through to pytest: `nox -s test-3.12.13 -- -k my_test`.
