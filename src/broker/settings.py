"""Ajustes que se pueden cambiar con el agente en marcha, desde el panel.

Los valores iniciales salen del `.env`. En cuanto se guardan desde el panel, mandan los del
diario, y el agente los aplica en su siguiente ciclo sin reiniciarse.
"""

import json
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime

from broker.capital.fund import FundRules
from broker.config import Config
from broker.journal.store import Journal
from broker.risk.profiles import PROFILES
from broker.strategies.short_term.breakout import BreakoutParams

_STATE_KEY = "settings"

# Valores admitidos de cada parámetro (mínimo, máximo). Evitan errores al teclear, como un
# stop a 200 ATR. Los topes duros de riesgo están en `risk/profiles.py` y no se tocan aquí.
BREAKOUT_LIMITS: dict[str, tuple[float, float]] = {
    "breakout_window": (5, 250),
    "trend_window": (5, 250),
    "rsi_window": (2, 50),
    "max_rsi": (50, 100),
    "volume_window": (5, 100),
    "min_relative_volume": (0, 10),
    "atr_window": (2, 50),
    "stop_atr": (0.5, 10),
    "target_atr": (0.5, 20),
    "max_holding_days": (1, 60),
}


class SettingsError(ValueError):
    """Un ajuste tiene un valor no permitido."""


@dataclass(frozen=True)
class AgentSettings:
    """Ajustes del agente. Se validan al crearlos, vengan de donde vengan."""

    risk_profile: str = "moderate"
    trading_enabled: bool = True  # False: solo registra lo que habría hecho
    breakout_enabled: bool = True  # False: la estrategia no busca compras nuevas
    breakout: BreakoutParams = field(default_factory=BreakoutParams)
    momentum_enabled: bool = True
    long_term_enabled: bool = True  # False: largo plazo no compra, pero sigue vendiendo
    long_share_pct: int = 0  # parte del capital para largo plazo; el resto es de corto
    transition_days: int = 14  # plazo para pasar el dinero de una parte a la otra
    fund_enabled: bool = True  # el dinero que no se usa va a un fondo del S&P 500
    strategy_share_pct: int = 30  # con el fondo: parte con la que trabajan las estrategias
    min_cash_pct: int = 10  # con el fondo: parte que se queda en efectivo

    def __post_init__(self) -> None:
        if self.risk_profile not in PROFILES:
            raise SettingsError(f"Perfil de riesgo desconocido: {self.risk_profile}")
        if not 0 <= self.long_share_pct <= 100:
            raise SettingsError("El reparto tiene que estar entre 0 y 100 %.")
        if not 1 <= self.transition_days <= 90:
            raise SettingsError("La transición tiene que durar entre 1 y 90 días.")
        if not 1 <= self.strategy_share_pct <= 100:
            raise SettingsError("El dinero para las estrategias tiene que estar entre 1 y 100 %.")
        if not 0 <= self.min_cash_pct <= 100:
            raise SettingsError("El efectivo mínimo tiene que estar entre 0 y 100 %.")
        for item in fields(BreakoutParams):
            value = getattr(self.breakout, item.name)
            low, high = BREAKOUT_LIMITS[item.name]
            # Escrito así para que un NaN tampoco pase.
            if not low <= value <= high:
                raise SettingsError(f"{item.name} tiene que estar entre {low:g} y {high:g}.")

    @property
    def fund(self) -> FundRules:
        """Reglas del fondo con el formato que usa el agente."""
        return FundRules(self.fund_enabled, self.strategy_share_pct / 100, self.min_cash_pct / 100)

    def as_config(self) -> dict[str, object]:
        """Un nombre y un valor por ajuste, para el historial de cambios del diario."""
        flat = asdict(self)
        params = flat.pop("breakout")
        return flat | {f"breakout.{name}": value for name, value in params.items()}


def load_settings(journal: Journal, config: Config) -> AgentSettings:
    """Ajustes guardados desde el panel o, si no hay, los del `.env`."""
    saved = journal.get_state(_STATE_KEY)
    if saved is None:
        return AgentSettings(
            risk_profile=config.risk_profile, trading_enabled=config.trading_enabled
        )
    data = json.loads(saved)
    return AgentSettings(**{**data, "breakout": BreakoutParams(**data["breakout"])})


def save_settings(journal: Journal, settings: AgentSettings, at: datetime) -> list[str]:
    """Guarda los ajustes y apunta en el diario los que han cambiado."""
    journal.set_state(_STATE_KEY, json.dumps(asdict(settings)))
    return journal.record_config(settings.as_config(), at)
