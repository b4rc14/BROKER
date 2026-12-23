"""Tests del reparto del capital, con los ejemplos del README."""

from datetime import date, timedelta

import pytest

from broker.capital.allocation import (
    Sale,
    SaleCandidate,
    SleeveValue,
    Transition,
    after_transfer,
    available_transfer,
    choose_sales,
    plan_transition,
)

TODAY = date(2026, 12, 1)


def test_example_from_the_readme() -> None:
    # 10.000 en total con 3.000 en corto. Al pasar a 35/65, faltan 500 en corto.
    values = {"short": SleeveValue(1_000, 2_000), "long": SleeveValue(200, 6_800)}
    transition = plan_transition(values, 0.65, TODAY)
    assert transition is not None
    assert (transition.source, transition.destination) == ("long", "short")
    assert transition.remaining == pytest.approx(500)
    assert transition.deadline == TODAY + timedelta(days=14)

    # Primero, el efectivo libre; el resto queda pendiente.
    now = available_transfer(transition, values["long"].cash)
    assert now == 200
    pending = after_transfer(transition, now)
    assert pending is not None and pending.remaining == pytest.approx(300)
    # Se cierra una posición que libera más de lo que falta: solo se pasa lo que falta.
    assert available_transfer(pending, 900) == pytest.approx(300)
    assert after_transfer(pending, 300) is None


def test_nothing_to_move() -> None:
    values = {"short": SleeveValue(3_000, 0), "long": SleeveValue(0, 7_000)}
    assert plan_transition(values, 0.7, TODAY) is None


@pytest.mark.parametrize("share", [-0.1, 1.1, float("nan")])
def test_impossible_share(share: float) -> None:
    values = {"short": SleeveValue(1, 0), "long": SleeveValue(0, 0)}
    with pytest.raises(ValueError, match="entre 0 y 100"):
        plan_transition(values, share, TODAY)


def test_sales_start_with_the_worst_and_never_sell_too_much() -> None:
    candidates = [
        SaleCandidate(id=1, quantity=10, price=100, score=8, gain=0),
        SaleCandidate(id=2, quantity=2, price=100, score=5, gain=50),
        SaleCandidate(id=3, quantity=2, price=100, score=5, gain=-20),
    ]
    assert choose_sales(candidates, 550, cost_rate=0) == [Sale(3, 2), Sale(2, 2), Sale(1, 2)]
    # Con costes hace falta una acción más para llegar a la cantidad.
    assert choose_sales(candidates[:1], 300, cost_rate=0.001) == [Sale(1, 4)]
    assert choose_sales(candidates, 0.5, cost_rate=0) == []
    # Si no llega con todo, se vende todo.
    assert sum(sale.quantity for sale in choose_sales(candidates, 9_999, cost_rate=0)) == 14


def test_transition_ends_when_the_rest_is_negligible() -> None:
    assert after_transfer(Transition("short", 100, TODAY), 99.5) is None
