from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import nox
import nox.registry
import pytest

from pyprojkit import ConfigError, NoxFactory, ProjectConfig
from pyprojkit.versions import DEFAULT_PATCH_VERSIONS


@pytest.fixture(autouse=True)
def clean_registry():
    nox.registry._REGISTRY.clear()
    yield
    nox.registry._REGISTRY.clear()


def test_test_session(project: Path):
    factory = NoxFactory()
    session = factory.create_test_session()

    registry = nox.registry.get()
    assert "test" in registry
    func = registry["test"]
    assert func.python == [
        DEFAULT_PATCH_VERSIONS[(3, 12)],
        DEFAULT_PATCH_VERSIONS[(3, 13)],
    ]
    assert session is not None

    # double registration guarded
    with pytest.raises(ConfigError, match="already created"):
        factory.create_test_session()


def test_options(project: Path):
    NoxFactory()
    assert nox.options.envdir == "__cache__/nox"
    assert nox.options.default_venv_backend == "uv"


def test_run_test_session(project: Path):
    """
    Dependencies are installed into the session's environment, using its interpreter,
    and arguments are passed to pytest.
    """
    calls: list[tuple[tuple[str, ...], dict[str, Any]]] = []

    def record(*args: str, **kwargs: Any):
        calls.append((args, kwargs))

    session = SimpleNamespace(
        python="3.13.1",
        posargs=["-k", "name"],
        virtualenv=SimpleNamespace(location="/venv"),
        run_install=record,
        run=record,
    )
    NoxFactory().create_test_session(group="ci")
    nox.registry.get()["test"](cast(nox.Session, session))

    assert calls == [
        (
            ("uv", "sync", "--group=ci", "--frozen", "--python=3.13.1"),
            {"env": {"UV_PROJECT_ENVIRONMENT": "/venv"}},
        ),
        (("pytest", "-k", "name"), {}),
    ]


def test_session_requires_pinned(project: Path, config: ProjectConfig):
    factory = NoxFactory(config=replace(config, pinned_python=None))
    with pytest.raises(ConfigError, match="requires pinned_python"):
        factory.create_test_session()
    assert "test" not in nox.registry.get()
