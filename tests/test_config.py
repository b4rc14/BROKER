"""Tests de la configuración y de las órdenes de la terminal."""

from pathlib import Path

import pytest

from broker import config as config_module
from broker.__main__ import main
from broker.config import ConfigError, load_config
from broker.scheduler.lock import AlreadyRunningError, single_agent


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Entorno mínimo, sin leer el `.env` real ni tocar el diario real."""
    monkeypatch.setattr(config_module, "load_dotenv", lambda: None)
    for name in ("RISK_PROFILE", "INITIAL_CAPITAL", "TRADING_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BROKER_MODE", "demo")
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'broker.db'}")


def test_defaults() -> None:
    config = load_config()
    assert (config.risk_profile, config.initial_capital) == ("moderate", 10_000.0)
    assert config.trading_enabled


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("BROKER_MODE", "real"),
        ("RISK_PROFILE", "yolo"),
        ("TRADING_ENABLED", "quizás"),
        ("INITIAL_CAPITAL", "-5"),
        ("INITIAL_CAPITAL", "nan"),
        ("INITIAL_CAPITAL", "mucho"),
    ],
)
def test_bad_values_are_rejected(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigError, match=name):
        load_config()


def test_stop_button_from_the_terminal(capsys: pytest.CaptureFixture[str]) -> None:
    main(["stop"])
    main(["status"])
    assert "botón de parada" in capsys.readouterr().out
    main(["resume"])
    main(["status"])
    main(["report"])
    assert "funcionando" in capsys.readouterr().out


def test_two_agents_cannot_share_an_account(tmp_path: Path) -> None:
    database = tmp_path / "broker.db"
    with single_agent(database):
        with pytest.raises(AlreadyRunningError), single_agent(database):
            pass
        with single_agent(tmp_path / "other.db"):
            pass  # otra cuenta no molesta
    with single_agent(database):
        pass  # al cerrar el primero se puede volver a abrir
