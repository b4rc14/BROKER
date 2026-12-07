"""Fuente de precios diarios basada en Yahoo Finance (librería yfinance)."""

import logging
from datetime import date, timedelta

import pandas as pd
import yfinance as yf

from broker.data.errors import DataSourceError
from broker.data.sources.base import PRICE_COLUMNS

logger = logging.getLogger(__name__)

_YAHOO_COLUMNS = {
    "Open": "open",
    "High": "high",
    "Low": "low",
    "Close": "close",
    "Volume": "volume",
}


def normalize_yahoo_frame(raw: pd.DataFrame, ticker: str) -> pd.DataFrame:
    """Convierta la tabla de Yahoo al formato estándar de `PRICE_COLUMNS`"""
    if raw.empty:
        raise DataSourceError(f"Yahoo no ha devuelto los datos para '{ticker}'.")
    missing = [column for column in _YAHOO_COLUMNS if column not in raw.columns]
    if missing:
        raise DataSourceError(f"Faltan las columnas {missing} en los datos de '{ticker}'")
    frame = raw[list(_YAHOO_COLUMNS)].rename(columns=_YAHOO_COLUMNS).copy()
    index = pd.DatetimeIndex(frame.index)
    if index.tz is not None:
        index = index.tz_localize(None)
    frame.index = index.normalize()
    frame.index.name = "date"
    frame = frame.dropna(subset=["close"])
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    frame["volume"] = frame["volume"].fillna(0).astype("int64")

    return frame[list(PRICE_COLUMNS)]


class YahooPriceSource:
    """Precios diarios ajustados desde Yahoo Finance. Cumple `PriceSource`."""

    name: str = "yahoo"

    def get_daily_prices(self, ticker: str, start: date, end: date) -> pd.DataFrame:
        """Descarga los precios diarios de `ticker` entre `start` y `end` (incluidos)."""
        if start > end:
            raise ValueError(f"La fecha de inicio {start} es posterior a la de fin {end}.")

        logger.debug("Descargando %s de Yahoo (%s -> %s)", ticker, start, end)
        try:
            raw = yf.Ticker(ticker).history(
                start=start,
                end=end + timedelta(days=1),
                interval="1d",
                auto_adjust=True,
            )
        except Exception as exc:
            raise DataSourceError(f"Error al descargar `{ticker}` de Yahoo: {exc}") from exc

        return normalize_yahoo_frame(raw, ticker)
