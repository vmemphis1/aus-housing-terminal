from __future__ import annotations

import io

import pytest

from aht.cli import main
from aht.data import Dataset, demo_dir, load


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """Never pick up a real ./private-data folder or $AHT_DATA_DIR while testing."""
    monkeypatch.delenv("AHT_DATA_DIR", raising=False)
    monkeypatch.chdir(tmp_path_factory.mktemp("cwd"))


@pytest.fixture(scope="session")
def demo() -> Dataset:
    return load(demo_dir())


@pytest.fixture
def run_cli():
    """Run the CLI in-process and return (exit code, output)."""

    def run(*argv: str, width: int = 120) -> tuple[int, str]:
        stream = io.StringIO()
        code = main(["--width", str(width), *argv], stream=stream)
        return code, stream.getvalue()

    return run
