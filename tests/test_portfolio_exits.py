"""Tests de las reglas de venta."""

from datetime import date

import pandas as pd
import pytest

from broker.portfolio.exits import exit_reason, split_factor


@pytest.mark.parametrize(
    ("price", "sessions", "near_close", "expected"),
    [
        (100.0, 1, False, None),
        (95.0, 1, False, "stop"),
        (110.0, 1, False, "target"),
        (100.0, 5, False, None),  # último día, pero todavía no es el cierre
        (100.0, 5, True, "time"),
        (100.0, 6, False, "time"),  # el agente estuvo apagado y se pasó el plazo
        (90.0, 6, True, "stop"),
    ],
)
def test_exit_reason(price: float, sessions: int, near_close: bool, expected: str | None) -> None:
    reason = exit_reason(
        price=price,
        stop=95.0,
        target=110.0,
        sessions=sessions,
        max_sessions=5,
        near_close=near_close,
    )
    assert reason == expected


def test_split_factor() -> None:
    prices = pd.DataFrame({"close": [50.0]}, index=pd.DatetimeIndex(["2026-12-01"]))
    day = date(2026, 12, 1)
    assert split_factor(prices, day, 100.0) == 0.5
    assert split_factor(prices, day, 50.5) is None  # un dividendo
    assert split_factor(prices, date(2026, 12, 2), 100.0) is None  # día sin datos
