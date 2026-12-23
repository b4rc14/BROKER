"""Backtest de la estrategia de largo plazo con las empresas del S&P 500 de cada momento.

En cada fecha solo se usan los resultados que ya se habían presentado a la SEC. La regla principal
es la de `FundamentalParams`, fijada antes de ver resultados. Las variantes NO sirven para elegir
la mejor: solo muestran si el resultado depende de un valor concreto.

El límite por sector se añadió después de la primera prueba. Las empresas que ya no están en el
índice no tienen sector conocido y no cuentan para el límite.

La primera vez descarga los resultados y los cierres de unas 600 empresas (unos minutos).
"""

import random
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from broker.backtest.metrics import describe
from broker.backtest.rotation import run_rotation
from broker.backtest.universe_data import UniverseData, load_universe_data
from broker.data.errors import DataSourceError
from broker.data.fundamentals import Fundamentals, fundamentals_history, latest
from broker.data.market_value import MarketCloseSource, shares_today
from broker.data.sectors import load_sectors
from broker.data.sources.sec import SecFactsSource
from broker.logging_setup import use_utf8_output
from broker.strategies.long_term.fundamental import Company, FundamentalParams, choose_portfolio

START = date(2015, 1, 1)
WARM_UP = timedelta(days=400)  # para la media de 200 sesiones del primer día
MAIN = FundamentalParams()
NO_SECTOR_LIMIT = replace(MAIN, max_per_sector=MAIN.positions)  # la regla de la primera prueba
VARIANTS = {
    "10 posiciones": replace(MAIN, positions=10),
    "40 posiciones": replace(MAIN, positions=40),
    "revisión trimestral": replace(MAIN, review_days=63),
    "sin límite de PER": replace(MAIN, max_buy_pe=1e9, max_hold_pe=1e9),
    "sin tendencia": replace(MAIN, trend_window=1),  # ver `Lab.companies`
}
# El día en que se revisa es arbitrario: se prueban varios para medir la suerte.
OFFSETS = range(0, 21, 3)
RANDOM_RUNS = 20

# Recibe lo que se puede comprar ese día y lo que ya se tiene, y devuelve la cartera nueva.
Chooser = Callable[[dict[str, Company], list[str]], list[str]]


@dataclass(frozen=True)
class CompanyData:
    """Resultados y valor en bolsa de una empresa."""

    history: list[Fundamentals]
    closes: pd.Series  # sin ajustar por dividendos, en acciones de hoy
    splits: pd.Series


def load_company(
    ticker: str, facts: SecFactsSource, closes: MarketCloseSource, start: date, end: date
) -> CompanyData | None:
    try:
        history = fundamentals_history(facts.get_facts(ticker))
        frame = closes.get(ticker, start, end)
    except DataSourceError:
        return None
    return CompanyData(history, frame["close"], frame["split"]) if history else None


class Lab:
    """Prepara los datos una vez y ejecuta las pruebas."""

    def __init__(self, data: UniverseData, end: date) -> None:
        facts = SecFactsSource(Path("data/fundamentals"))
        market = MarketCloseSource(Path("data/closes"))
        with ThreadPoolExecutor(max_workers=5) as pool:
            loaded = pool.map(
                lambda ticker: load_company(ticker, facts, market, START - WARM_UP, end),
                data.prices,
            )
            self.data = {t: item for t, item in zip(data.prices, loaded, strict=True) if item}
        self.sectors = load_sectors(Path("data/universe"))
        self.index_members = data.members
        self.members = data.members[list(self.data)]
        self._all_closes = pd.DataFrame({t: data.prices[t]["close"] for t in self.data})
        self.closes = self._all_closes.reindex(self.members.index)
        opens = pd.DataFrame({t: data.prices[t]["open"] for t in self.data})
        self.opens = opens.reindex(self.members.index)
        self._cache: dict[tuple[pd.Timestamp, int], dict[str, Company]] = {}

    def companies(self, day: pd.Timestamp, params: FundamentalParams) -> dict[str, Company]:
        """Empresas del índice con precio y resultados recientes, con lo que se sabía ese día."""
        key = (day, params.trend_window)
        if key in self._cache:
            return self._cache[key]
        prices = self.closes.loc[day]
        window = self._all_closes.loc[:day].tail(params.trend_window)
        # Con una ventana de 1 la condición de tendencia se cumple siempre.
        trends = window.mean() if params.trend_window > 1 else prices * 0
        complete = window.notna().sum() >= params.trend_window * 0.95
        result: dict[str, Company] = {}
        for ticker in self.members.columns[self.members.loc[day] & prices.notna()]:
            item = self.data[ticker]
            found = latest(item.history, day.date())
            if found is None or (day.date() - found.period_end).days > params.max_age_days:
                continue
            # El último conocido: Yahoo tarda a veces en publicar el cierre más reciente.
            known = item.closes.loc[:day]
            if known.empty:
                continue
            shares = shares_today(found.shares, found.shares_filed, item.splits)
            result[ticker] = Company(
                fundamentals=found,
                market_value=shares * float(known.iloc[-1]),
                price=float(prices[ticker]),
                trend=float(trends[ticker]) if complete[ticker] else float("nan"),
                sector=self.sectors.get(ticker, ""),
            )
        self._cache[key] = result
        return result

    def run(self, params: FundamentalParams, choose: Chooser, offset: int = 0) -> pd.Series:
        """Curva de la cartera. Apunta en `changes` y `sizes` cuánto rota y cuántas empresas hay."""
        held: list[str] = []
        self.changes: list[int] = []
        self.sizes: list[int] = []

        def select(day: pd.Timestamp) -> list[str]:
            nonlocal held
            chosen = choose(self.companies(day, params), held)
            self.changes.append(len(set(chosen) - set(held)))
            self.sizes.append(len(chosen))
            held = chosen
            return chosen

        return run_rotation(
            self.opens,
            self.closes,
            select,
            positions=params.positions,
            rebalance_days=params.review_days,
            offset=offset,
        )

    def strategy(self, params: FundamentalParams, offset: int = 0) -> pd.Series:
        return self.run(
            params, lambda companies, held: choose_portfolio(companies, held, params), offset
        )

    def random_portfolio(self, seed: int) -> pd.Series:
        """Control: 20 empresas al azar que se mantienen mientras sigan en el índice."""
        generator = random.Random(seed)

        def choose(companies: dict[str, Company], held: list[str]) -> list[str]:
            kept = [ticker for ticker in held if ticker in companies]
            others = sorted(set(companies) - set(kept))
            return kept + generator.sample(others, min(len(others), MAIN.positions - len(kept)))

        return self.run(MAIN, choose)

    def equal_weight(self) -> pd.Series:
        """Todas las empresas de la prueba a partes iguales: mide el sesgo de los datos."""
        returns = self.closes.pct_change(fill_method=None).where(self.members)
        return (1 + returns.mean(axis=1).fillna(0)).cumprod()

    def coverage(self) -> pd.Series:
        """Porcentaje del índice con precio y resultados recientes, por año."""
        days = self.members.index[::63]
        found = pd.Series({day: len(self.companies(day, MAIN)) for day in days})
        total = self.index_members.loc[days].sum(axis=1)
        return (found / total * 100).groupby(pd.DatetimeIndex(days).year).mean()


def main() -> None:
    use_utf8_output()
    end = date.today() - timedelta(days=1)
    data = load_universe_data(START, end, WARM_UP)
    lab = Lab(data, end)
    print(f"\n{len(lab.data)} empresas con precios y resultados. Parte cubierta del índice:")
    print(lab.coverage().round(0).astype(int).to_frame("%").T.to_string())

    shifted, changes, sizes = [], [], []
    for offset in OFFSETS:
        shifted.append(describe(lab.strategy(MAIN, offset)))
        changes += lab.changes
        sizes += lab.sizes
    main_runs = pd.DataFrame(shifted)
    chance = pd.DataFrame([describe(lab.random_portfolio(seed)) for seed in range(RANDOM_RUNS)])
    free = pd.DataFrame([describe(lab.strategy(NO_SECTOR_LIMIT, day)) for day in OFFSETS])
    rows: dict[str, dict[str, float] | pd.Series] = {
        "S&P 500 (SPY)": describe(data.benchmark),
        "todas a partes iguales": describe(lab.equal_weight()),
        "20 al azar (media)": chance.mean(),
        "20 al azar (mejor de cada columna)": chance.max(),
        "LARGO PLAZO (media)": main_runs.mean(),
        "  peor día de revisión": main_runs.min(),
        "  mejor día de revisión": main_runs.max(),
        "sin límite por sector (media)": free.mean(),
    }
    for name, params in VARIANTS.items():
        rows[f"variante: {name}"] = describe(lab.strategy(params))
    print(f"\nEstrategia de largo plazo, {START} → {end}\n")
    print(pd.DataFrame(rows).T.round(2).to_string())
    average = sum(sizes) / len(sizes)
    per_review = sum(changes) / len(changes)
    print(f"\nPosiciones de media: {average:.1f}. Compras nuevas por revisión: {per_review:.1f}")


if __name__ == "__main__":
    main()
