"""Caché local de precios diarios en archivos CSV."""

import logging
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import pandas as pd

from broker.data.errors import DataSourceError
from broker.data.sources.base import PRICE_COLUMNS, PriceSource

logger = logging.getLogger(__name__)

# Diferencia relativa a partir de la cual dos cierres del mismo día son de escalas distintas.
SCALE_TOLERANCE = 1e-4


def _has_business_days(start: date, end: date) -> bool:
    """Indica si hay algún día laborable entre las dos fechas (ambas incluidas)."""
    return len(pd.bdate_range(start, end)) > 0


def _same_scale(cached: pd.DataFrame, new: pd.DataFrame) -> bool:
    """Comprueba que los días repetidos tienen el mismo cierre en la caché y en lo nuevo."""
    common = cached.index.intersection(new.index)
    if common.empty:
        return True
    old_close, new_close = cached.loc[common, "close"], new.loc[common, "close"]
    return bool(((new_close / old_close - 1).abs() <= SCALE_TOLERANCE).all())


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

        cached = self.saved_prices(ticker)
        if cached is None:
            parts = [self._source.get_daily_prices(ticker, start, end)]
        else:
            first = pd.Timestamp(cached.index[0]).date()
            last = pd.Timestamp(cached.index[-1]).date()
            # Cada tramo nuevo incluye un día que ya está guardado: sirve para comparar.
            new_parts: list[pd.DataFrame] = []
            if start < first and _has_business_days(start, first - timedelta(days=1)):
                new_parts += self._fetch_gap(ticker, start, first)
            if end > last and _has_business_days(last + timedelta(days=1), end):
                new_parts += self._fetch_gap(ticker, last, end)

            if all(_same_scale(cached, part) for part in new_parts):
                parts = [cached, *new_parts]
            else:
                # Ha habido un split o un dividendo: la fuente ha recalculado todo el pasado y
                # mezclar ambas escalas crearía saltos falsos. Se descarga el histórico entero.
                logger.info("Precios de %s reajustados por la fuente: se renueva la caché", ticker)
                full_start, full_end = min(start, first), max(end, last)
                parts = [self._source.get_daily_prices(ticker, full_start, full_end)]

        frame = pd.concat(parts)
        frame = frame[~frame.index.duplicated(keep="last")].sort_index()
        self._save(ticker, frame)

        result = frame.loc[pd.Timestamp(start) : pd.Timestamp(end)]
        if result.empty:
            raise DataSourceError(f"No hay precios de '{ticker}' entre {start} y {end}.")
        return result

    def _fetch_gap(self, ticker: str, start: date, end: date) -> list[pd.DataFrame]:
        """Descarga un hueco de fechas; si no hay datos, devuelve []."""
        try:
            return [self._source.get_daily_prices(ticker, start, end)]
        except DataSourceError as exc:
            logger.warning("Sin datos nuevos de %s (%s → %s): %s", ticker, start, end, exc)
            return []

    def _path(self, ticker: str) -> Path:
        return self._cache_dir / f"{ticker.upper()}.csv"

    def saved_prices(self, ticker: str) -> pd.DataFrame | None:
        """Devuelve lo que ya está guardado, sin descargar nada. None si no hay nada."""
        path = self._path(ticker)
        if not path.exists():
            return None
        try:
            frame = pd.read_csv(path, index_col="date", parse_dates=["date"])
        except pd.errors.EmptyDataError:
            return None  # otro proceso lo está escribiendo en este momento
        return frame[list(PRICE_COLUMNS)]

    def _save(self, ticker: str, frame: pd.DataFrame) -> None:
        """Guarda solo los días cerrados: el de hoy puede cambiar hasta que cierre el mercado."""
        closed = frame[frame.index < pd.Timestamp(self._today())]
        if closed.empty:
            return
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        # Se escribe aparte y se sustituye de golpe: así otro proceso nunca lee un archivo a medias.
        path = self._path(ticker)
        temporary = path.with_suffix(f".{uuid4().hex}.tmp")
        closed.to_csv(temporary)
        try:
            temporary.replace(path)
        except PermissionError:
            # En Windows no se puede sustituir un archivo que otro está leyendo. No pasa nada: se
            # queda el anterior y los días que falten se volverán a pedir.
            temporary.unlink()
