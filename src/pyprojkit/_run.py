"""
Subprocess helpers for task actions.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path


def run(
    cmd: list[str],
    expect_rc: int | set[int] = 0,
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
):
    """
    Run command, exiting if the return code is not among the expected ones.

    See `get_env()` for the environment used, to which `env` is added.
    """
    expect_rcs = expect_rc if isinstance(expect_rc, set) else {expect_rc}
    # flush so this precedes the output of the command
    print(f"=== Running: {cmd}", flush=True)
    rc = subprocess.call(cmd, cwd=cwd, env=get_env() | (env or {}))
    if rc not in expect_rcs:
        sys.exit(f"{cmd[0]} failed: rc={rc}, cmd={cmd}")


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
