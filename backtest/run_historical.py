"""Backtest de la estrategia con las empresas que estaban en el S&P 500 en cada momento.

Corrige el sesgo de supervivencia de `run_breakout.py`, que solo usa las 50 mayores de hoy.
La primera vez descarga los precios de unas 750 empresas (un par de minutos).
"""

import logging
import random
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from broker.backtest.engine import run_backtest
from broker.backtest.metrics import annual_return, max_drawdown
from broker.data.cache import CachedPriceSource
from broker.data.errors import DataSourceError
from broker.data.sources.yahoo import YahooPriceSource
from broker.data.universe import load_index_history
from broker.logging_setup import use_utf8_output
from broker.strategies.short_term.breakout import BreakoutStrategy

START = date(2015, 1, 1)
# Los indicadores necesitan días previos; se cargan antes, pero sin poder comprar.
WARM_UP = timedelta(days=200)
BENCHMARK = "SPY"
# Con más señales que huecos, el orden de compra es arbitrario: se prueban varios al azar para
# distinguir el resultado de la estrategia de la suerte.
ORDERS = 10


def download(tickers: list[str], start: date, end: date) -> dict[str, pd.DataFrame]:
    """Precios de todos los activos que tenga Yahoo; los demás se omiten."""
    source = CachedPriceSource(YahooPriceSource(), Path("data/prices"))

    def fetch(ticker: str) -> pd.DataFrame | None:
        try:
            return source.get_daily_prices(ticker, start, end)
        except DataSourceError:
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        frames = zip(tickers, pool.map(fetch, tickers), strict=True)
        return {ticker: frame for ticker, frame in frames if frame is not None}


def main() -> None:
    use_utf8_output()
    # Es normal que falten muchas empresas desaparecidas: se resume al final, no una a una.
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    logging.getLogger("broker").setLevel(logging.ERROR)
    end = date.today() - timedelta(days=1)
    history = load_index_history(Path("data/universe"))
    tickers = history.between(pd.Timestamp(START), pd.Timestamp(end))
    prices = download([*tickers, BENCHMARK], START - WARM_UP, end)
    benchmark = prices.pop(BENCHMARK)["close"].loc[str(START) :]

    days = pd.DatetimeIndex(benchmark.index)
    members = pd.DataFrame({ticker: history.membership(ticker, days) for ticker in tickers})
    closes = pd.DataFrame({ticker: frame["close"] for ticker, frame in prices.items()})
    # `closes` no tiene las empresas sin precios: al reindexar quedan vacías.
    closes = closes.reindex(index=days, columns=tickers)
    covered = (members & closes.notna()).sum(axis=1) / members.sum(axis=1) * 100
    print(f"\n{len(prices)} de {len(tickers)} empresas con precios. Parte del índice cubierta:")
    print(covered.groupby(days.year).mean().round(0).astype(int).to_frame("%").T.to_string())

    # Referencia: comprar a partes iguales todas las empresas del índice que tienen precios. Si
    # se aleja mucho del S&P 500, es que los datos que faltan están sesgando el resultado.
    returns = closes.pct_change(fill_method=None).where(members)
    equal_weight = (1 + returns.mean(axis=1).fillna(0)).cumprod()

    eligible = {ticker: members[ticker] for ticker in prices}
    curves = {"S&P 500 (SPY)": benchmark, "todas a partes iguales": equal_weight}
    rows, trades = [], []
    for seed in range(ORDERS):
        order = random.Random(seed).sample(sorted(prices), len(prices))
        result = run_backtest(
            {ticker: prices[ticker] for ticker in order}, BreakoutStrategy(), eligible=eligible
        )
        equity = result.equity.loc[str(START) :]
        trades.append(result.trades)
        curves[f"orden {seed}"] = equity
    for name, curve in curves.items():
        last_year = curve.loc[str(end - timedelta(days=365)) :]
        rows.append(
            {
                "": name,
                "anual_pct": annual_return(curve),
                "peor_caida_pct": max_drawdown(curve),
                "ultimo_año_pct": (last_year.iloc[-1] / last_year.iloc[0] - 1) * 100,
            }
        )
    table = pd.DataFrame(rows).set_index("")
    runs = table.iloc[2:]
    print(f"\nEstrategia breakout, {START} → {end}, {ORDERS} órdenes de compra al azar:\n")
    summary = pd.concat(
        [
            table.iloc[:2],
            runs.agg(["mean", "min", "max"]).rename(
                {"mean": "estrategia (media)", "min": "  mínimo", "max": "  máximo"}
            ),
        ]
    )
    print(summary.round(2).to_string())
    joined = pd.concat(trades)
    print(f"\nOperaciones por prueba: {len(joined) / ORDERS:.0f}")
    print(joined.groupby("reason")["return_pct"].agg(["count", "mean", "min", "max"]).round(2))


if __name__ == "__main__":
    main()
