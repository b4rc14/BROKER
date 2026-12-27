"""Valor en bolsa de una empresa en cada fecha, teniendo en cuenta los splits."""

import logging
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import yfinance as yf

from broker.data.errors import DataSourceError
from broker.data.sources.yahoo import normalize_yahoo_frame

logger = logging.getLogger(__name__)

HISTORY_START = date(1995, 1, 1)


class MarketCloseSource:
    """Cierres sin ajustar por dividendos y splits de cada día, con caché en disco.

    Los precios ajustados por dividendos no sirven para calcular el PER: los antiguos salen más
    bajos de lo que se pagó y las empresas parecerían más baratas de lo que estaban.
    """

    def __init__(self, cache_dir: Path) -> None:
        self._cache_dir = cache_dir

    def get(self, ticker: str, start: date, end: date) -> pd.DataFrame:
        """Columnas `close` (en acciones de hoy) y `split` (2.0 en un split 2x1; si no, 1.0)."""
        path = self._cache_dir / f"{ticker}.csv"
        if path.exists():
            frame = pd.read_csv(path, index_col="date", parse_dates=["date"])
            # Margen de una semana: hay empresas que ya no cotizan y nunca tendrán el último día.
            checked = date.fromtimestamp(path.stat().st_mtime)
            if frame.index[0] <= pd.Timestamp(start + timedelta(days=7)) or checked >= end:
                if frame.index[-1] >= pd.Timestamp(end - timedelta(days=4)) or checked >= end:
                    return frame
        # Siempre la historia entera: si se guardara solo lo pedido, otro periodo encontraría un
        # archivo de hoy y lo daría por completo aunque le faltaran años.
        frame = self._download(ticker, min(start, HISTORY_START), max(end, date.today()))
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        frame.to_csv(path)
        return frame

    @staticmethod
    def _download(ticker: str, start: date, end: date) -> pd.DataFrame:
        try:
            raw = yf.Ticker(ticker).history(
                start=start, end=end + timedelta(days=1), auto_adjust=False, actions=True
            )
        except Exception as exc:
            raise DataSourceError(f"Error al descargar `{ticker}` de Yahoo: {exc}") from exc
        frame = normalize_yahoo_frame(raw, ticker)[["close"]].copy()
        splits = raw["Stock Splits"] if "Stock Splits" in raw else pd.Series(0.0, raw.index)
        splits.index = pd.DatetimeIndex(splits.index).tz_localize(None).normalize()
        splits = splits[~splits.index.duplicated(keep="last")].reindex(frame.index)
        frame["split"] = splits.where(splits > 0, 1.0).fillna(1.0)
        return frame


def shares_today(shares: float, filed: date, splits: pd.Series) -> float:
    """Convierte las acciones de un informe a acciones de hoy.

    Los cierres ya están divididos por todos los splits posteriores, así que hay que multiplicar
    las acciones por los que ha habido desde el informe.
    """
    later = splits.loc[splits.index > pd.Timestamp(filed)]
    return shares * float(later.to_numpy(dtype=float).prod())
