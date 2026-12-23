"""Órdenes de compra que pone una persona desde el panel: «compra 3 META si baja a 650 $»."""

from broker.capital.sizing import position_size
from broker.risk.manager import AccountSnapshot, Order, RiskManager

# Nombre con el que quedan en el diario, para no mezclarlas con los resultados del agente.
MANUAL = "manual"
# Cada orden activa pide una cotización por ciclo: con muchas, Yahoo podría cortar el acceso.
MAX_ACTIVE_ORDERS = 10


def order_rejection(
    order: Order, account: AccountSnapshot, risk: RiskManager, commission_rate: float
) -> str | None:
    """Motivo para no aceptar la orden, o None. Son los mismos límites que tiene el agente.

    Se usa dos veces: al crearla, con el precio pedido, y al comprar, con el precio real.
    """
    verdict = risk.check(order, account)
    if not verdict.passed:
        return "; ".join(verdict.reasons)
    assert order.stop is not None  # lo garantiza el gestor de riesgo
    # El tamaño deja además un margen de efectivo para el deslizamiento.
    most = position_size(
        account=account,
        price=order.price,
        stop=order.stop,
        profile=risk.profile,
        commission_rate=commission_rate,
    )
    if order.quantity > most:
        return f"como mucho caben {most} acciones"
    return None
