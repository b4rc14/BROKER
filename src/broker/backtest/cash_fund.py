"""Dónde se guarda el dinero que no está en acciones: en efectivo o en un fondo cotizado."""

import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

from broker.signals.indicators import sma


@dataclass(frozen=True)
class CashFund:
    """Reglas del dinero parado.

    Se deja un mínimo en efectivo y el resto va a un fondo. Si hace falta dinero para comprar
    acciones, o el efectivo baja del mínimo, se vende la parte necesaria del fondo.
    """

    prices: Mapping[str, pd.DataFrame]  # precios (open y close) de cada fondo
    choice: pd.Series  # nombre del fondo que toca según el cierre de cada día
    min_cash: float = 0.10  # parte del capital en efectivo: un hueco de los diez de la cartera
    # Solo se ajusta si la diferencia supera esta parte del capital, para no pagar comisiones a
    # diario por importes pequeños.
    band: float = 0.02


class FundAccount:
    """Lleva las participaciones del fondo durante una simulación."""

    def __init__(self, rules: CashFund, dates: pd.DatetimeIndex, cost_rate: float) -> None:
        self._rules = rules
        self._cost = cost_rate
        self._open = {
            name: frame["open"].reindex(dates).ffill().to_numpy(dtype=float)
            for name, frame in rules.prices.items()
        }
        self._close = {
            name: frame["close"].reindex(dates).ffill().to_numpy(dtype=float)
            for name, frame in rules.prices.items()
        }
        # Lo que se decide con un cierre se hace en la apertura siguiente.
        choice = rules.choice.reindex(dates).ffill().shift(1)
        self._choice = [name if isinstance(name, str) else None for name in choice]
        self._name: str | None = None
        self._units = 0.0

    def available(self, row: int) -> float:
        """Efectivo que se obtendría al vender todo el fondo en la apertura."""
        if self._name is None:
            return 0.0
        return self._units * float(self._open[self._name][row]) * (1 - self._cost)

    def value(self, row: int) -> float:
        """Valor del fondo al cierre."""
        return 0.0 if self._name is None else self._units * float(self._close[self._name][row])

    def rebalance(self, row: int, cash: float, equity: float) -> float:
        """Ajusta el fondo en la apertura, tras las compras de acciones. Devuelve el efectivo.

        `cash` puede llegar negativo si se han comprado acciones con dinero del fondo.
        """
        wanted = self._choice[row]
        if wanted != self._name:
            cash += self.available(row)
            self._name, self._units = None, 0.0
            if wanted is not None and not math.isnan(self._open[wanted][row]):
                self._name = wanted
        if self._name is None:
            return cash
        price = float(self._open[self._name][row])
        excess = cash - self._rules.min_cash * equity
        if excess > self._rules.band * equity:
            self._units += excess * (1 - self._cost) / price
            cash -= excess
        elif cash < 0 or excess < -self._rules.band * equity:
            sold = min(self._units, -excess / (price * (1 - self._cost)))
            self._units -= sold
            cash += sold * price * (1 - self._cost)
        return cash


def monthly_uptrend(index_close: pd.Series, window: int = 200) -> pd.Series:
    """True si el último mes completo cerró con el índice sobre su media.

    Se mira solo a cierre de mes: a diario, el precio cruza la media muchas veces y cada cambio
    cuesta comisiones. Los días sin media suficiente cuentan como tendencia alcista.
    """
    average = sma(index_close, window)
    above = (index_close > average) | average.isna()
    months = pd.Series(pd.DatetimeIndex(index_close.index).to_period("M"), index=index_close.index)
    # El último día de los datos no cierra mes: no se sabe todavía si habrá más sesiones.
    month_end = months.ne(months.shift(-1)) & months.shift(-1).notna()
    signal = above.astype(float).where(month_end).ffill().fillna(1.0)
    return pd.Series(np.asarray(signal) == 1.0, index=index_close.index)
