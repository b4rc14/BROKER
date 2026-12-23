"""Reparto del capital entre corto y largo plazo, con transición gradual.

El porcentaje solo se aplica cuando se cambia: se calcula cuánto dinero hay que pasar de una parte
a la otra y esa cantidad queda fija. Después, cada parte se queda con lo que gane o pierda.

Aquí solo están los cálculos. No guarda nada ni vende: eso lo hacen el diario y el agente.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Literal

Sleeve = Literal["short", "long"]  # cada una de las dos partes del capital
SLEEVES: tuple[Sleeve, Sleeve] = ("short", "long")

# Nombre de la estrategia de largo plazo. Todo lo demás (ruptura y órdenes a mano) es corto.
LONG_TERM = "fundamental"

DEFAULT_TRANSITION = timedelta(days=14)
# Por debajo de esto no compensa vender: la transición se da por terminada.
MIN_TRANSFER = 1.0


def sleeve_of(strategy: str) -> Sleeve:
    """Parte del capital a la que pertenece una estrategia."""
    return "long" if strategy == LONG_TERM else "short"


@dataclass(frozen=True)
class SleeveValue:
    """Dinero de una parte: efectivo libre y valor actual de sus posiciones."""

    cash: float
    invested: float

    @property
    def total(self) -> float:
        return self.cash + self.invested


@dataclass(frozen=True)
class Transition:
    """Dinero que falta por pasar de una parte a la otra."""

    source: Sleeve
    remaining: float
    deadline: date  # a partir de este día se vende lo que haga falta
    note: str = ""  # reparto anterior y nuevo, para el diario

    @property
    def destination(self) -> Sleeve:
        return "long" if self.source == "short" else "short"


@dataclass(frozen=True)
class SaleCandidate:
    """Posición que se podría vender para liberar dinero."""

    id: int
    quantity: int
    price: float
    score: float  # puntuación actual: cuanto más baja, antes se vende
    gain: float  # ganancia no realizada, que tributaría al vender


@dataclass(frozen=True)
class Sale:
    """Venta, total o parcial, para completar una transición."""

    position_id: int
    quantity: int


def plan_transition(
    values: Mapping[Sleeve, SleeveValue],
    long_share: float,
    today: date,
    duration: timedelta = DEFAULT_TRANSITION,
) -> Transition | None:
    """Transición para que largo plazo tenga `long_share` (0 a 1) del capital de este momento.

    Devuelve None si ya está así. Sustituye a cualquier transición anterior, porque se calcula
    de nuevo con el capital que hay ahora.
    """
    # Escrito así para que un NaN tampoco pase.
    if not 0 <= long_share <= 1:
        raise ValueError("El porcentaje de largo plazo tiene que estar entre 0 y 100.")
    total = sum(values[sleeve].total for sleeve in SLEEVES)
    to_long = total * long_share - values["long"].total
    if abs(to_long) < MIN_TRANSFER:
        return None
    return Transition("short" if to_long > 0 else "long", abs(to_long), today + duration)


def available_transfer(transition: Transition, source_cash: float) -> float:
    """Efectivo que se puede pasar ya. Se llama también cada vez que se cierra una posición."""
    return max(0.0, min(source_cash, transition.remaining))


def after_transfer(transition: Transition, amount: float) -> Transition | None:
    """La transición tras pasar `amount`, o None si ya se ha completado."""
    remaining = transition.remaining - amount
    return None if remaining < MIN_TRANSFER else replace(transition, remaining=remaining)


def choose_sales(
    candidates: Iterable[SaleCandidate], amount: float, cost_rate: float
) -> list[Sale]:
    """Qué vender para liberar `amount`, empezando por lo que menos interesa conservar.

    Primero, la peor puntuación; a igualdad, la que menos ganancia tenga (tributaría menos). La
    última venta es parcial, para no vender de más.
    """
    sales: list[Sale] = []
    for item in sorted(candidates, key=lambda item: (item.score, item.gain, item.id)):
        if amount < MIN_TRANSFER:
            break
        net_price = item.price * (1 - cost_rate)
        if net_price <= 0 or item.quantity <= 0:
            continue
        # Hacia arriba: con una acción menos no se llegaría a la cantidad.
        needed = -int(-amount // net_price)
        quantity = min(item.quantity, needed)
        sales.append(Sale(item.id, quantity))
        amount -= quantity * net_price
    return sales
