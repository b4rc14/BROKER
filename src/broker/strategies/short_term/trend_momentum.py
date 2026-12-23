"""Momentum acción por acción: comprar lo que lleva un año subiendo.

Es la versión que usa el agente. `momentum.py` es el experimento anterior, que elegía cada mes las
20 mejores de todo el índice; aquí cada acción se mira por separado, con su stop y su objetivo.
"""

from dataclasses import dataclass

import pandas as pd

from broker.signals.indicators import atr, sma


@dataclass(frozen=True)
class TrendMomentumParams:
    """Reglas fijadas ANTES de ver ningún resultado, con valores redondos y sin optimizar."""

    lookback_days: int = 252  # se mide la subida de los últimos 12 meses...
    skip_days: int = 21  # ...sin contar el último, que tiende a corregirse
    min_rise: float = 0.20  # subida mínima para comprar
    trend_window: int = 200  # y el precio, por encima de su media de fondo
    atr_window: int = 14
    stop_atr: float = 3.0
    target_atr: float = 6.0
    max_holding_days: int = 42  # unos dos meses


class TrendMomentumStrategy:
    """Compra a principio de mes si la acción sube con fuerza desde hace un año."""

    name: str = "momentum"

    def __init__(self, params: TrendMomentumParams | None = None) -> None:
        self.params = params or TrendMomentumParams()
        self.max_holding_days = self.params.max_holding_days

    def signals(self, prices: pd.DataFrame) -> pd.DataFrame:
        """Calcula las señales de compra, el stop y el objetivo de cada día."""
        p = self.params
        close = prices["close"]
        day_atr = atr(prices, p.atr_window)
        rise = close.shift(p.skip_days) / close.shift(p.lookback_days) - 1
        # Solo se mira la primera sesión de cada mes: la tendencia de un año cambia despacio.
        month = pd.Series(pd.DatetimeIndex(prices.index).to_period("M"), index=prices.index)
        first_session = month.ne(month.shift(1)) & month.shift(1).notna()
        entry = first_session & (rise >= p.min_rise) & (close > sma(close, p.trend_window))

        result = pd.DataFrame(index=prices.index)
        result["entry"] = entry
        result["stop"] = (close - p.stop_atr * day_atr).where(entry)
        result["target"] = (close + p.target_atr * day_atr).where(entry)
        return result
