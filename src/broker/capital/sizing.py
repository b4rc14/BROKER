"""Tamaño de posición: cuántas acciones comprar en cada operación."""

import math


def shares_to_buy(
    *,
    equity: float,
    cash: float,
    price: float,
    stop: float,
    risk_per_trade: float,
    max_position_pct: float,
    commission_rate: float,
) -> int:
    """Acciones enteras a comprar: el menor de tres límites.

    - Riesgo: si salta el stop, se pierde como mucho `risk_per_trade` del capital.
    - Peso: la posición no supera `max_position_pct` del capital.
    - Efectivo: hay dinero suficiente para pagar las acciones y la comisión.

    `risk_per_trade` y `max_position_pct` son fracciones (0.01 = 1 %).
    """
    risk_per_share = price - stop
    if price <= 0 or risk_per_share <= 0:
        return 0
    by_risk = equity * risk_per_trade / risk_per_share
    by_weight = equity * max_position_pct / price
    by_cash = cash / (price * (1 + commission_rate))
    # Se redondea hacia abajo para no pasarse nunca de ningún límite.
    return max(0, math.floor(min(by_risk, by_weight, by_cash)))
