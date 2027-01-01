"""
Pytest plugin which runs examples: testcases whose code and output are shown in
documentation by the `examples` task.

Load it in the top-level `conftest.py`, then mark testcases with `@mark.example`:

```python
pytest_plugins = ["pyprojkit.pytest"]
```

The body of an example runs in an empty temporary directory, so it can write files
without affecting the project. Fixtures are set up from the original directory.
"""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import sys
import tempfile
from collections.abc import Generator
from pathlib import Path
from typing import Any, TextIO

import pytest

from ._examples import MARK_NAME, RESULTS_ENV, write_collected, write_stdout

__all__ = [
    "pytest_configure",
    "pytest_collection_modifyitems",
    "pytest_runtest_call",
]


def pytest_configure(config: pytest.Config):
    """
    Register the `example` marker.
    """
    config.addinivalue_line(
        "markers",
        f"{MARK_NAME}: run in a temporary directory, for use in documentation by "
        "pyprojkit",
    )


def pytest_collection_modifyitems(items: list[pytest.Item]):
    """
    Record which testcases are examples if run by the `examples` task.
    """
    if results := os.environ.get(RESULTS_ENV):
        write_collected(
            Path(results),
            {item.nodeid: _is_example(item) for item in items},
        )


# last so it's innermost, as pytest's own capturing would otherwise replace stdout
@pytest.hookimpl(wrapper=True, trylast=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, Any, Any]:
    """
    Run examples in a temporary directory, saving their output if run by the `examples`
    task.
    """
    if not _is_example(item):
        return (yield)

    stdout = _Tee(sys.stdout)
    with tempfile.TemporaryDirectory() as tmp:
        with contextlib.chdir(tmp), contextlib.redirect_stdout(stdout):
            result = yield
        if results := os.environ.get(RESULTS_ENV):
            files = write_stdout(Path(results), item.nodeid, stdout.getvalue())
            shutil.copytree(tmp, files)
    return result


class _Tee(io.StringIO):
    """
    Records text while also writing it to another stream.
    """

    def __init__(self, stream: TextIO):
        super().__init__()
        self._stream = stream

    def write(self, s: str, /) -> int:
        self._stream.write(s)
        return super().write(s)

    def flush(self):
        self._stream.flush()


def _is_example(item: pytest.Item) -> bool:
    return item.get_closest_marker(MARK_NAME) is not None
