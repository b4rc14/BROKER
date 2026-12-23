"""Vigilancia de venta: cuándo hay que cerrar una posición."""

from datetime import date

import pandas as pd

# Un cierre pasado solo cambia si la fuente lo reajusta. Un dividendo lo mueve un poco; por
# encima de este cambio se considera un split (el más pequeño habitual, 5x4, lo mueve un 20 %).
SPLIT_THRESHOLD = 0.15


def exit_reason(
    *, price: float, stop: float, target: float, sessions: int, max_sessions: int, near_close: bool
) -> str | None:
    """Motivo para vender ahora, o None. Son las mismas reglas que en el backtest."""
    if price <= stop:
        return "stop"
    if price >= target:
        return "target"
    # El último día se vende cerca del cierre; si ya se ha pasado de plazo, cuanto antes.
    if sessions > max_sessions or (sessions == max_sessions and near_close):
        return "time"
    return None


def split_factor(prices: pd.DataFrame, day: date, known_close: float) -> float | None:
    """Precio nuevo / precio antiguo si ha habido un split desde `day`, o None si no.

    Sin esto, un split 2x1 parecería una caída del 50 % y haría saltar el stop.
    """
    timestamp = pd.Timestamp(day)
    if timestamp not in prices.index:
        return None
    factor = float(prices["close"].loc[timestamp]) / known_close
    return factor if abs(factor - 1) > SPLIT_THRESHOLD else None
