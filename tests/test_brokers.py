"""Tests del broker simulado."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from broker.brokers.base import OrderRejectedError
from broker.brokers.simulated import SimulatedBroker
from broker.risk.manager import Order, RiskVerdict

NOW = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
BUY = Order("buy", "AAA", 10, 100.0, stop=95.0)


def _pass(order: Order) -> RiskVerdict:
    return RiskVerdict(order.fingerprint, ())


def test_costs_always_hurt() -> None:
    broker = SimulatedBroker(commission_rate=0.001, slippage_rate=0.01)
    buy = broker.execute(BUY, _pass(BUY), NOW)
    assert buy.price == pytest.approx(101.0)
    assert buy.commission == pytest.approx(1.01)
    order = Order("sell", "AAA", 10, 100.0)
    assert broker.execute(order, _pass(order), NOW).price == pytest.approx(99.0)


def test_blocked_or_modified_orders_are_rejected() -> None:
    broker = SimulatedBroker()
    with pytest.raises(OrderRejectedError, match="bloqueada"):
        broker.execute(BUY, RiskVerdict(BUY.fingerprint, ("motivo",)), NOW)
    with pytest.raises(OrderRejectedError, match="no es la que aprobó"):
        broker.execute(replace(BUY, quantity=1000), _pass(BUY), NOW)
