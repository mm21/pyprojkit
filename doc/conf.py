"""
Configuration file for the Sphinx documentation builder.

See: https://www.sphinx-doc.org/en/master/usage/configuration.html
"""

import tomllib
from pathlib import Path

DOC_PATH = Path(__file__).resolve().parent

# -- Project information -------------------------------------------------------

project = "PyProjKit"
copyright = "2026, mm21"
author = "mm21"
release = tomllib.loads((DOC_PATH.parent / "pyproject.toml").read_text())["project"][
    "version"
]

# -- General configuration -----------------------------------------------------

keep_warnings = True

default_role = "any"

extensions = [
    "myst_parser",
    "pyprojkit.sphinx",
    "sphinx.ext.githubpages",
    "sphinx.ext.intersphinx",
    "sphinx_better_fieldlist",
    "sphinx_copybutton",
]

myst_enable_extensions = [
    "colon_fence",
    "fieldlist",
    "attrs_inline",
]

# pages include sections of the README, whose headings start at a lower level
suppress_warnings = ["myst.header"]

autodoc2_packages = [
    "../src/pyprojkit",
]
autodoc2_index_template = None
autodoc2_render_plugin = "pyprojkit.sphinx.MystRenderer"
autodoc2_output_dir = "api"
autodoc2_skip_module_regexes = [r".*\._.*"]
autodoc2_hidden_objects = ["dunder", "private"]
autodoc2_class_inheritance = True
autodoc2_docstrings = "all"

toc_object_entries_show_parents = "hide"

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
}

# -- Options for HTML output ---------------------------------------------------

html_baseurl = "https://mm21.github.io/pyprojkit/"

html_theme = "furo"

html_title = f"{project} {release}"

html_static_path = ["_static"]

html_js_files = ["custom.js"]

# -- Custom config -------------------------------------------------------------


def setup(app):
    app.add_css_file("custom.css")
