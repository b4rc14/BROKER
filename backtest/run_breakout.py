"""Backtest de la estrategia de ruptura con la lista de seguimiento frente al S&P 500."""

import logging
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from broker.backtest.engine import run_backtest
from broker.backtest.metrics import summarize
from broker.data.cache import CachedPriceSource
from broker.data.errors import DataSourceError
from broker.data.sources.yahoo import YahooPriceSource
from broker.data.watchlist import load_watchlist
from broker.logging_setup import use_utf8_output
from broker.strategies.short_term.breakout import BreakoutStrategy

START = date(2015, 1, 1)
BENCHMARK = "SPY"  # fondo cotizado que replica el S&P 500
RESULTS_DIR = Path("backtest/results")


def main() -> None:
    use_utf8_output()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    end = date.today() - timedelta(days=1)
    source = CachedPriceSource(YahooPriceSource(), Path("data/prices"))
    prices: dict[str, pd.DataFrame] = {}
    for ticker in load_watchlist():
        try:
            prices[ticker] = source.get_daily_prices(ticker, START, end)
        except DataSourceError as exc:
            logging.warning("Se omite %s: %s", ticker, exc)
    benchmark = source.get_daily_prices(BENCHMARK, START, end)["close"]

    result = run_backtest(prices, BreakoutStrategy())
    summary = summarize(result, benchmark)

    print(f"\nBacktest {START} → {end} · {len(prices)} acciones · estrategia breakout\n")
    for key, value in summary.items():
        print(f"{key:<30} {value:>10.2f}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    result.trades.to_csv(RESULTS_DIR / "breakout_trades.csv", index=False)
    result.equity.to_csv(RESULTS_DIR / "breakout_equity.csv")
    print(f"\nOperaciones y curva de capital guardadas en {RESULTS_DIR}/")


if __name__ == "__main__":
    main()
