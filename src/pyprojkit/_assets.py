"""
Static assets used by the `pyprojkit.sphinx` extension, which are installed in a
project's documentation upon sync.

Separate from the extension itself, as sync doesn't require the `sphinx` extra.
"""

from __future__ import annotations

from pathlib import Path

__all__ = [
    "STATIC_DIR",
    "ASSETS_DIR",
    "get_assets",
]

STATIC_DIR = "_static"
"""
Static directory, relative to the sphinx source directory.
"""

ASSETS_DIR = "pyprojkit"
"""
Directory of installed assets, relative to the static directory. Owned by pyprojkit:
sync removes any other files in it.
"""

_SOURCE_PATH = Path(__file__).parent / "_static"


def get_assets() -> dict[str, str]:
    """
    Get the content of each asset by filename.
    """
    return {path.name: path.read_text() for path in sorted(_SOURCE_PATH.iterdir())}
