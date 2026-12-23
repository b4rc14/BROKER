"""Backtest de una estrategia con las empresas que estaban en el S&P 500 en cada momento.

Uso: `run_historical.py [breakout|momentum]` (por defecto, breakout).

Corrige el sesgo de supervivencia de `run_breakout.py`, que solo usa las 50 mayores de hoy.
La primera vez descarga los precios de unas 750 empresas (un par de minutos).
"""

import argparse
import random
from datetime import date, timedelta

import pandas as pd

from broker.backtest.engine import run_backtest
from broker.backtest.metrics import annual_return, max_drawdown
from broker.backtest.universe_data import load_universe_data
from broker.logging_setup import use_utf8_output
from broker.strategies.base import Strategy
from broker.strategies.short_term.breakout import BreakoutStrategy
from broker.strategies.short_term.trend_momentum import TrendMomentumStrategy

START = date(2015, 1, 1)
# Los indicadores necesitan días previos; se cargan antes, pero sin poder comprar.
WARM_UP = timedelta(days=400)
# Con más señales que huecos, el orden de compra es arbitrario: se prueban varios al azar para
# distinguir el resultado de la estrategia de la suerte.
ORDERS = 10
STRATEGIES: dict[str, Strategy] = {
    item.name: item for item in (BreakoutStrategy(), TrendMomentumStrategy())
}


def main() -> None:
    use_utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("strategy", nargs="?", default="breakout", choices=STRATEGIES)
    strategy = STRATEGIES[parser.parse_args().strategy]
    end = date.today() - timedelta(days=1)
    data = load_universe_data(START, end, WARM_UP)
    prices, members, benchmark = data.prices, data.members, data.benchmark
    print(f"\n{len(prices)} de {members.shape[1]} empresas con precios. Parte cubierta del índice:")
    print(data.coverage().round(0).astype(int).to_frame("%").T.to_string())

    eligible = {ticker: members[ticker] for ticker in prices}
    curves = {"S&P 500 (SPY)": benchmark, "todas a partes iguales": data.equal_weight()}
    rows, trades = [], []
    for seed in range(ORDERS):
        order = random.Random(seed).sample(sorted(prices), len(prices))
        result = run_backtest(
            {ticker: prices[ticker] for ticker in order}, strategy, eligible=eligible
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
    print(f"\nEstrategia {strategy.name}, {START} → {end}, {ORDERS} órdenes de compra al azar:\n")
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
