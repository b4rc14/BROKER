"""Tests del tamaño de posición: en cada uno manda un límite distinto."""

import pytest

from broker.capital.sizing import shares_to_buy


@pytest.mark.parametrize(
    ("cash", "stop", "max_position_pct", "expected"),
    [
        (10_000.0, 95.0, 1.0, 20),  # riesgo: 100 $ de pérdida máxima / 5 $ por acción
        (10_000.0, 95.0, 0.10, 10),  # peso: 1.000 $ / 100 $
        (550.0, 95.0, 1.0, 5),  # efectivo: 550 $ / 100 $, redondeado hacia abajo
        (0.0, 95.0, 1.0, 0),
        (10_000.0, 100.0, 1.0, 0),  # stop igual al precio: no se puede medir el riesgo
        (10_000.0, 105.0, 1.0, 0),
    ],
)
def test_smallest_limit_wins(
    cash: float, stop: float, max_position_pct: float, expected: int
) -> None:
    shares = shares_to_buy(
        equity=10_000.0,
        cash=cash,
        price=100.0,
        stop=stop,
        risk_per_trade=0.01,
        max_position_pct=max_position_pct,
        commission_rate=0.0,
    )
    assert shares == expected


def test_commission_is_reserved() -> None:
    """Con 1.000 $ no se pueden pagar 10 acciones de 100 $ más la comisión."""
    shares = shares_to_buy(
        equity=10_000.0,
        cash=1_000.0,
        price=100.0,
        stop=99.0,
        risk_per_trade=0.02,
        max_position_pct=1.0,
        commission_rate=0.001,
    )
    assert shares == 9
