"""Gestor de riesgo: comprueba cada orden y devuelve PASS o BLOCK con los motivos."""

import hashlib
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from broker.risk.profiles import RiskProfile

# Margen para que los redondeos de coma flotante no bloqueen una orden justo en el límite.
_EPSILON = 1e-9


@dataclass(frozen=True)
class Order:
    """Orden que se quiere enviar al broker, con el precio de referencia usado al decidir."""

    side: Literal["buy", "sell"]
    ticker: str
    quantity: int
    price: float
    stop: float | None = None  # obligatorio en las compras
    target: float | None = None

    @property
    def fingerprint(self) -> str:
        """Huella de la orden: si cambia cualquier dato, cambia la huella."""
        return hashlib.sha256(repr(self).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class AccountSnapshot:
    """Foto de la cuenta en el momento de comprobar una orden."""

    cash: float
    # Valor de mercado y número de acciones de cada activo en cartera.
    position_values: Mapping[str, float] = field(default_factory=dict)
    position_quantities: Mapping[str, int] = field(default_factory=dict)
    # Capital al cierre anterior y al cierre de la semana anterior, para medir pérdidas.
    previous_day_equity: float | None = None
    previous_week_equity: float | None = None
    buys_today: int = 0
    stopped: bool = False  # botón de parada pulsado
    fund: float = 0.0  # valor de lo que hay en el fondo del S&P 500

    @property
    def invested(self) -> float:
        return sum(self.position_values.values())

    @property
    def equity(self) -> float:
        return self.cash + self.invested + self.fund


@dataclass(frozen=True)
class RiskVerdict:
    """Resultado de la comprobación. El broker exige uno aprobado y de esa misma orden."""

    fingerprint: str
    reasons: tuple[str, ...]  # motivos del bloqueo; vacío si la orden pasa

    @property
    def passed(self) -> bool:
        return not self.reasons

    def __str__(self) -> str:
        return "PASS" if self.passed else "BLOCK: " + "; ".join(self.reasons)


class RiskManager:
    """Aplica los límites de un perfil. No guarda estado: todo lo que necesita se le pasa."""

    def __init__(self, profile: RiskProfile, commission_rate: float) -> None:
        self.profile = profile
        self._commission_rate = commission_rate

    def check(self, order: Order, account: AccountSnapshot) -> RiskVerdict:
        """Comprueba la orden y devuelve todos los motivos de bloqueo, no solo el primero."""
        reasons = self._malformed(order)
        # Con datos mal formados, el resto de cálculos no tendría sentido.
        if not reasons:
            if order.side == "buy":
                reasons = self.buying_halted(account) + self._check_buy(order, account)
            else:
                reasons = self._check_sell(order, account)
        return RiskVerdict(order.fingerprint, tuple(reasons))

    def check_fund(self, order: Order, account: AccountSnapshot, held: int) -> RiskVerdict:
        """Comprueba una orden del fondo del S&P 500, del que hay `held` participaciones.

        No lleva stop ni límite de peso: es donde se guarda el dinero que no está en acciones. Sí
        se respetan el botón de parada, los frenos por pérdidas y el efectivo que hay.
        """
        reasons = self._malformed(order, needs_stop=False)
        if not reasons and order.side == "buy":
            reasons = self.buying_halted(account)
            cost = order.quantity * order.price * (1 + self._commission_rate)
            if cost > account.cash + _EPSILON:
                reasons.append(f"efectivo insuficiente ({cost:.2f} > {account.cash:.2f})")
        elif not reasons and order.quantity > held:
            reasons = [f"se venden {order.quantity} participaciones y solo hay {held}"]
        return RiskVerdict(order.fingerprint, tuple(reasons))

    def buying_halted(self, account: AccountSnapshot) -> list[str]:
        """Motivos por los que ahora mismo no se puede comprar nada.

        Las ventas no se frenan: con el agente parado, los stops siguen limitando pérdidas.
        """
        reasons: list[str] = []
        if account.stopped:
            reasons.append("botón de parada activado")
        periods = (
            ("diaria", account.previous_day_equity, self.profile.max_daily_loss_pct),
            ("semanal", account.previous_week_equity, self.profile.max_weekly_loss_pct),
        )
        for label, reference, limit in periods:
            if reference is None or reference <= 0:
                continue
            loss = 1 - account.equity / reference
            if loss >= limit:
                reasons.append(f"pérdida {label} del {loss:.1%} (máximo {limit:.1%})")
        return reasons

    @staticmethod
    def _malformed(order: Order, *, needs_stop: bool = True) -> list[str]:
        """Errores en los propios datos de la orden."""
        reasons: list[str] = []
        if order.side not in ("buy", "sell"):
            reasons.append(f"tipo de orden desconocido: {order.side}")
        if not order.ticker:
            reasons.append("falta el activo")
        if order.quantity <= 0:
            reasons.append("la cantidad tiene que ser mayor que cero")
        # `isfinite` descarta también NaN, que en las comparaciones pasaría desapercibido.
        if not math.isfinite(order.price) or order.price <= 0:
            reasons.append("precio no válido")
        if (
            order.side == "buy"
            and needs_stop
            and (
                order.stop is None
                or not math.isfinite(order.stop)
                or not 0 < order.stop < order.price
            )
        ):
            reasons.append("stop-loss obligatorio y por debajo del precio")
        if order.target is not None and not order.target > order.price:
            reasons.append("el objetivo tiene que estar por encima del precio")
        return reasons

    def _check_buy(self, order: Order, account: AccountSnapshot) -> list[str]:
        """Límites del perfil para una compra."""
        assert order.stop is not None  # garantizado por `_malformed`
        limits = self.profile
        equity = account.equity
        if equity <= 0:
            return ["la cuenta no tiene capital"]

        reasons: list[str] = []
        amount = order.quantity * order.price
        cost = amount * (1 + self._commission_rate)
        held = account.position_values.get(order.ticker, 0.0)

        if cost > account.cash + _EPSILON:
            reasons.append(f"efectivo insuficiente ({cost:.2f} > {account.cash:.2f})")
        if order.ticker in account.position_values:
            reasons.append(f"ya hay una posición abierta en {order.ticker}")
        elif len(account.position_values) >= limits.max_open_positions:
            reasons.append(f"máximo de {limits.max_open_positions} posiciones abiertas")
        if account.buys_today >= limits.max_buys_per_day:
            reasons.append(f"máximo de {limits.max_buys_per_day} compras al día")

        risk = order.quantity * (order.price - order.stop) / equity
        weight = (held + amount) / equity
        exposure = (account.invested + amount) / equity
        stop_distance = 1 - order.stop / order.price
        for label, value, limit in (
            ("riesgo de la operación", risk, limits.risk_per_trade),
            ("peso del activo", weight, limits.max_position_pct),
            ("exposición total", exposure, limits.max_exposure_pct),
            ("distancia al stop", stop_distance, limits.max_stop_distance_pct),
        ):
            if value > limit + _EPSILON:
                reasons.append(f"{label} del {value:.1%} (máximo {limit:.1%})")
        return reasons

    @staticmethod
    def _check_sell(order: Order, account: AccountSnapshot) -> list[str]:
        """Una venta solo reduce riesgo: basta con no vender más de lo que se tiene."""
        held = account.position_quantities.get(order.ticker, 0)
        if order.quantity > held:
            return [f"se venden {order.quantity} acciones y solo hay {held} (sin ventas en corto)"]
        return []
