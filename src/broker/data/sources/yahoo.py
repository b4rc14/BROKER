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


def fill_missing_days(raw: pd.DataFrame, hourly: pd.DataFrame) -> pd.DataFrame:
    """Completa los días sin precios (NaN) a partir de las barras de cada hora.

    El cierre reconstruido puede variar unos céntimos del oficial. Cuando Yahoo publique el
    bueno, la caché notará la diferencia y renovará el histórico.
    """
    filled = raw.copy()
    bars = hourly.dropna(subset=["Close"])
    bar_days = pd.DatetimeIndex(bars.index).date
    for day in raw.index[raw["Close"].isna()]:
        day_bars = bars[bar_days == day.date()]
        if day_bars.empty:
            continue
        filled.loc[day, ["Open", "High", "Low", "Close"]] = [
            day_bars["Open"].iloc[0],
            day_bars["High"].max(),
            day_bars["Low"].min(),
            day_bars["Close"].iloc[-1],
        ]
    return filled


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
            # De madrugada, Yahoo a veces devuelve la última sesión con volumen pero sin
            # precios. Solo se repara el último día: las barras horarias antiguas no existen.
            if not raw.empty and pd.isna(raw["Close"].iloc[-1]):
                hourly = yf.Ticker(ticker).history(period="5d", interval="1h")
                raw = pd.concat([raw.iloc[:-1], fill_missing_days(raw.iloc[-1:], hourly)])
        except Exception as exc:
            raise DataSourceError(f"Error al descargar `{ticker}` de Yahoo: {exc}") from exc

        return normalize_yahoo_frame(raw, ticker)
