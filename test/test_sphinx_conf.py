from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from pyprojkit import ConfigError, ProjectConfig, SphinxConfig, sync
from pyprojkit.skill import render_skill

CONF = '''\
"""
# pyprojkit-extensions-start
"""
project = "My project"

extensions = [
    "first",
    # pyprojkit-extensions-start
    "stale",
    # pyprojkit-extensions-end
    "last",
]

# pyprojkit-autodoc2-start
# pyprojkit-autodoc2-end
autodoc2_output_dir = "custom"
'''

EXPECTED = '''\
"""
# pyprojkit-extensions-start
"""
project = "My project"

extensions = [
    "first",
    # pyprojkit-extensions-start
    "myst_parser",
    "pyprojkit.sphinx",
    "sphinx.ext.githubpages",
    "sphinx.ext.intersphinx",
    "sphinx_better_fieldlist",
    "sphinx_copybutton",
    # pyprojkit-extensions-end
    "last",
]

# pyprojkit-autodoc2-start
autodoc2_packages = [
    "../src/fixture_pkg",
]
autodoc2_render_plugin = "pyprojkit.sphinx.MystRenderer"
autodoc2_output_dir = "api"
autodoc2_index_template = None
autodoc2_skip_module_regexes = [r".*\\._.*"]
autodoc2_hidden_objects = ["dunder", "private"]
autodoc2_class_inheritance = True
autodoc2_docstrings = "all"
# pyprojkit-autodoc2-end
autodoc2_output_dir = "custom"
'''

EXTENSIONS = "# pyprojkit-extensions-start\n# pyprojkit-extensions-end\n"


@pytest.fixture
def conf(project: Path) -> Path:
    path = project / "doc" / "conf.py"
    path.parent.mkdir(exist_ok=True)
    path.write_text(CONF)
    return path


@pytest.fixture
def enable(config: ProjectConfig) -> Callable[[SphinxConfig], ProjectConfig]:
    return lambda sphinx: replace(config, tools=replace(config.tools, sphinx=sphinx))


def test_sync(
    project: Path,
    conf: Path,
    config: ProjectConfig,
    enable: Callable[[SphinxConfig], ProjectConfig],
    capsys: pytest.CaptureFixture[str],
):
    # sphinx isn't configured
    sync(config, project)
    assert conf.read_text() == CONF

    enabled = enable(SphinxConfig.create_recommended())
    assert sync(enabled, project, check=True) is False
    assert "doc/conf.py" in capsys.readouterr().out
    assert conf.read_text() == CONF

    sync(enabled, project)
    assert conf.read_text() == EXPECTED
    assert sync(enabled, project, check=True) is True

    # nothing to do without markers or the file
    conf.write_text("extensions = []\n")
    sync(enabled, project)
    assert conf.read_text() == "extensions = []\n"
    conf.unlink()
    sync(enabled, project)
    assert not conf.exists()


def test_other_blocks(
    project: Path, conf: Path, enable: Callable[[SphinxConfig], ProjectConfig]
):
    conf.write_text("""\
# pyprojkit-general-start
# pyprojkit-general-end
myst_enable_extensions = [
    # pyprojkit-myst-extensions-start
    # pyprojkit-myst-extensions-end
]
# pyprojkit-html-start
# pyprojkit-html-end
""")

    def get_settings(config: ProjectConfig) -> dict[str, Any]:
        sync(config, project)
        settings: dict[str, Any] = {"project": "Name", "release": "1.0"}
        exec(conf.read_text(), settings)
        return settings

    config = enable(SphinxConfig.create_recommended())
    settings = get_settings(
        replace(config, documentation_url="https://docs.example.com/")
    )
    assert settings["default_role"] == "any"
    assert settings["toc_object_entries_show_parents"] == "hide"
    assert "fieldlist" in settings["myst_enable_extensions"]
    assert settings["html_baseurl"] == "https://docs.example.com/"
    assert settings["html_theme"] == "furo"
    assert settings["html_title"] == "Name 1.0"
    assert settings["html_static_path"] == ["_static"]

    # unknown link, and static directory which may not exist
    settings = get_settings(enable(SphinxConfig()))
    assert "html_baseurl" not in settings
    assert "html_static_path" not in settings


def test_without_builtin_extension(
    project: Path, conf: Path, enable: Callable[[SphinxConfig], ProjectConfig]
):
    config = enable(SphinxConfig())
    with pytest.raises(ConfigError, match="requires SphinxConfig.builtin_extension"):
        sync(config, project)

    conf.write_text(f"extensions = [\n{EXTENSIONS}]\n")
    sync(config, project)
    assert '"sphinx_copybutton",\n' in conf.read_text()
    assert "pyprojkit.sphinx" not in conf.read_text()


@pytest.mark.parametrize(
    "text, error",
    [
        (EXTENSIONS, "must be inside of a list"),
        (f"extensions = {{\n{EXTENSIONS}}}\n", "must be inside of a list"),
        (f'extensions = [\n"a"\n{EXTENSIONS}]\n', "missing comma before"),
        (f'extensions = [\n"a"  # a\n\n{EXTENSIONS}]\n', "missing comma before"),
        (f"extensions = [\n{EXTENSIONS}{EXTENSIONS}]\n", "can only be used once"),
        (
            "x = [\n# pyprojkit-autodoc2-start\n# pyprojkit-autodoc2-end\n]\n",
            "can't be inside of brackets",
        ),
        ("x = [\n# pyprojkit-extensions-start\n]\n", "has no end marker"),
        ("# pyprojkit-autodoc2-end\n", "has no start marker"),
        (
            "# pyprojkit-autodoc2-start\n# pyprojkit-autodoc2-start\n",
            "has no end marker before",
        ),
        ("# pyprojkit-other-start\n", "invalid marker"),
        ("x = 1  # pyprojkit-autodoc2-start\n", "must be on its own line"),
        ("x = [\n", "failed to parse"),
    ],
)
def test_invalid(
    project: Path,
    conf: Path,
    enable: Callable[[SphinxConfig], ProjectConfig],
    text: str,
    error: str,
):
    pyproject = (project / "pyproject.toml").read_text()
    conf.write_text(text)
    with pytest.raises(ConfigError, match=f"doc/conf.py: .*{error}"):
        sync(enable(SphinxConfig.create_recommended()), project)
    # nothing is written
    assert conf.read_text() == text
    assert (project / "pyproject.toml").read_text() == pyproject


def test_skill(enable: Callable[[SphinxConfig], ProjectConfig]):
    content = render_skill(enable(SphinxConfig.create_recommended()))
    assert "   # pyprojkit-autodoc2-start\n" in content
    assert "       # pyprojkit-extensions-start\n" in content

    content = render_skill(enable(SphinxConfig()))
    assert "pyprojkit-autodoc2" not in content
    assert "       # pyprojkit-extensions-start\n" in content
