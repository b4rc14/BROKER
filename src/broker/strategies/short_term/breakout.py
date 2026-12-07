"""Estrategia de corto plazo: ruptura del máximo de los últimos días."""

from dataclasses import dataclass

import pandas as pd

from broker.signals.indicators import atr, relative_volume, rolling_high, rsi, sma


@dataclass(frozen=True)
class BreakoutParams:
    """Parámetros de la estrategia (más adelante se podrán cambiar desde el panel)."""

    breakout_window: int = 20
    trend_window: int = 50
    rsi_window: int = 14
    max_rsi: float = 80.0
    volume_window: int = 20
    min_relative_volume: float = 1.5
    atr_window: int = 14
    stop_atr: float = 2.0
    target_atr: float = 4.0
    max_holding_days: int = 15


class BreakoutStrategy:
    """Compra cuando el cierre supera el máximo reciente con tendencia y volumen a favor."""

    name: str = "breakout"

    def __init__(self, params: BreakoutParams | None = None) -> None:
        self.params = params or BreakoutParams()
        self.max_holding_days = self.params.max_holding_days

    def signals(self, prices: pd.DataFrame) -> pd.DataFrame:
        """Calcula las señales de compra, el stop y el objetivo de cada día."""
        p = self.params
        close = prices["close"]
        day_atr = atr(prices, p.atr_window)
        breakout = close > rolling_high(close, p.breakout_window)
        uptrend = close > sma(close, p.trend_window)
        not_overbought = rsi(close, p.rsi_window) < p.max_rsi
        strong_volume = relative_volume(prices["volume"], p.volume_window) >= p.min_relative_volume
        entry = breakout & uptrend & not_overbought & strong_volume

        result = pd.DataFrame(index=prices.index)
        result["entry"] = entry
        result["stop"] = (close - p.stop_atr * day_atr).where(entry)
        result["target"] = (close + p.target_atr * day_atr).where(entry)
        return result
