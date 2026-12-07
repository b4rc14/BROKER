"""Caché local de precios diarios en archivos CSV."""

import logging
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from broker.data.errors import DataSourceError
from broker.data.sources.base import PRICE_COLUMNS, PriceSource

logger = logging.getLogger(__name__)


class CachedPriceSource:
    """Envuelve otra fuente y guarda en disco los precios ya descargados. Cumple `PriceSource`."""

    def __init__(
        self,
        source: PriceSource,
        cache_dir: Path,
        today: Callable[[], date] = date.today,
    ) -> None:
        self._source = source
        self._cache_dir = cache_dir / source.name
        self._today = today
        self.name = f"cache:{source.name}"

    def get_daily_prices(self, ticker: str, start: date, end: date) -> pd.DataFrame:
        """Devuelve los precios de `ticker` entre `start` y `end`, descargando solo lo que falte."""
        if start > end:
            raise ValueError(f"La fecha de inicio {start} es posterior a la de fin {end}.")

        cached = self._load(ticker)
        if cached is None:
            parts = [self._source.get_daily_prices(ticker, start, end)]
        else:
            parts = [cached]
            first = pd.Timestamp(cached.index[0]).date()
            last = pd.Timestamp(cached.index[-1]).date()
            if start < first:
                parts += self._fetch_gap(ticker, start, first - timedelta(days=1))
            if end > last:
                parts += self._fetch_gap(ticker, last + timedelta(days=1), end)

        frame = pd.concat(parts)
        frame = frame[~frame.index.duplicated(keep="last")].sort_index()
        self._save(ticker, frame)

        result = frame.loc[pd.Timestamp(start) : pd.Timestamp(end)]
        if result.empty:
            raise DataSourceError(f"No hay precios de '{ticker}' entre {start} y {end}.")
        return result

    def _fetch_gap(self, ticker: str, start: date, end: date) -> list[pd.DataFrame]:
        """Descarga un hueco de fechas; si no hay días laborables o datos, devuelve []."""
        if len(pd.bdate_range(start, end)) == 0:
            return []
        try:
            return [self._source.get_daily_prices(ticker, start, end)]
        except DataSourceError as exc:
            logger.warning("Sin datos nuevos de %s (%s → %s): %s", ticker, start, end, exc)
            return []

    def _path(self, ticker: str) -> Path:
        return self._cache_dir / f"{ticker.upper()}.csv"

    def _load(self, ticker: str) -> pd.DataFrame | None:
        path = self._path(ticker)
        if not path.exists():
            return None
        frame = pd.read_csv(path, index_col="date", parse_dates=["date"])
        return frame[list(PRICE_COLUMNS)]

    def _save(self, ticker: str, frame: pd.DataFrame) -> None:
        """Guarda solo los días cerrados: el de hoy puede cambiar hasta que cierre el mercado."""
        closed = frame[frame.index < pd.Timestamp(self._today())]
        if closed.empty:
            return
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        closed.to_csv(self._path(ticker))
