"""Shared fixtures for graphLM tests."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _isolated_user_config(tmp_path_factory):
    """No test sees the developer's graphlm config file or exported settings.

    With the ``typesafe`` extra installed, a real key would send test data to a
    live API. ``patch.dict`` rather than ``monkeypatch``: ``load_dotenv`` writes
    straight into ``os.environ``, and only a full restore undoes that.
    """
    with patch.dict(os.environ):
        for name in list(os.environ):
            if name.upper().startswith(("GRAPHLM_", "TYPESAFE_")):
                del os.environ[name]
        os.environ["XDG_CONFIG_HOME"] = str(tmp_path_factory.getbasetemp() / "no-user-config")
        yield


@pytest.fixture(scope="session")
def small_project() -> Path:
    """Path to the small test fixture project."""
    return FIXTURES_DIR / "small_project"


@pytest.fixture(scope="session")
def medium_project() -> Path:
    """Path to the medium test fixture project."""
    return FIXTURES_DIR / "medium_project"


@pytest.fixture(scope="session")
def large_project() -> Path:
    """Path to the large test fixture project."""
    return FIXTURES_DIR / "large_project"


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    """Path to the fixtures directory."""
    return FIXTURES_DIR


@pytest.fixture(scope="session")
def ts_project() -> Path:
    """Path to the TypeScript fixture project (JS/TS pack)."""
    return FIXTURES_DIR / "ts_project"


@pytest.fixture(scope="session")
def java_project() -> Path:
    """Path to the Java fixture project (Java pack)."""
    return FIXTURES_DIR / "java_project"


@pytest.fixture(scope="session")
def rust_project() -> Path:
    """Path to the Rust fixture project (Rust pack)."""
    return FIXTURES_DIR / "rust_project"


@pytest.fixture(scope="session")
def csharp_project() -> Path:
    """Path to the C# fixture project (C# pack)."""
    return FIXTURES_DIR / "csharp_project"


@pytest.fixture(scope="session")
def cpp_project() -> Path:
    """Path to the C/C++ fixture project (C/C++ pack)."""
    return FIXTURES_DIR / "cpp_project"


@pytest.fixture(scope="session")
def go_project() -> Path:
    """Path to the Go fixture project (Go pack)."""
    return FIXTURES_DIR / "go_project"


@pytest.fixture(scope="session")
def php_project() -> Path:
    """Path to the PHP fixture project (PHP pack)."""
    return FIXTURES_DIR / "php_project"


@pytest.fixture(scope="session")
def ignore_project() -> Path:
    """Path to the ``.graphlmignore`` fixture project (#38)."""
    return FIXTURES_DIR / "ignore_project"
