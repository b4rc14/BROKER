"""Vigilancia de venta: cuándo hay que cerrar una posición."""

import math
from datetime import date

import pandas as pd

from broker.risk.profiles import RiskProfile

# Un cierre pasado solo cambia si la fuente lo reajusta. Un dividendo lo mueve un poco; por
# encima de este cambio se considera un split (el más pequeño habitual, 5x4, lo mueve un 20 %).
SPLIT_THRESHOLD = 0.15


def exit_reason(
    *,
    price: float,
    stop: float,
    target: float,
    sessions: int,
    max_sessions: int | None,
    near_close: bool,
) -> str | None:
    """Motivo para vender ahora, o None. Son las mismas reglas que en el backtest.

    `max_sessions` es None si no hay plazo máximo.
    """
    if price <= stop:
        return "stop"
    if price >= target:
        return "target"
    if max_sessions is None:
        return None
    # El último día se vende cerca del cierre; si ya se ha pasado de plazo, cuanto antes.
    if sessions > max_sessions or (sessions == max_sessions and near_close):
        return "time"
    return None


def lowest_stop(
    *, entry_price: float, quantity: int, stop: float, equity: float, profile: RiskProfile
) -> float:
    """Stop más bajo que se puede poner a mano sin saltarse los límites de riesgo del perfil.

    Son los mismos dos límites que en la compra. Si el stop actual ya está por debajo (porque la
    cuenta ha bajado o el perfil es otro), se puede dejar como está, pero no alejarlo más.
    """
    by_risk = entry_price - profile.risk_per_trade * equity / quantity
    by_distance = entry_price * (1 - profile.max_stop_distance_pct)
    return min(stop, max(by_risk, by_distance))


def levels_error(*, stop: float, target: float, price: float, lowest: float) -> str | None:
    """Motivo por el que no se aceptan un stop y un objetivo puestos a mano, o None si valen."""
    if not (math.isfinite(stop) and math.isfinite(target)):
        return "El stop y el objetivo tienen que ser números."
    now, minimum = (f"{value:.2f} $".replace(".", ",") for value in (price, lowest))
    if stop >= price:
        return f"El stop tiene que estar por debajo del precio actual ({now})."
    if target <= price:
        return f"El objetivo tiene que estar por encima del precio actual ({now})."
    # Un céntimo de margen: el panel trabaja con precios redondeados.
    if stop < lowest - 0.01:
        return f"Con tu perfil de riesgo, el stop no puede bajar de {minimum}."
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
