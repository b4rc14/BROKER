"""Datos de demostración para el panel.

Hace pasar al agente de verdad por los últimos meses de mercado, con precios reales y una base
de datos aparte. Así se puede ver el panel lleno sin esperar semanas ni inventar operaciones.
"""

import logging
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from broker.brokers.simulated import SimulatedBroker
from broker.capital.fund import FundRules
from broker.data.errors import DataSourceError
from broker.data.events import CompanyEvents
from broker.data.quotes import Quote
from broker.data.sources.base import PriceSource
from broker.journal.store import Journal
from broker.risk.manager import RiskManager
from broker.risk.profiles import PROFILES
from broker.scheduler.agent import BENCHMARK, EURUSD, HISTORY, Agent
from broker.scheduler.market_calendar import (
    NEW_YORK,
    is_session,
    previous_session,
    session_close,
    session_open,
)
from broker.strategies.short_term.breakout import BreakoutStrategy
from broker.strategies.short_term.trend_momentum import TrendMomentumStrategy

logger = logging.getLogger(__name__)

DEMO_DAYS = timedelta(days=200)
INITIAL_CAPITAL = 10_000.0


class ReplayMarket:
    """Mercado del pasado: solo enseña lo que se sabía en el momento `now`."""

    name = "replay"

    def __init__(self, frames: dict[str, pd.DataFrame]) -> None:
        self._frames = frames
        self.now = datetime.min.replace(tzinfo=NEW_YORK)
        self.field = "open"

    def get_daily_prices(self, ticker: str, start: date, end: date) -> pd.DataFrame:
        frame = self._frames.get(ticker, pd.DataFrame())
        if not frame.empty:
            frame = frame.loc[pd.Timestamp(start) : pd.Timestamp(end)]
        if frame.empty:
            raise DataSourceError(f"No hay precios de '{ticker}'.")
        return frame

    def get_quote(self, ticker: str) -> Quote:
        day = self.get_daily_prices(ticker, self.now.date(), self.now.date())
        return Quote(float(day[self.field].iloc[0]), self.now)

    def get_events(self, ticker: str, today: date) -> CompanyEvents:
        # Yahoo no guarda las noticias antiguas: el análisis las trata como neutras.
        raise DataSourceError("Sin noticias en la demostración.")


class SilentNotifier:
    """No avisa de nada: son operaciones pasadas. Cumple `Notifier`."""

    def send(self, text: str) -> None:
        pass

    def poll_commands(self) -> list[str]:
        return []


def build_demo(path: Path, source: PriceSource, watchlist: list[str], today: date) -> None:
    """Crea la base de datos de demostración en `path`."""
    end = previous_session(today)
    start = end - DEMO_DAYS
    frames: dict[str, pd.DataFrame] = {}
    for ticker in [*watchlist, BENCHMARK, EURUSD]:
        try:
            frames[ticker] = source.get_daily_prices(ticker, start - HISTORY, end)
        except DataSourceError as exc:
            logger.warning("Se omite %s: %s", ticker, exc)

    # Se construye en un archivo temporal: si se interrumpe, no queda una demo a medias.
    temporary = path.with_suffix(".tmp")
    temporary.unlink(missing_ok=True)
    journal = Journal(temporary)
    # Los avisos del agente (compras canceladas, noticias…) aquí solo serían ruido.
    agent_logger = logging.getLogger("broker.scheduler.agent")
    previous_level = agent_logger.level
    agent_logger.setLevel(logging.ERROR)
    try:
        journal.start_account(INITIAL_CAPITAL)
        _replay(journal, ReplayMarket(frames), watchlist, start, end)
    finally:
        agent_logger.setLevel(previous_level)
        journal.close()
    temporary.replace(path)


def _replay(
    journal: Journal, market: ReplayMarket, watchlist: list[str], start: date, end: date
) -> None:
    """Repite cada sesión: cuatro momentos del día y el cierre."""
    broker = SimulatedBroker()
    agent = Agent(
        journal=journal,
        prices=market,
        quotes=market,
        events=market,
        broker=broker,
        risk=RiskManager(PROFILES["moderate"], broker.commission_rate),
        notifier=SilentNotifier(),
        strategies=[BreakoutStrategy(), TrendMomentumStrategy()],
        watchlist=watchlist,
        fund=FundRules(),
    )
    days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    for day in filter(is_session, days):
        opening, close = session_open(day), session_close(day)
        # No se sabe si el mínimo fue antes que el máximo: se supone lo peor, como el backtest.
        for field, moment in (
            ("open", opening + timedelta(minutes=5)),
            ("low", opening + timedelta(hours=2)),
            ("high", opening + timedelta(hours=3)),
            ("close", close - timedelta(minutes=5)),
        ):
            market.field, market.now = field, moment
            agent.session_cycle(moment)
        agent.closing_cycle(day, close + timedelta(minutes=30))
