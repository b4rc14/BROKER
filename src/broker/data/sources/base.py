"""Interfaz común de las fuentes de precios diarios"""

from datetime import date
from typing import Protocol

import pandas as pd

PRICE_COLUMNS: tuple[str, ...] = ("open", "high", "low", "close", "volume")


class PriceSource(Protocol):
    """Cualquier fuente de precios diarios (Yahoo, Tiingo…)."""

    name: str

    def get_daily_prices(self, ticker: str, start: date, end: date) -> pd.DataFrame:
        """Devuelve los precios diarios de `ticker` entre `start` y `end` (ambos incluidos).

        Los precios vienen ajustados por splits y dividendos con las columnas
        de `PRICE_COLUMNS`. Lanza `DataSourceError` si no hay datos válidos"""

        ...
