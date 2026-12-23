"""Rotación por momentum: tener siempre las acciones que más han subido.

Todavía es solo un experimento de backtest: el agente no la usa. No cumple la interfaz
`Strategy` porque no compra con un stop y un objetivo, sino que cada mes decide la cartera entera.
"""

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class MomentumParams:
    """Reglas fijadas ANTES de ver ningún resultado, con los valores habituales en los estudios."""

    lookback_days: int = 252  # se mide la subida de los últimos 12 meses...
    skip_days: int = 21  # ...sin contar el último, que tiende a corregirse
    positions: int = 20
    rebalance_days: int = 21  # se revisa una vez al mes


def momentum(closes: pd.DataFrame, params: MomentumParams) -> pd.DataFrame:
    """Subida de cada activo entre hace `lookback_days` y hace `skip_days` sesiones."""
    return closes.shift(params.skip_days) / closes.shift(params.lookback_days) - 1


def select(scores: pd.Series, eligible: pd.Series, positions: int) -> list[str]:
    """Los `positions` activos con más momentum entre los que se pueden comprar ese día."""
    # El orden alfabético previo hace que un empate se resuelva siempre igual.
    candidates = scores[eligible].dropna().sort_index()
    return list(candidates.sort_values(ascending=False, kind="stable").index[:positions])
