(getting-started)=
# Getting started

Install from PyPI:

```bash
pip install pyprojkit
```

Or add it to your project's dev dependencies (tools are available as extras):

```toml
[dependency-groups]
dev = [
  "pyprojkit[all]"
]
```

Use `pyprojkit[essentials]` instead to leave out the dependencies for building documentation with Sphinx.

Then drop three small files into your project root.

`pyprojconf.py`:

```python
from pyprojkit import ProjectConfig, PythonVersions, RequiresPython

config = ProjectConfig(
    packages="my_package",
    requires_python=RequiresPython((3, 12)),
    pinned_python=PythonVersions(3, (12, 14)),
)
```

`dodo.py`:

```python
from pyprojkit import TaskFactory

__all__ = [
    # pyprojkit-all-start
    # pyprojkit-all-end
]

factory = TaskFactory()

# pyprojkit-tasks-start
# pyprojkit-tasks-end
```

`noxfile.py`:

```python
from pyprojkit import NoxFactory

test = NoxFactory().create_test_session()
```

Then sync your `pyproject.toml`, which also fills in the [tasks](#doit-tasks) in `dodo.py`, and run your workflow:

```bash
pyprojkit sync    # afterwards, also available as: doit sync
doit format
doit test
doit badges
nox
```

or run everything at once with `doit preflight`.
