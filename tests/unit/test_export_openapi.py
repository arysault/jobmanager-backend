import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "export_openapi.py"


@pytest.fixture(scope="module")
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("export_openapi", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_writes_deterministic_file(script: ModuleType, tmp_path: Path) -> None:
    out = tmp_path / "openapi.json"
    assert script.main(["--output", str(out)]) == 0
    first = out.read_bytes()
    assert script.main(["--output", str(out)]) == 0
    assert out.read_bytes() == first
    assert first.endswith(b"\n")
    assert b"\r\n" not in first
    paths = json.loads(first)["paths"]
    assert {"/health/live", "/health/ready"} <= set(paths)
    assert "/api/v1/health" not in paths


def test_check_passes_when_fresh(script: ModuleType, tmp_path: Path) -> None:
    out = tmp_path / "openapi.json"
    script.main(["--output", str(out)])
    assert script.main(["--check", "--output", str(out)]) == 0


def test_check_fails_when_stale(
    script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "openapi.json"
    out.write_text("{}\n")
    assert script.main(["--check", "--output", str(out)]) == 1
    assert "stale" in capsys.readouterr().err


def test_check_fails_when_missing(script: ModuleType, tmp_path: Path) -> None:
    assert script.main(["--check", "--output", str(tmp_path / "nope.json")]) == 1
