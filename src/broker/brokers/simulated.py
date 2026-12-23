"""Broker simulado: ejecuta las órdenes al precio de mercado sin mover dinero real."""

from datetime import datetime

from broker.brokers.base import Fill, require_approval
from broker.risk.manager import Order, RiskVerdict


class SimulatedBroker:
    """Aplica comisión y deslizamiento estimados. Cumple `Broker`.

    No guarda el dinero ni las posiciones: de eso se encarga el diario.
    """

    name = "simulated"

    # Mismos costes que `BacktestConfig`, para poder comparar con el backtest.
    def __init__(self, commission_rate: float = 0.001, slippage_rate: float = 0.0005) -> None:
        self.commission_rate = commission_rate
        self._slippage_rate = slippage_rate

    def execute(self, order: Order, verdict: RiskVerdict, at: datetime) -> Fill:
        """Ejecuta la orden completa a un precio algo peor que el de referencia."""
        require_approval(order, verdict)
        # El deslizamiento siempre perjudica: se compra más caro y se vende más barato.
        direction = 1 if order.side == "buy" else -1
        price = order.price * (1 + direction * self._slippage_rate)
        return Fill(
            side=order.side,
            ticker=order.ticker,
            quantity=order.quantity,
            price=price,
            commission=order.quantity * price * self.commission_rate,
            at=at,
        )
