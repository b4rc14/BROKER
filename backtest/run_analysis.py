"""¿Acierta el motor de análisis? Puntúa señales pasadas y las compara con su resultado real.

Cada señal se puntúa solo con los datos que había ese día. Las noticias no entran (Yahoo no
ofrece las antiguas), así que ese componente queda siempre neutro.
"""

from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

from broker.analysis.engine import analyze
from broker.data.sources.base import PRICE_COLUMNS
from broker.logging_setup import use_utf8_output
from broker.strategies.short_term.breakout import BreakoutStrategy

TRADES_FILE = Path("backtest/results/breakout_trades.csv")
PRICES_DIR = Path("data/prices/yahoo")
HISTORY_DAYS = 750  # sesiones de histórico que ve el análisis (unos 3 años), como en real
MIN_HISTORY = 300


def score_ticker(ticker: str, trades: pd.DataFrame) -> pd.DataFrame:
    """Puntúa todas las operaciones de un activo en el momento de su señal."""
    prices = pd.read_csv(PRICES_DIR / f"{ticker}.csv", index_col="date", parse_dates=["date"])
    prices = prices[list(PRICE_COLUMNS)]
    strategy = BreakoutStrategy()
    signals = strategy.signals(prices)
    rows = []
    for trade in trades.itertuples():
        # La señal es del cierre anterior a la compra.
        known = prices[prices.index < trade.entry_date].tail(HISTORY_DAYS)
        if len(known) < MIN_HISTORY:
            continue
        signal = signals.loc[known.index[-1]]
        analysis = analyze(
            ticker=ticker,
            prices=known,
            stop=float(signal["stop"]),
            target=float(signal["target"]),
            strategy=strategy,
            events=None,
            today=known.index[-1].date(),
        )
        rows.append(
            {"score": analysis.score, "return_pct": trade.return_pct, **analysis.components}
        )
    return pd.DataFrame(rows)


def main() -> None:
    use_utf8_output()
    trades = pd.read_csv(TRADES_FILE, parse_dates=["entry_date"])
    groups = [(str(ticker), group) for ticker, group in trades.groupby("ticker")]
    # Un proceso por activo a la vez; 4 como máximo para no saturar el equipo.
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = pd.concat(pool.map(score_ticker, *zip(*groups, strict=True)))

    print(f"\n{len(results)} señales puntuadas\n\nResultado por tramo de puntuación:")
    results["band"] = pd.cut(results["score"], [0, 5, 5.5, 6, 6.5, 7, 10])
    table = results.groupby("band", observed=True)["return_pct"]
    print(table.agg(["count", "mean", "median"]).round(2).to_string())
    print("\nCorrelación de cada componente con el resultado (Spearman, de -1 a 1):")
    columns = ["score", "simulation", "replay", "liquidity"]
    # Spearman = correlación entre los puestos de cada valor en su ordenación.
    ranks = results[[*columns, "return_pct"]].rank()
    print(ranks[columns].corrwith(ranks["return_pct"]).round(3).to_string())


if __name__ == "__main__":
    main()
