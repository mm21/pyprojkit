"""
Subprocess helpers for task actions.
"""

import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Generator
from contextvars import ContextVar
from pathlib import Path
from typing import IO

_captured_output: ContextVar[IO[bytes] | None] = ContextVar(
    "_captured_output", default=None
)
"""
File to which `run()` writes output in the current thread, if capturing.
"""


def run(
    cmd: list[str],
    expect_rc: int | set[int] = 0,
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
):
    """
    Run command, exiting if the return code is not among the expected ones.

    See `get_env()` for the environment used, to which `env` is added. Output is
    inherited unless within `capture_output()`.
    """
    expect_rcs = expect_rc if isinstance(expect_rc, set) else {expect_rc}
    full_env = get_env() | (env or {})
    header = f"=== Running: {cmd}"
    # flush header so it precedes the output of the command
    if (output := _captured_output.get()) is None:
        print(header, flush=True)
        rc = subprocess.call(cmd, cwd=cwd, env=full_env)
    else:
        output.write(f"{header}\n".encode())
        output.flush()
        rc = subprocess.call(
            cmd,
            cwd=cwd,
            env=full_env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
    if rc not in expect_rcs:
        sys.exit(f"{cmd[0]} failed: rc={rc}, cmd={cmd}")


@contextlib.contextmanager
def capture_output() -> Generator[IO[bytes]]:
    """
    Capture the output of commands run by `run()` in the current thread within the
    context, so those run by multiple threads don't interleave.

    :return: File containing the output, which is removed upon exit
    """
    with tempfile.TemporaryFile() as f:
        token = _captured_output.set(f)
        try:
            yield f
        finally:
            _captured_output.reset(token)


def get_env() -> dict[str, str]:
    """
    Get the environment for running commands: the current interpreter's bin directory is
    prepended to `PATH` so tools from the active environment are found even if it isn't
    activated.
    """
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join(
        [str(Path(sys.executable).parent), env.get("PATH", "")]
    )
    return env


def cleanup_dir(output_dir: Path | str):
    """
    Remove directory if it exists.
    """
    path = Path(output_dir)
    if path.exists():
        shutil.rmtree(path)
