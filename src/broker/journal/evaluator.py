"""Evaluador: mide qué pasó después de cada decisión, también de las descartadas."""

import logging
from datetime import date, timedelta

import pandas as pd

from broker.capital.allocation import LONG_TERM
from broker.data.errors import DataSourceError
from broker.data.sources.base import PriceSource
from broker.journal.store import Journal

logger = logging.getLogger(__name__)

# Plazos en días naturales: 1 día, 1 semana, 1 mes y 3 meses.
HORIZONS: tuple[int, ...] = (1, 7, 30, 91)
LONG_TERM_HORIZONS = (*HORIZONS, 182, 365)  # en largo plazo, también a 6 y 12 meses


def evaluate_decisions(
    journal: Journal, source: PriceSource, benchmark: str, last_session: date
) -> int:
    """Evalúa los plazos que ya se han cumplido. Devuelve cuántos ha añadido.

    `last_session` es la última sesión cerrada: no se usan precios posteriores, que
    podrían ser provisionales.
    """
    done = journal.evaluated_horizons()
    added = 0
    for decision in journal.decisions():
        due = [
            horizon
            for horizon in (LONG_TERM_HORIZONS if decision.strategy == LONG_TERM else HORIZONS)
            if (decision.id, horizon) not in done
            and decision.signal_date + timedelta(days=horizon) <= last_session
        ]
        if not due:
            continue
        try:
            asset = source.get_daily_prices(decision.ticker, decision.signal_date, last_session)
            index = source.get_daily_prices(benchmark, decision.signal_date, last_session)
        except DataSourceError as exc:
            logger.warning("No se puede evaluar %s: %s", decision.ticker, exc)
            continue
        for horizon in due:
            day = decision.signal_date + timedelta(days=horizon)
            asset_return = _return_until(asset, decision.signal_date, day)
            index_return = _return_until(index, decision.signal_date, day)
            if asset_return is None or index_return is None:
                continue
            journal.add_evaluation(decision.id, horizon, day, asset_return, index_return)
            added += 1
    return added


def _return_until(prices: pd.DataFrame, start: date, end: date) -> float | None:
    """Rentabilidad en % desde el cierre de `start` hasta la primera sesión desde `end`.

    Los dos cierres salen de la misma descarga, así que están en la misma escala aunque
    haya habido un split entre medias. Por eso no se usa el precio guardado en la decisión.
    """
    later = prices.loc[pd.Timestamp(end) :, "close"]
    if later.empty or prices.index[0] != pd.Timestamp(start):
        return None
    return float(later.iloc[0] / prices["close"].iloc[0] - 1) * 100
