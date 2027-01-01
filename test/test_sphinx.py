import re
from html import unescape
from pathlib import Path

import pytest
from sphinx.cmd.build import build_main

from pyprojkit._assets import get_assets

FILES = {
    "src/docpkg/__init__.py": '''\
"""Package."""
from .models import Model
from .models import Model as Renamed
from .cycle import missing
from .funcs import funcs
__all__ = ["Model", "Renamed", "funcs"]
''',
    "src/docpkg/cycle.py": "from . import missing\n",
    "src/docpkg/models.py": '''\
"""Models."""
from dataclasses import field
__all__ = ["Model", "Error", "external"]

class Model:
    """A model."""
    size: int = 1
    """Size of it."""
    name: str
    """Name of it."""
    label: str = "a: \'b\'"
    """Label of it."""
    tags: list[str] = field(default_factory=list)
    """Tags of it."""

class Error(Exception):
    """An error."""

class Unlisted:
    """Not public."""
''',
    "src/docpkg/funcs.py": '''\
"""Functions."""
from . import Model

def create(model: Model, path: str) -> Model:
    """Create it."""

def funcs():
    """Function."""
''',
    "src/docpkg/star.py": 'from .models import *\n__all__ = ["Model"]\n',
    "src/docpkg/_private.py": 'from .models import Model\n__all__ = ["Model"]\n',
    "doc/conf.py": """\
extensions = ["myst_parser", "pyprojkit.sphinx"]
autodoc2_packages = ["../src/docpkg"]
autodoc2_render_plugin = "pyprojkit.sphinx.MystRenderer"
autodoc2_output_dir = "build"
autodoc2_index_template = None
autodoc2_skip_module_regexes = [r".*\\._.*"]
autodoc2_hidden_objects = ["private"]
""",
    "doc/index.md": """\
# Docs

```{toctree}
build/docpkg/docpkg
```

{py:obj}`docpkg.Model` {py:obj}`Renamed` {py:obj}`docpkg.Model.size`
{py:obj}`docpkg.missing` {py:obj}`docpkg.unknown.name`
{doc}`Package page <build/docpkg/docpkg>`
""",
}


@pytest.fixture(scope="module")
def html(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("docs")
    _write_files(root)

    # as installed by sync
    assets = root / "doc" / "_static" / "pyprojkit"
    assets.mkdir(parents=True)
    for name, content in get_assets().items():
        (assets / name).write_text(content)

    out = root / "html"
    assert build_main(["-T", "-W", str(root / "doc"), str(out)]) == 0
    return out


def test_assets(html: Path):
    """
    Assets are added to pages and copied, even if `html_static_path` isn't set.
    """
    index = (html / "index.html").read_text()
    assert re.search(r'<link[^>]* href="_static/pyprojkit/pyprojkit\.css\?v=', index)
    assert re.search(r'<script src="_static/pyprojkit/pyprojkit\.js\?v=', index)
    for name, content in get_assets().items():
        assert (html / "_static" / "pyprojkit" / name).read_text() == content


def test_assets_not_installed(tmp_path: Path):
    doc = tmp_path / "doc"
    _write_files(tmp_path)

    assert build_main(["-T", "-W", str(doc), str(tmp_path / "html")]) == 0
    assert "pyprojkit.css" not in (tmp_path / "html" / "index.html").read_text()


def test_symbols(html: Path):
    """
    Symbols are only documented where they're defined, and if in `__all__`.
    """
    package = (html / "build/docpkg/docpkg.html").read_text()
    models = (html / "build/docpkg/docpkg.models.html").read_text()

    assert 'id="docpkg.models.Model"' in models
    assert "Unlisted" not in models
    assert 'id="docpkg.models.Model"' not in package
    assert 'id="docpkg.Model"' not in package


def test_indexes(html: Path):
    """
    Indexes separate symbols defined in a module from those it imports.
    """

    def get_index(module: str, name: str) -> str:
        text = (html / f"build/docpkg/{module}.html").read_text()
        section = text[text.index(f'<section id="{name}-index">') :]
        return unescape(re.sub(r"<[^>]+>|\s", "", section.split("</section>")[0]))

    package = get_index("docpkg", "class")
    assert "Canonical" not in package
    assert "ImportedModelmodelsAmodel.RenamedmodelsAmodel." in package

    models = get_index("docpkg.models", "class")
    assert "CanonicalModelAmodel." in models
    assert "Imported" not in models

    # imported function with the same name as a submodule, and by star import
    assert "ImportedfuncsfuncsFunction." in get_index("docpkg", "function")
    assert "ImportedModelmodels" in get_index("docpkg.star", "class").replace(
        "docpkg.", ""
    )
    assert "ErrorAnerror." in get_index("docpkg.models", "exception")


def test_aliases(html: Path):
    models = (html / "build/docpkg/docpkg.models.html").read_text()
    text = re.sub(r"<[^>]+>|\s", "", models[models.index('id="docpkg.models.Model"') :])

    assert "Aliases:docpkg.Modeldocpkg.Renameddocpkg.star.ModelAmodel." in text, (
        "expected public paths only"
    )
    assert text.count("Aliases:") == 1


def test_module_order(html: Path):
    package = (html / "build/docpkg/docpkg.html").read_text()
    names = re.findall(r'toctree-l2"><a[^>]*href="docpkg\.(\w+)\.html"', package)

    assert names == ["cycle", "funcs", "models", "star"]
    assert "Submodules" not in package


def test_refs(html: Path):
    """
    References resolve through imports, and unknown ones are left alone.
    """
    index = (html / "index.html").read_text()
    # links in the sidebar don't have a title
    links = re.findall(
        r'href="build/docpkg/docpkg\.models\.html#([^"]+)" title=', index
    )

    assert links.count("docpkg.models.Model") == 2
    assert links.count("docpkg.models.Model.size") == 1
    assert "docpkg.unknown.name" in index
    # other types of references aren't affected
    assert re.search(r'href="build/docpkg/docpkg\.html"><[^>]*>Package page<', index)


def test_signatures(html: Path):
    funcs = (html / "build/docpkg/docpkg.funcs.html").read_text()
    signature = funcs[funcs.index('id="docpkg.funcs.create"') :].split("</dt>")[0]
    text = unescape(re.sub(r"<[^>]+>|\s", "", signature.partition(">")[2]))

    assert "create(model:Model,path:str)→Model" in text
    assert signature.count('href="docpkg.models.html#docpkg.models.Model"') == 2


def test_values(html: Path):
    """
    Fields without a value aren't shown as having a value of `None`.
    """
    models = (html / "build/docpkg/docpkg.models.html").read_text()

    def get_signature(name: str) -> str:
        start = models.index(f'<dt class="sig sig-object py" id="docpkg.models.{name}"')
        return unescape(re.sub(r"<[^>]+>|\s", "", models[start:].split("</dt>")[0]))

    assert get_signature("Model.size") == "size:int=1¶"
    assert get_signature("Model.name") == "name:str¶"
    assert get_signature("Model.label") == """label:str="a:'b'"¶"""
    assert get_signature("Model.tags") == "tags:list[str]=field(...)¶"


def test_titles(html: Path):
    """
    Pages are titled by the full module name, but the table of contents isn't.
    """
    models = (html / "build/docpkg/docpkg.models.html").read_text()
    package = (html / "build/docpkg/docpkg.html").read_text()

    heading = models[models.index("<h1>") : models.index("</h1>")]
    assert re.sub(r"<[^>]+>", "", heading).startswith("docpkg.models")
    assert re.search(
        r'toctree-l2"><a[^>]*docpkg\.models\.html"><code[^>]*><span[^>]*>models<',
        package,
    )


def test_options(tmp_path: Path):
    """
    Options of autodoc2 which affect modules are respected.
    """
    pages = _build_pages(
        tmp_path,
        """\
autodoc2_no_index = True
autodoc2_deprecated_module_regexes = [r"docpkg\\.funcs"]
autodoc2_hidden_regexes = [r"docpkg\\.star"]
autodoc2_docstring_parser_regexes = [(r"docpkg\\.models.*", "rst")]
""",
    )
    module = "```{py:module} docpkg"
    assert f"{module}.models\n:noindex:\n```" in pages["docpkg.models"]
    assert f"{module}.funcs\n:noindex:\n:deprecated:\n```" in pages["docpkg.funcs"]

    # hidden modules aren't in any toctree
    orphan = "---\norphan: true\n---\n"
    assert pages["docpkg.star"].startswith(orphan)
    assert not pages["docpkg.models"].startswith(orphan)
    assert "docpkg.star" not in pages["docpkg"]

    docstring = "```{autodoc2-docstring} docpkg"
    assert f"{docstring}.models\n:parser: rst\n" in pages["docpkg.models"]
    assert f"{docstring}.funcs\n:allowtitles:\n" in pages["docpkg.funcs"]


def test_no_docstrings(tmp_path: Path):
    """
    Symbols are still listed in indexes if docstrings aren't shown.
    """
    pages = _build_pages(tmp_path, 'autodoc2_docstrings = "none"\n')
    assert (
        "* - {py:obj}`Model <docpkg.models.Model>`\n"
        "  - {py:mod}`models <docpkg.models>`\n  -\n"
    ) in pages["docpkg"]
    assert not any("autodoc2-docstring" in page for page in pages.values())


def _build_pages(root: Path, conf: str) -> dict[str, str]:
    """
    Build with settings added to `conf.py` and get the generated pages by module.
    """
    _write_files(root)
    with (root / "doc" / "conf.py").open("a") as f:
        f.write(conf)
    assert build_main(["-T", "-W", str(root / "doc"), str(root / "html")]) == 0
    return {
        path.stem: path.read_text()
        for path in (root / "doc" / "build" / "docpkg").glob("*.md")
    }


def _write_files(root: Path):
    for name, content in FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(content)
