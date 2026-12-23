"""Escáner diario: busca señales de compra en la lista de seguimiento con los últimos precios."""

import logging
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from broker.data.cache import CachedPriceSource
from broker.data.errors import DataSourceError
from broker.data.sources.yahoo import YahooPriceSource
from broker.data.watchlist import load_watchlist
from broker.logging_setup import use_utf8_output
from broker.strategies.base import Strategy
from broker.strategies.short_term.breakout import BreakoutStrategy

# Días naturales de histórico: de sobra para la media de 50 sesiones de la estrategia.
HISTORY_DAYS = 150
SCAN_COLUMNS = ["ticker", "date", "close", "stop", "target", "risk_pct", "reward_pct"]


def scan_latest(prices: dict[str, pd.DataFrame], strategy: Strategy) -> pd.DataFrame:
    """Señales de compra del último día disponible de cada activo."""
    rows: list[dict[str, object]] = []
    for ticker, frame in prices.items():
        signals = strategy.signals(frame)
        if signals.empty or not bool(signals["entry"].iloc[-1]):
            continue
        close = float(frame["close"].iloc[-1])
        stop = float(signals["stop"].iloc[-1])
        target = float(signals["target"].iloc[-1])
        rows.append(
            {
                "ticker": ticker,
                "date": frame.index[-1],
                "close": close,
                "stop": stop,
                "target": target,
                "risk_pct": (close - stop) / close * 100,
                "reward_pct": (target - close) / close * 100,
            }
        )
    return pd.DataFrame(rows, columns=SCAN_COLUMNS)


def main() -> None:
    use_utf8_output()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s | %(message)s")
    today = date.today()
    source = CachedPriceSource(YahooPriceSource(), Path("data/prices"))

    prices: dict[str, pd.DataFrame] = {}
    for ticker in load_watchlist():
        try:
            start = today - timedelta(days=HISTORY_DAYS)
            prices[ticker] = source.get_daily_prices(ticker, start, today)
        except DataSourceError as exc:
            logging.warning("Se omite %s: %s", ticker, exc)

    strategy = BreakoutStrategy()
    found = scan_latest(prices, strategy)
    print(f"\nEscáner {strategy.name} · {len(prices)} acciones · {today}\n")
    if found.empty:
        print("Hoy no hay señales de compra.")
        return
    if (found["date"] == pd.Timestamp(today)).any():
        print("Aviso: datos de hoy provisionales, el mercado de EE. UU. no ha cerrado.\n")
    print(found.round(2).to_string(index=False))


if __name__ == "__main__":
    main()
