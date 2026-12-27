"""Backtest de los líderes mundiales: S&P 500 de cada momento más unas 110 empresas extranjeras.

Uso: `run_world_leaders.py [--start 2015-01-01] [--end 2026-12-24] [--only-home]`.

Antes de 2015 hay que usar `--only-home`: la lista de extranjeras es de 2014 y haría trampa.

Cómo se llegó a esta regla y qué se decidió antes de mirar cada periodo está en docs/LIDERES.md.
Las variantes solo enseñan de qué depende el resultado; no sirven para elegir la mejor. La primera
vez descarga unas 850 empresas (varios minutos).
"""

import argparse
import logging
import random
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from broker.backtest.holdings import HoldingsConfig, HoldingsResult, run_holdings
from broker.backtest.metrics import describe
from broker.backtest.universe_data import BENCHMARK, load_universe_data
from broker.data.cache import CachedPriceSource
from broker.data.errors import DataSourceError
from broker.data.market_value import MarketCloseSource
from broker.data.sectors import load_sectors
from broker.data.sources.yahoo import YahooPriceSource
from broker.data.world import WORLD
from broker.logging_setup import use_utf8_output
from broker.strategies.long_term.leaders import (
    HOME,
    LeadersParams,
    Profile,
    choose_leaders,
    leader_scores,
    most_traded,
)

WARM_UP = timedelta(days=520)  # para la subida de 12 meses del primer día
STARTS = range(0, 24 * 21, 21)  # el mes en que se empieza es arbitrario: se prueban 24
RANDOM_RUNS = 48
MAIN = LeadersParams()


class Lab:
    """Prepara los datos una vez y ejecuta las pruebas."""

    def __init__(self, start: date, end: date, only_home: bool) -> None:
        data = load_universe_data(start, end, WARM_UP)
        source = CachedPriceSource(YahooPriceSource(), Path("data/prices"))
        # Carpeta propia: en `data/closes` puede haber archivos antiguos con menos años.
        real_closes = MarketCloseSource(Path("data/closes/full"))
        abroad = {} if only_home else WORLD

        def fetch(ticker: str) -> pd.DataFrame | None:
            try:
                return source.get_daily_prices(ticker, start - WARM_UP, end)
            except DataSourceError:
                return None

        def fetch_money(ticker: str) -> pd.Series | None:
            # Con el precio ajustado por dividendos parecería que se negociaba menos dinero.
            try:
                close = real_closes.get(ticker, start - WARM_UP, end)["close"]
            except DataSourceError:
                return None
            return close * prices[ticker]["volume"]

        with ThreadPoolExecutor(max_workers=5) as pool:
            world = dict(zip(abroad, pool.map(fetch, abroad), strict=True))
        prices = data.prices | {t: frame for t, frame in world.items() if frame is not None}
        with ThreadPoolExecutor(max_workers=5) as pool:
            money = dict(zip(prices, pool.map(fetch_money, prices), strict=True))
        self.fund = source.get_daily_prices(BENCHMARK, start - WARM_UP, end)
        days = self.fund.index
        self.closes = pd.DataFrame({t: f["close"] for t, f in prices.items()}).reindex(days)
        self.opens = pd.DataFrame({t: f["open"] for t, f in prices.items()}).reindex(days)
        sectors = load_sectors(Path("data/universe"))
        self.profiles = {
            t: Profile(WORLD[t].country, WORLD[t].sector)
            if t in abroad
            else Profile(HOME, sectors.get(t, ""))
            for t in prices
        }
        # Las del S&P 500 solo se compran mientras están en el índice; las extranjeras, siempre.
        self.members = pd.DataFrame(
            {
                t: pd.Series(True, days)
                if t in abroad
                else data.members[t].reindex(days, fill_value=False)
                for t in prices
            }
        )
        traded = pd.DataFrame({t: m for t, m in money.items() if m is not None})
        self.money = traded.reindex(index=days, columns=self.closes.columns).where(self.closes > 0)
        self.first = int(days.searchsorted(pd.Timestamp(start)))
        self.foreign = pd.Series({t: t in abroad for t in prices})

    def scores(
        self, params: LeadersParams, only: Sequence[str] | None = None, chance: bool = False
    ) -> pd.DataFrame:
        """Puntuación de las que se pueden comprar cada día. `only` limita las empresas."""
        # Al azar se admite cualquiera de las que más dinero mueven, esté o no en tendencia.
        scores = self.closes * 0 + 1 if chance else leader_scores(self.closes, params)
        scores = scores.where(most_traded(self.money, self.members, self.profiles, params))
        return scores if only is None else scores[list(only)]

    def run(
        self,
        params: LeadersParams,
        scores: pd.DataFrame,
        shift: int,
        *,
        with_fund: bool = True,
        seed: int | None = None,
    ) -> HoldingsResult:
        """Una prueba. Con `seed` se elige al azar en vez de por puntuación."""
        generator = random.Random(seed)

        def choose(day: pd.Timestamp, kept: list[str], leaving: list[str]) -> list[str]:
            today = scores.loc[day].dropna().drop([*kept, *leaving], errors="ignore")
            ranking = list(today.sort_values(ascending=False, kind="stable").index)
            if seed is not None:
                generator.shuffle(ranking)
            return choose_leaders(ranking, kept, self.profiles, params)

        return run_holdings(
            self.opens,
            self.closes,
            choose,
            HoldingsConfig(params.positions, params.review_days, params.max_days, params.target),
            start=self.closes.index[self.first + shift],
            fund=self.fund if with_fund else None,
        )

    def average(
        self, params: LeadersParams, only: Sequence[str] | None = None, with_fund: bool = True
    ) -> pd.DataFrame:
        """Las 24 fechas de inicio, una por fila."""
        scores = self.scores(params, only)
        runs = [self.run(params, scores, shift, with_fund=with_fund) for shift in STARTS]
        return pd.DataFrame([run.summary() for run in runs])

    def by_chance(self, params: LeadersParams, only: Sequence[str] | None = None) -> pd.DataFrame:
        """Control: mismas ventas, mismos topes y mismo fondo, con empresas al azar."""
        scores = self.scores(params, only, chance=True)
        runs = [
            self.run(params, scores, STARTS[number % len(STARTS)], seed=number)
            for number in range(RANDOM_RUNS)
        ]
        return pd.DataFrame([run.summary() for run in runs])


def main() -> None:
    use_utf8_output()
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", type=date.fromisoformat, default=date(2015, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date.today() - timedelta(days=1))
    parser.add_argument("--only-home", action="store_true", help="solo empresas del S&P 500")
    options = parser.parse_args()
    lab = Lab(options.start, options.end, options.only_home)
    params = replace(MAIN, max_home=MAIN.positions) if options.only_home else MAIN
    home = [t for t, foreign in lab.foreign.items() if not foreign]
    alone = replace(MAIN, max_home=MAIN.positions)

    leaders = lab.average(params)
    index = pd.DataFrame(
        [describe(lab.fund["close"].iloc[lab.first + shift :]) for shift in STARTS]
    )
    rows: dict[str, pd.Series] = {
        "S&P 500 (SPY)": index[["anual_pct", "peor_caida_pct", "sharpe"]].mean(),
        "LÍDERES MUNDIALES (media)": leaders.mean(),
        "  mínimo de cada columna": leaders.min(),
        "  máximo de cada columna": leaders.max(),
        "  sin el fondo": lab.average(params, with_fund=False).mean(),
        "  vendiendo al 25 %": lab.average(replace(params, target=0.25)).mean(),
        "Al azar, mismas ventas y topes": lab.by_chance(params).mean(),
    }
    if not options.only_home:
        rows["Solo empresas del S&P 500"] = lab.average(alone, only=home).mean()
        rows["Al azar, solo S&P 500"] = lab.by_chance(alone, only=home).mean()
    first, last = lab.closes.index[lab.first].date(), lab.closes.index[-1].date()
    print(f"\n{len(lab.profiles)} empresas ({lab.foreign.sum()} extranjeras), {first} → {last}")
    print(pd.DataFrame(rows).T.round(2).to_string())
    better = int((leaders["anual_pct"] > index["anual_pct"]).sum())
    print(f"\nSupera al S&P 500 en {better} de {len(STARTS)} fechas de inicio")

    scores = lab.scores(params)
    trades = pd.concat([lab.run(params, scores, shift).trades for shift in STARTS])
    print("\nCompras por sector y por país (%):")
    for field in ("sector", "country"):
        labels = trades["ticker"].map(
            lambda t, f=field: getattr(lab.profiles[t], f) or "(sin dato)"
        )
        print((labels.value_counts(normalize=True) * 100).round(1).head(12).to_string(), "\n")

    # Las mejores de hoy con los topes, como si se llenara la cartera de golpe.
    ranking = scores.iloc[-1].dropna()
    ordered = list(ranking.sort_values(ascending=False).index)
    whole = replace(params, buys_per_review=params.positions)
    print(f"Las primeras de la lista hoy ({last}):")
    for ticker in choose_leaders(ordered, [], lab.profiles, whole):
        profile = lab.profiles[ticker]
        name = WORLD[ticker].name if lab.foreign[ticker] else ticker
        print(f"  {ticker:6} {name:24} {profile.country:14} {profile.sector}")


if __name__ == "__main__":
    main()
