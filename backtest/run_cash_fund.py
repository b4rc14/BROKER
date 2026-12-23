"""¿Qué pasa si el dinero que no está en acciones se invierte en el S&P 500 o en renta fija?

Uso: `run_cash_fund.py [breakout|momentum] [--final] [--share 30]`.

Reglas fijadas antes de ver los resultados:
- Se deja un 10 % en efectivo y el resto va al fondo. Las compras de acciones lo venden si hace
  falta, así que tenerlo invertido no impide ninguna.
- «Mercado bajista»: el S&P 500 cerró el último mes bajo su media de 200 sesiones.
- Renta fija: letras del Tesoro de EE. UU. a 1-3 meses (BIL). Es la opción principal porque apenas
  se mueve. Los bonos a 7-10 años (IEF) son solo un contraste.
- Se decide con 2015-2022. Una variante es mejor que otra si tiene más rentabilidad por unidad de
  riesgo (Sharpe) y, además: el fondo, más rentabilidad anual en las dos mitades del periodo; la
  renta fija y el filtro de compras, una peor caída menor.
- `--share 30` prueba que las estrategias trabajen solo con el 30 % del dinero y el resto vaya al
  S&P 500. El 30 % lo eligió el usuario antes de ver resultados. Con 10.000 $ cada posición es de
  unos 300 $ y no se puede comprar ni una acción de las más caras; por eso se repite con 100.000 $.
- `--final` usa los datos reservados (2023 en adelante). Se ejecuta una sola vez, al terminar.
"""

import argparse
import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from broker.backtest.cash_fund import CashFund, monthly_uptrend
from broker.backtest.engine import BacktestConfig, run_backtest
from broker.backtest.metrics import describe
from broker.backtest.universe_data import BENCHMARK, load_universe_data
from broker.data.cache import CachedPriceSource
from broker.data.sources.yahoo import YahooPriceSource
from broker.logging_setup import use_utf8_output
from broker.strategies.base import Strategy
from broker.strategies.short_term.breakout import BreakoutStrategy
from broker.strategies.short_term.trend_momentum import TrendMomentumStrategy

WARM_UP = timedelta(days=400)
ORDERS = 6  # órdenes de compra al azar; se enseña la media
BILLS, BONDS = "BIL", "IEF"


class SavedSignals:
    """Calcula las señales de cada empresa una sola vez: no cambian entre simulaciones."""

    def __init__(self, strategy: Strategy) -> None:
        self.name = strategy.name
        self.max_holding_days = strategy.max_holding_days
        self._strategy = strategy
        self._saved: dict[int, pd.DataFrame] = {}

    def signals(self, prices: pd.DataFrame) -> pd.DataFrame:
        key = id(prices)
        if key not in self._saved:
            self._saved[key] = self._strategy.signals(prices)
        return self._saved[key]


def main() -> None:
    use_utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("strategy", nargs="?", default="breakout", choices=["breakout", "momentum"])
    parser.add_argument("--final", action="store_true", help="usa los datos reservados")
    parser.add_argument("--share", type=int, help="porcentaje del dinero para la estrategia")
    options = parser.parse_args()
    if options.final:
        start, end = date(2023, 1, 1), date.today() - timedelta(days=1)
    else:
        start, end = date(2015, 1, 1), date(2022, 12, 31)
    strategy = SavedSignals(
        BreakoutStrategy() if options.strategy == "breakout" else TrendMomentumStrategy()
    )
    data = load_universe_data(start, end, WARM_UP)
    source = CachedPriceSource(YahooPriceSource(), Path("data/prices"))
    etfs = {
        name: source.get_daily_prices(name, start - WARM_UP, end)
        for name in (BENCHMARK, BILLS, BONDS)
    }
    uptrend = monthly_uptrend(etfs[BENCHMARK]["close"])
    # Los fondos solo se pueden comprar desde el inicio del periodo que se mide.
    funds = {name: frame.loc[str(start) :] for name, frame in etfs.items()}
    always = pd.Series(BENCHMARK, index=uptrend.index)

    members = {ticker: data.members[ticker] for ticker in data.prices}
    only_uptrend = {
        ticker: allowed & uptrend.reindex(allowed.index, fill_value=False)
        for ticker, allowed in members.items()
    }
    nothing = {ticker: allowed & False for ticker, allowed in members.items()}
    sp500 = CashFund(funds, always)
    bills = CashFund(funds, always.where(uptrend, BILLS))
    bonds = CashFund(funds, always.where(uptrend, BONDS))
    variants: dict[str, tuple[dict[str, pd.Series], CashFund | None, BacktestConfig]] = {}
    whole = {
        "1. efectivo parado": (members, None),
        "2. efectivo + no comprar en bajista": (only_uptrend, None),
        "3. fondo S&P 500 siempre": (members, sp500),
        "4. fondo S&P 500 / letras": (members, bills),
        "5. fondo S&P 500 / bonos": (members, bonds),
        "6. como 4 + no comprar en bajista": (only_uptrend, bills),
        "7. solo el fondo de 3, sin acciones": (nothing, sp500),
        "8. solo el fondo de 4, sin acciones": (nothing, bills),
    }
    if options.share is None:
        variants = {name: (*item, BacktestConfig()) for name, item in whole.items()}
    else:
        for name in list(whole)[0], list(whole)[2], list(whole)[6]:
            variants[name] = (*whole[name], BacktestConfig())
        for capital in (10_000, 100_000):
            config = BacktestConfig(initial_capital=capital, strategy_share=options.share / 100)
            variants[f"{options.share} % estrategia, resto S&P, {capital} $"] = (
                *(members, sp500),
                config,
            )
    orders = [
        random.Random(seed).sample(sorted(data.prices), len(data.prices)) for seed in range(ORDERS)
    ]
    rows = {"S&P 500 (SPY)": describe(data.benchmark)}
    for name, (eligible, fund, config) in variants.items():
        runs = []
        # Sin acciones el orden da igual.
        for order in orders if eligible is not nothing else orders[:1]:
            result = run_backtest(
                {ticker: data.prices[ticker] for ticker in order},
                strategy,
                config,
                eligible=eligible,
                cash_fund=fund,
            )
            in_stocks = float(result.stocks_pct.loc[str(start) :].mean())
            extra = {"en_acciones_pct": in_stocks, "operaciones": float(len(result.trades))}
            runs.append(describe(result.equity.loc[str(start) :]) | extra)
        rows[name] = pd.DataFrame(runs).mean().to_dict()
    bearish = (~uptrend.loc[str(start) :]).mean() * 100
    print(f"\n{options.strategy}, {start} → {end}. Días en mercado bajista: {bearish:.0f} %\n")
    print(pd.DataFrame(rows).T.round(2).to_string())


if __name__ == "__main__":
    main()
