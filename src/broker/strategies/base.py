"""Interfaz común de las estrategias."""

from typing import Protocol

import pandas as pd

# Columnas que devuelve `Strategy.signals`, una fila por día.
SIGNAL_COLUMNS: tuple[str, ...] = ("entry", "stop", "target")


class Strategy(Protocol):
    """Cualquier estrategia: decide qué días se compra y con qué stop y objetivo."""

    # Nombre corto de la estrategia, para el diario y los logs.
    name: str
    # Días máximos que se mantiene una posición si no toca ni el stop ni el objetivo.
    max_holding_days: int

    def signals(self, prices: pd.DataFrame) -> pd.DataFrame:
        """Recibe precios diarios con `PRICE_COLUMNS` y devuelve `SIGNAL_COLUMNS` por día.

        `entry` es True si hay señal de compra al cierre de ese día; `stop` y `target`
        son los precios de salida de esa compra (NaN los días sin señal).
        """
        ...
