"""Datos para la revisión mensual de la cartera de largo plazo, con lo que se sabe hoy."""

import logging
from collections.abc import Callable, Collection, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Protocol

import pandas as pd

from broker.data.errors import DataSourceError
from broker.data.fundamentals import fundamentals_history, latest
from broker.data.market_value import MarketCloseSource, shares_today
from broker.data.sources.base import PriceSource
from broker.data.sources.sec import SecFactsSource
from broker.strategies.long_term.fundamental import Company, FundamentalParams

logger = logging.getLogger(__name__)

HISTORY = timedelta(days=400)  # suficiente para la media de 200 sesiones
# Con menos empresas que estas, lo más probable es que falle una fuente: mejor no decidir nada.
MIN_COVERAGE = 0.5


@dataclass(frozen=True)
class ReviewData:
    """Empresas que se pueden tener y las que hoy no se han podido consultar."""

    companies: dict[str, Company]
    # Que falle una descarga no invalida la tesis: estas no se venden.
    failed: frozenset[str]


class ReviewSource(Protocol):
    """De dónde salen los datos de la revisión. Los tests usan una versión falsa."""

    def load(self, day: date, held: Collection[str]) -> ReviewData: ...


class IndexReviewSource:
    """Empresas del S&P 500 con sus resultados de la SEC y sus precios de Yahoo."""

    def __init__(
        self,
        *,
        members: Callable[[date], Collection[str]],
        sectors: Callable[[], Mapping[str, str]],
        prices: PriceSource,
        facts: SecFactsSource,
        closes: MarketCloseSource,
        params: FundamentalParams,
    ) -> None:
        self._members = members
        self._sectors = sectors
        self._prices = prices
        self._facts = facts
        self._closes = closes
        self._params = params

    def load(self, day: date, held: Collection[str]) -> ReviewData:
        """Tarda unos minutos: descarga los datos de unas 500 empresas."""
        tickers = sorted(self._members(day))
        sectors = self._sectors()
        companies: dict[str, Company] = {}
        failed: set[str] = set()
        with ThreadPoolExecutor(max_workers=5) as pool:
            for ticker, result in zip(
                tickers, pool.map(lambda item: self._company(item, day), tickers), strict=True
            ):
                if isinstance(result, DataSourceError):
                    logger.info("Largo plazo: sin datos de %s: %s", ticker, result)
                    failed.add(ticker)
                elif result is not None:
                    companies[ticker] = replace(result, sector=sectors.get(ticker, ""))
        if len(companies) < len(tickers) * MIN_COVERAGE or not companies:
            raise DataSourceError(
                f"Solo hay datos de {len(companies)} de {len(tickers)} empresas del índice."
            )
        return ReviewData(companies, frozenset(failed))

    def _company(self, ticker: str, day: date) -> Company | DataSourceError | None:
        """Datos de una empresa, el error al pedirlos, o None si sus resultados son antiguos."""
        try:
            found = latest(fundamentals_history(self._facts.get_facts(ticker)), day)
            prices = self._prices.get_daily_prices(ticker, day - HISTORY, day)
            market = self._closes.get(ticker, day - HISTORY, day)
        except DataSourceError as exc:
            return exc
        if prices.index[-1] != pd.Timestamp(day):
            return DataSourceError(f"Falta el cierre del {day}.")
        if found is None or (day - found.period_end).days > self._params.max_age_days:
            return None
        closes = prices["close"].tail(self._params.trend_window)
        complete = len(closes) == self._params.trend_window
        # Cierre y splits de la misma descarga: así están siempre en la misma escala.
        shares = shares_today(found.shares, found.shares_filed, market["split"])
        return Company(
            fundamentals=found,
            market_value=shares * float(market["close"].iloc[-1]),
            price=float(closes.iloc[-1]),
            trend=float(closes.mean()) if complete else float("nan"),
        )
