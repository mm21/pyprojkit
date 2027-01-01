(example-testcases)=
# Example testcases

With `tools.examples` and `tools.test` set, both of which are part of the recommended tools, the code and output of testcases can be shown in `README.md` and documentation pages. Since the code shown is the code tested, examples can't go stale unnoticed.

## Writing examples

Load the pytest plugin in the top-level `conftest.py`, e.g. `test/conftest.py`:

```python
pytest_plugins = ["pyprojkit.pytest"]
```

Then write each example as a testcase marked with `@mark.example`:

```python
from pytest import mark


@mark.example
def test_greeting():
    from pathlib import Path

    print("Hello!")
    Path("greeting.md").write_text("Hello, **world**!")
```

The body of the testcase is what's shown, without its signature and docstring, so put imports inside it. It runs in an empty temporary directory, both here and in normal test runs, so it can write files without affecting the project. Fixtures are set up from the original directory. Examples can be in a class, but can't be parametrized.

These comments, each on its own line, control which code is shown:

| Comment | Effect |
| --- | --- |
| `# example: off` | Hide the code which follows, until `# example: on` if any |
| `# example: on` | Show code again |
| `# example: part <name>` | Begin a part which can be shown separately, until the next part if any |

For example, to use a file from the project without showing where it comes from:

```python
@mark.example
def test_read_file(pytestconfig):
    # example: off
    import shutil

    shutil.copy(pytestconfig.rootpath / "assets/logo.svg", "logo.svg")
    # example: on
    from pathlib import Path

    print(len(Path("logo.svg").read_text()))
```

With the recommended formatters, the `format` task fails if there are variables which are never used, such as one assigned on the last line of an example. To keep one, use it in hidden code.

## Showing examples

Add these markers, each on its own line, to `README.md` or a documentation page, then run `doit examples`:

```markdown
<!-- pyprojkit-example-start test="test/test_examples.py::test_greeting" show="code text:greeting.md" -->
<!-- pyprojkit-example-end -->
```

- `test` is the testcase, as given to pytest
- `show` lists what to show, in order, separated by spaces. The default is `code stdout`
- `part` is the part of the code to show, instead of all of it
- `alt` is the alternative text of images, by default based on the file name
- `width` is the width of images, in pixels or percent, e.g. `300` or `50%`

| Item | Shows |
| --- | --- |
| `code` | The testcase's code |
| `stdout` | What it printed from Python, if anything |
| `text:<file>` | The content of a file it wrote, as a code block |
| `image:<file>` | An image it wrote, displayed as an image |

To set the language of a code block, add it in brackets, e.g. `stdout[json]` or `text[html]:page.tmpl`, with `plain` for no highlighting. By default, it's based on the extension for `text`, and is `plain` for `stdout`. An `.svg` file can be shown either way, or both: `show="text:logo.svg image:logo.svg"`.

A testcase can be shown in several places, e.g. to have other text between its code and output. It only runs once.

## Updating examples

The `examples` task runs the testcases which are referenced by markers, then updates `README.md`, the files it includes, and all `.md` files in the Sphinx source directory. Examples in `README.md` require `process_readme=True`. When a page with examples is [included](#included-files) in the README, it's updated there too.

Nothing is written if a testcase fails or is skipped, or if a marker is invalid, e.g. if it refers to a testcase, part or file which doesn't exist.

If formatting uses ruff, the code of examples is formatted as it is by the `format` task. Output is shown exactly as is: if it's Python code, `<!-- fmt: off -->` and `<!-- fmt: on -->` are added around it.

Images are written to `doc/_static/examples` if Sphinx is enabled, else `assets/examples`; set `ExamplesConfig.assets_dir` to use another directory. Commit them along with the pages. Files there which aren't used by any example are listed in a warning, but not removed.

`doit preflight --check` fails if anything generated from an example would change: its code, text, or images. Files are compared exactly, so an example's output must be the same each time and on each machine running the check. Rendered images such as `.png` files may depend on the version of the tool which renders them; if so, use the same version everywhere, or show an `.svg` file instead.

Sphinx only processes images with a `width` if MyST's `html_image` extension is enabled in `conf.py`:

```python
myst_enable_extensions = ["html_image"]
```
