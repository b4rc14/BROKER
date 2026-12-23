"""Interfaz común de los brokers."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from broker.risk.manager import Order, RiskVerdict


class OrderRejectedError(Exception):
    """El broker no ha ejecutado la orden."""


@dataclass(frozen=True)
class Fill:
    """Orden ejecutada, con el precio y la comisión reales."""

    side: Literal["buy", "sell"]
    ticker: str
    quantity: int
    price: float
    commission: float
    at: datetime


class Broker(Protocol):
    """Cualquier broker: recibe órdenes aprobadas y devuelve su ejecución."""

    name: str
    commission_rate: float

    def execute(self, order: Order, verdict: RiskVerdict, at: datetime) -> Fill:
        """Ejecuta la orden. Lanza `OrderRejectedError` si no tiene el visto bueno de riesgo."""
        ...


def require_approval(order: Order, verdict: RiskVerdict) -> None:
    """Exige un PASS del gestor de riesgo y que sea de esta orden exacta.

    Todos los conectores tienen que llamarla: así nadie puede saltarse el gestor de
    riesgo, ni cambiar la cantidad de una orden después de que la haya aprobado.
    """
    if not verdict.passed:
        raise OrderRejectedError(f"Orden bloqueada por riesgo: {'; '.join(verdict.reasons)}")
    if verdict.fingerprint != order.fingerprint:
        raise OrderRejectedError("La orden no es la que aprobó el gestor de riesgo.")
