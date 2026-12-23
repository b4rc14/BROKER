"""Estudio de los fallos de ruptura y momentum: ¿qué distingue a las señales que ganan?

Uso: `run_failure_study.py [breakout|momentum]` (por defecto, breakout).

Reglas fijadas antes de ver los resultados:
- Solo se usan datos hasta 2022. Los de 2023 en adelante quedan para comprobar, una sola vez, la
  regla que salga de aquí.
- De cada condición se compara el tercio alto con el bajo. Es una **pista** solo si |t| ≥ 3 en todo
  el periodo y la diferencia tiene el mismo signo en 2015-2018 y en 2019-2022. Se pide 3 y no el 2
  habitual porque se miran 18 comparaciones: con 2, alguna saldría por puro azar.
- Una pista no es una mejora: después hay que escribir la regla y probarla con los datos reservados.
"""

import argparse
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from broker.backtest.study import CONDITIONS, add_conditions, all_trades, compare_thirds, summarize
from broker.backtest.universe_data import BENCHMARK, load_universe_data
from broker.data.sectors import load_sectors
from broker.logging_setup import use_utf8_output
from broker.strategies.base import Strategy
from broker.strategies.short_term.breakout import BreakoutStrategy
from broker.strategies.short_term.trend_momentum import TrendMomentumStrategy

START, SPLIT, END = date(2015, 1, 1), "2019-01-01", date(2022, 12, 31)
WARM_UP = timedelta(days=400)
MIN_T = 3.0
STRATEGIES: dict[str, Strategy] = {
    item.name: item for item in (BreakoutStrategy(), TrendMomentumStrategy())
}


def table_by(trades: pd.DataFrame, key: pd.Series) -> str:
    """Resumen de las operaciones de cada grupo."""
    rows = {name: summarize(group) for name, group in trades.groupby(key)}
    return pd.DataFrame(rows).T.round(2).to_string()


def main() -> None:
    use_utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("strategy", nargs="?", default="breakout", choices=STRATEGIES)
    strategy = STRATEGIES[parser.parse_args().strategy]
    data = load_universe_data(START, END, WARM_UP)
    # El S&P 500 con sus días previos, para tener su media de 200 desde el principio.
    saved = pd.read_csv(
        Path("data/prices/yahoo") / f"{BENCHMARK}.csv", index_col="date", parse_dates=["date"]
    )
    benchmark = saved["close"].loc[str(START - WARM_UP) : str(END)]
    eligible = {ticker: data.members[ticker] for ticker in data.prices}
    trades = add_conditions(all_trades(data.prices, strategy, eligible), data.prices, benchmark)
    late = trades["entry_date"] >= SPLIT

    print(f"\n=== {strategy.name}: todas las señales, {START} → {END} ===\n")
    print(table_by(trades, pd.Series("todas", index=trades.index)))
    print("\nPor motivo de venta:\n" + table_by(trades, trades["reason"]))
    print("\nPor año de compra:\n" + table_by(trades, trades["entry_date"].dt.year))
    sectors = trades["ticker"].map(load_sectors(Path("data/universe"))).fillna("(sin dato)")
    print("\nPor sector (solo orientativo: es el sector de hoy):\n" + table_by(trades, sectors))

    rows = {}
    for condition, title in CONDITIONS.items():
        row: dict[str, object] = dict(compare_thirds(trades, condition))
        first = compare_thirds(trades[~late], condition)["diferencia"]
        second = compare_thirds(trades[late], condition)["diferencia"]
        row |= {"dif_15_18": first, "dif_19_22": second}
        clue = abs(float(str(row["t"]))) >= MIN_T and first * second > 0
        rows[title] = row | {"pista": "SÍ" if clue else "no"}
    print("\nTercio bajo contra tercio alto de cada condición (rentabilidad por operación, %):")
    print(pd.DataFrame(rows).T.to_string(float_format=lambda value: f"{value:.2f}"))


if __name__ == "__main__":
    main()
