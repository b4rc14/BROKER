"""Fondo del S&P 500 donde está el dinero que no se usa para comprar acciones.

Aquí solo están los cálculos. Las compras y ventas las hace el agente y las guarda el diario.
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass, replace

from broker.risk.manager import AccountSnapshot


@dataclass(frozen=True)
class FundRules:
    """Reparto del dinero de corto plazo entre las estrategias, el efectivo y el fondo.

    Los valores por defecto son los que se probaron en `backtest/run_cash_fund.py`.
    """

    enabled: bool = True  # False: se vende lo que haya y el dinero queda en efectivo
    strategy_share: float = 0.30  # parte con la que trabajan las estrategias
    min_cash: float = 0.10  # parte que se queda siempre en efectivo
    band: float = 0.02  # diferencias menores no se ajustan: no compensan la comisión


@dataclass(frozen=True)
class FundOrder:
    """Compra o venta de participaciones ya hecha."""

    side: str
    quantity: int
    price: float
    commission: float


@dataclass(frozen=True)
class FundHolding:
    """Participaciones que quedan, lo que costaron y lo ganado con las ya vendidas."""

    quantity: int = 0
    cost: float = 0.0
    realized: float = 0.0


def holding(orders: Iterable[FundOrder]) -> FundHolding:
    """Situación tras todas las órdenes. Se vende primero lo más antiguo, como pide Hacienda."""
    lots: list[tuple[int, float]] = []  # (participaciones, coste de cada una con comisión)
    realized = 0.0
    for order in orders:
        if order.side == "buy":
            lots.append((order.quantity, order.price + order.commission / order.quantity))
            continue
        realized += order.quantity * order.price - order.commission
        left = order.quantity
        while left > 0:
            if not lots:
                raise ValueError("Se han vendido más participaciones de las que había.")
            quantity, cost = lots.pop(0)
            used = min(quantity, left)
            realized -= used * cost
            left -= used
            if quantity > used:
                lots.insert(0, (quantity - used, cost))
    return FundHolding(
        quantity=sum(quantity for quantity, _ in lots),
        cost=sum(quantity * cost for quantity, cost in lots),
        realized=realized,
    )


def buying_account(account: AccountSnapshot, share: float, cost_rate: float) -> AccountSnapshot:
    """Cuenta de corto plazo tal y como la ve quien va a comprar acciones.

    El dinero del fondo cuenta como efectivo, porque se vende si hace falta. `share` limita la
    parte del capital con la que se trabaja: los límites de riesgo se calculan sobre ella.
    """
    if account.fund == 0 and share >= 1:
        return account
    available = account.cash + account.fund * (1 - cost_rate)
    budget = account.equity * share
    result = replace(account, cash=max(0.0, min(available, budget - account.invested)), fund=0.0)
    # Las pérdidas que frenan las compras se siguen midiendo sobre toda la cuenta.
    scale = result.equity / account.equity if account.equity > 0 else 0.0
    day, week = account.previous_day_equity, account.previous_week_equity
    return replace(
        result,
        previous_day_equity=None if day is None else day * scale,
        previous_week_equity=None if week is None else week * scale,
    )


def shares_to_raise(missing: float, price: float, cost_rate: float, held: int) -> int:
    """Participaciones que hay que vender para obtener `missing`."""
    if missing <= 0:
        return 0
    return min(held, math.ceil(missing / (price * (1 - cost_rate))))


def adjustment(
    rules: FundRules, account: AccountSnapshot, price: float, held: int, cost_rate: float
) -> int:
    """Participaciones que comprar (positivo) o vender (negativo) para cumplir las reglas."""
    if not rules.enabled:
        return -held
    excess = account.cash - rules.min_cash * account.equity
    if excess > rules.band * account.equity:
        return math.floor(excess / (price * (1 + cost_rate)))
    if excess < -rules.band * account.equity:
        return -shares_to_raise(-excess, price, cost_rate, held)
    return 0
