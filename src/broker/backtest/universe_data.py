"""Datos para los backtests sin sesgo: precios y pertenencia al S&P 500 de cada día."""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from broker.data.cache import CachedPriceSource
from broker.data.errors import DataSourceError
from broker.data.sources.yahoo import YahooPriceSource
from broker.data.universe import load_index_history

BENCHMARK = "SPY"  # fondo cotizado que replica el S&P 500


@dataclass(frozen=True)
class UniverseData:
    """Datos de todas las empresas que han pasado por el índice en el periodo."""

    prices: dict[str, pd.DataFrame]  # solo las que tienen precios; incluye días previos
    members: pd.DataFrame  # una columna por empresa: si estaba en el índice cada día
    benchmark: pd.Series

    def coverage(self) -> pd.Series:
        """Porcentaje del índice con precios, por año."""
        closes = self._closes()
        covered = (self.members & closes.notna()).sum(axis=1) / self.members.sum(axis=1) * 100
        return covered.groupby(pd.DatetimeIndex(covered.index).year).mean()

    def equal_weight(self) -> pd.Series:
        """Comprar a partes iguales todas las empresas del índice que tienen precios.

        Es la referencia justa: si se aleja mucho del S&P 500, los datos que faltan están
        sesgando el resultado.
        """
        returns = self._closes().pct_change(fill_method=None).where(self.members)
        return (1 + returns.mean(axis=1).fillna(0)).cumprod()

    def _closes(self) -> pd.DataFrame:
        closes = pd.DataFrame({ticker: frame["close"] for ticker, frame in self.prices.items()})
        # Las empresas sin precios quedan como columnas vacías.
        return closes.reindex(index=self.members.index, columns=self.members.columns)


def load_universe_data(start: date, end: date, warm_up: timedelta) -> UniverseData:
    """Descarga (o lee de la caché) todo lo necesario.

    `warm_up` son días previos a `start` para calcular los indicadores.
    """
    # Es normal que falten muchas empresas desaparecidas: no se avisa de cada una.
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    logging.getLogger("broker").setLevel(logging.ERROR)
    history = load_index_history(Path("data/universe"))
    tickers = history.between(pd.Timestamp(start), pd.Timestamp(end))
    source = CachedPriceSource(YahooPriceSource(), Path("data/prices"))

    def fetch(ticker: str) -> pd.DataFrame | None:
        try:
            return source.get_daily_prices(ticker, start - warm_up, end)
        except DataSourceError:
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        names = [*tickers, BENCHMARK]
        frames = zip(names, pool.map(fetch, names), strict=True)
        prices = {ticker: frame for ticker, frame in frames if frame is not None}
    benchmark = prices.pop(BENCHMARK)["close"].loc[str(start) :]
    days = pd.DatetimeIndex(benchmark.index)
    members = pd.DataFrame({ticker: history.membership(ticker, days) for ticker in tickers})
    return UniverseData(prices, members, benchmark)
