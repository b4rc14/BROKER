"""Foto de una de las dos partes del capital, para dimensionar y comprobar sus compras."""

from collections.abc import Mapping
from dataclasses import replace

from broker.capital.allocation import Sleeve, sleeve_of
from broker.risk.manager import AccountSnapshot


def sleeve_account(
    account: AccountSnapshot,
    strategies: Mapping[str, str],
    sleeve: Sleeve,
    *,
    cash: float,
    buys_today: int = 0,
) -> AccountSnapshot:
    """La parte `sleeve` de `account`. `strategies` dice qué estrategia abrió cada posición.

    Así los límites (peso, posiciones, riesgo) se aplican sobre el dinero de esa parte, que es
    más estricto que hacerlo sobre toda la cuenta.
    """
    tickers = [name for name in account.position_values if sleeve_of(strategies[name]) == sleeve]
    part = replace(
        account,
        cash=cash,
        position_values={name: account.position_values[name] for name in tickers},
        position_quantities={name: account.position_quantities[name] for name in tickers},
        buys_today=buys_today,
        fund=account.fund if sleeve == "short" else 0.0,  # el fondo es de corto plazo
    )
    # Las pérdidas que frenan las compras se miden en toda la cuenta: se escala el capital
    # anterior para que el porcentaje de pérdida salga igual que en ella.
    scale = part.equity / account.equity if account.equity > 0 else 0.0
    return replace(
        part,
        previous_day_equity=_scaled(account.previous_day_equity, scale),
        previous_week_equity=_scaled(account.previous_week_equity, scale),
    )


def _scaled(value: float | None, scale: float) -> float | None:
    return None if value is None else value * scale
