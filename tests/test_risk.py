"""Tests del gestor de riesgo: cada límite bloquea por su motivo."""

from dataclasses import replace

import pytest

from broker.risk.manager import AccountSnapshot, Order, RiskManager
from broker.risk.profiles import PROFILES

MANAGER = RiskManager(PROFILES["moderate"], commission_rate=0.001)
ACCOUNT = AccountSnapshot(cash=10_000.0)
# 9 acciones a 100 $ con stop en 95 $: 9 % de peso y 0,45 % de riesgo. Cumple todo.
BUY = Order("buy", "AAA", 9, 100.0, stop=95.0, target=110.0)


def _reasons(order: Order, account: AccountSnapshot = ACCOUNT) -> str:
    verdict = MANAGER.check(order, account)
    assert verdict.passed == (not verdict.reasons)
    return "; ".join(verdict.reasons)


def test_valid_buy_passes_with_its_fingerprint() -> None:
    verdict = MANAGER.check(BUY, ACCOUNT)
    assert verdict.passed
    assert str(verdict) == "PASS"
    assert verdict.fingerprint == BUY.fingerprint


def test_fingerprint_changes_with_any_field() -> None:
    assert BUY.fingerprint == replace(BUY).fingerprint
    assert BUY.fingerprint != replace(BUY, quantity=10).fingerprint
    assert BUY.fingerprint != replace(BUY, stop=94.0).fingerprint


@pytest.mark.parametrize(
    ("order", "expected"),
    [
        (replace(BUY, stop=None), "stop-loss obligatorio"),
        (replace(BUY, stop=100.0), "stop-loss obligatorio"),
        (replace(BUY, stop=float("nan")), "stop-loss obligatorio"),
        (replace(BUY, target=99.0), "objetivo"),
        (replace(BUY, target=float("nan")), "objetivo"),
        (replace(BUY, quantity=0), "cantidad"),
        (replace(BUY, quantity=-5), "cantidad"),
        (replace(BUY, price=float("nan")), "precio no válido"),
        (replace(BUY, price=float("inf")), "precio no válido"),
        (replace(BUY, ticker=""), "falta el activo"),
        (replace(BUY, quantity=11), "peso del activo"),
        (replace(BUY, stop=80.0), "riesgo de la operación"),
        (replace(BUY, quantity=1, stop=80.0), "distancia al stop"),
    ],
)
def test_bad_buys_are_blocked(order: Order, expected: str) -> None:
    assert expected in _reasons(order)


def test_not_enough_cash() -> None:
    account = AccountSnapshot(cash=900.0, position_values={"BBB": 9_100.0})
    # Las acciones cuestan 900 $ exactos, pero falta la comisión.
    assert "efectivo insuficiente" in _reasons(BUY, account)


def test_exposure_limit() -> None:
    account = AccountSnapshot(cash=1_500.0, position_values={"BBB": 8_500.0})
    assert "exposición total" in _reasons(BUY, account)


def test_position_already_open_and_max_positions() -> None:
    assert "ya hay una posición" in _reasons(BUY, replace(ACCOUNT, position_values={"AAA": 100.0}))
    full = replace(ACCOUNT, position_values={f"T{i}": 100.0 for i in range(10)})
    assert "posiciones abiertas" in _reasons(BUY, full)


def test_max_buys_per_day() -> None:
    assert "compras al día" in _reasons(BUY, replace(ACCOUNT, buys_today=4))


def test_loss_limits_and_stop_button_halt_buys() -> None:
    # Capital actual de 10.000 $: 2 % menos que ayer y 5 % menos que la semana pasada.
    assert "pérdida diaria" in _reasons(BUY, replace(ACCOUNT, previous_day_equity=10_204.1))
    assert "pérdida semanal" in _reasons(BUY, replace(ACCOUNT, previous_week_equity=10_526.4))
    assert "botón de parada" in _reasons(BUY, replace(ACCOUNT, stopped=True))
    assert _reasons(BUY, replace(ACCOUNT, previous_day_equity=10_100.0)) == ""


def test_sell_works_even_when_buying_is_halted() -> None:
    account = AccountSnapshot(
        cash=0.0,
        position_values={"AAA": 900.0},
        position_quantities={"AAA": 9},
        previous_day_equity=10_000.0,
        stopped=True,
    )
    assert _reasons(Order("sell", "AAA", 9, 100.0), account) == ""
    assert "sin ventas en corto" in _reasons(Order("sell", "AAA", 10, 100.0), account)
    assert "sin ventas en corto" in _reasons(Order("sell", "BBB", 1, 100.0), account)


def test_profiles_get_riskier_and_cannot_break_hard_limits() -> None:
    low, mid, high = (PROFILES[name] for name in ("conservative", "moderate", "aggressive"))
    assert low.risk_per_trade < mid.risk_per_trade < high.risk_per_trade
    assert low.min_score > mid.min_score > high.min_score
    with pytest.raises(ValueError, match="tope duro"):
        replace(high, max_exposure_pct=1.5)
