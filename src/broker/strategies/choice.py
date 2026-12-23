"""Qué estrategia puede comprar cada acción: la que elija el agente o la que diga el usuario."""

from broker.capital.allocation import LONG_TERM
from broker.strategies.short_term.breakout import BreakoutStrategy
from broker.strategies.short_term.trend_momentum import TrendMomentumStrategy

AUTO = "auto"  # el agente mira todas y elige
NONE = "none"  # el agente no compra esta acción
STRATEGIES: tuple[str, ...] = (BreakoutStrategy.name, TrendMomentumStrategy.name, LONG_TERM)
CHOICES: tuple[str, ...] = (AUTO, *STRATEGIES, NONE)


def allows(choice: str, strategy: str) -> bool:
    """Indica si, con esa elección, la estrategia puede comprar la acción."""
    return choice in (AUTO, strategy)
