"""scripts/seed.py command line behaviour (no database)."""

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "seed.py"


@pytest.fixture(scope="module")
def seed_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("seed_script_cli", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def seed_calls(seed_module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    calls: list[bool] = []

    async def fake_seed() -> bool:
        calls.append(True)
        return True

    monkeypatch.setattr(seed_module, "seed", fake_seed)
    return calls


def _environment(seed_module: ModuleType, monkeypatch: pytest.MonkeyPatch, env: str) -> None:
    monkeypatch.setattr(seed_module, "get_settings", lambda: SimpleNamespace(environment=env))


def test_refuses_production_without_flag(
    seed_module: ModuleType,
    seed_calls: list[bool],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _environment(seed_module, monkeypatch, "production")
    assert seed_module.main([]) == 2
    assert seed_calls == []
    captured = capsys.readouterr()
    assert "refusing" in captured.err
    assert "--allow-production" in captured.err
    assert captured.out == ""


def test_production_allowed_with_flag(
    seed_module: ModuleType,
    seed_calls: list[bool],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _environment(seed_module, monkeypatch, "production")
    assert seed_module.main(["--allow-production"]) == 0
    assert seed_calls == [True]
    assert "created" in capsys.readouterr().out


@pytest.mark.parametrize("env", ["local", "test"])
def test_runs_outside_production(
    seed_module: ModuleType,
    seed_calls: list[bool],
    monkeypatch: pytest.MonkeyPatch,
    env: str,
) -> None:
    _environment(seed_module, monkeypatch, env)
    assert seed_module.main([]) == 0
    assert seed_calls == [True]


def test_unknown_argument_exits_non_zero(seed_module: ModuleType, seed_calls: list[bool]) -> None:
    with pytest.raises(SystemExit) as info:
        seed_module.main(["--nope"])
    assert info.value.code != 0
    assert seed_calls == []
