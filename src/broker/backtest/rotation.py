"""Backtest de carteras que se revisan cada cierto tiempo, a partes iguales."""

from collections.abc import Callable

import numpy as np
import pandas as pd

# Decide la cartera con lo que se sabe al cierre de un día.
Selector = Callable[[pd.Timestamp], list[str]]


def run_rotation(
    opens: pd.DataFrame,
    closes: pd.DataFrame,
    selector: Selector,
    *,
    positions: int,
    rebalance_days: int,
    offset: int = 0,
    cost_rate: float = 0.0015,
) -> pd.Series:
    """Valor de la cartera al cierre de cada día, empezando en 1.

    Se elige al cierre y se opera en la apertura siguiente. Cada activo recibe 1/`positions`
    del capital; si se eligen menos, el resto se queda en efectivo. `offset` desplaza el día
    de revisión. `cost_rate` es la comisión más el deslizamiento de cada orden (los mismos que
    en `BacktestConfig`). Se admiten fracciones de acción.
    """
    columns = {ticker: number for number, ticker in enumerate(closes.columns)}
    open_, close = opens.to_numpy(dtype=float), closes.to_numpy(dtype=float)
    # Último precio conocido: el valor de lo que hoy no cotiza.
    known = closes.ffill().to_numpy(dtype=float)
    has_price = ~np.isnan(close)
    # Última fila con precio de cada activo; -1 si no tiene ninguno.
    rows = np.arange(len(close))[:, None]
    last_row = np.where(has_price, rows, -1).max(axis=0)

    cash = 1.0
    shares = np.zeros(len(columns))
    chosen: list[str] | None = None
    equity: list[float] = []
    for row, day in enumerate(closes.index):
        # Lo que ha dejado de cotizar se cobra a su último precio.
        gone = (shares > 0) & (row > last_row)
        if gone.any():
            cash += float((shares[gone] * known[row, gone]).sum()) * (1 - cost_rate)
            shares[gone] = 0.0

        if chosen is not None:
            # Sin apertura hoy no se puede operar: esa posición se queda como está.
            tradable = ~np.isnan(open_[row])
            price = np.where(tradable, open_[row], known[row])
            values = np.where(shares > 0, shares * price, 0.0)
            total = cash + float(values.sum())
            target = np.where(tradable, 0.0, values)
            for ticker in chosen:
                if tradable[columns[ticker]]:
                    target[columns[ticker]] = total / positions
            costs = float(np.abs(target - values).sum()) * cost_rate
            cash = total - float(target.sum()) - costs
            shares = np.divide(target, price, out=np.zeros_like(target), where=target > 0)
            chosen = None

        held = shares > 0
        equity.append(cash + float((shares[held] * known[row, held]).sum()))
        if row % rebalance_days == offset % rebalance_days:
            chosen = selector(day)
    return pd.Series(equity, index=closes.index, name="equity")
