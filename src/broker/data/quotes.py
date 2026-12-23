"""Cotizaciones durante la sesión."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import pandas as pd
import yfinance as yf

from broker.data.errors import DataSourceError


@dataclass(frozen=True)
class Quote:
    """Último precio conocido y su momento (con zona horaria)."""

    price: float
    at: datetime


class QuoteSource(Protocol):
    """Cualquier fuente de cotizaciones."""

    def get_quote(self, ticker: str) -> Quote:
        """Devuelve la última cotización. Lanza `DataSourceError` si no la hay."""
        ...


class YahooQuoteSource:
    """Último minuto negociado según Yahoo, que puede llevar retraso. Cumple `QuoteSource`."""

    def get_quote(self, ticker: str) -> Quote:
        try:
            bars = yf.Ticker(ticker).history(period="1d", interval="1m")["Close"].dropna()
        except Exception as exc:
            raise DataSourceError(f"No hay cotización de '{ticker}': {exc}") from exc
        if bars.empty:
            raise DataSourceError(f"No hay cotización de '{ticker}'.")
        return Quote(float(bars.iloc[-1]), pd.Timestamp(bars.index[-1]).to_pydatetime())
