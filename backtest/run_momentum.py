"""Backtest de la rotación por momentum con las empresas del S&P 500 de cada momento.

La regla principal es la de `MomentumParams`, fijada antes de ver resultados. Las variantes
NO sirven para elegir la mejor: solo muestran si el resultado depende de un valor concreto.
"""

import random
from dataclasses import replace
from datetime import date, timedelta

import pandas as pd

from broker.backtest.metrics import annual_return, max_drawdown
from broker.backtest.rotation import run_rotation
from broker.backtest.universe_data import UniverseData, load_universe_data
from broker.logging_setup import use_utf8_output
from broker.strategies.short_term.momentum import MomentumParams, momentum, select

START = date(2015, 1, 1)
WARM_UP = timedelta(days=400)  # hacen falta 252 sesiones para el primer cálculo
MAIN = MomentumParams()
VARIANTS = {
    "10 posiciones": replace(MAIN, positions=10),
    "50 posiciones": replace(MAIN, positions=50),
    "6 meses": replace(MAIN, lookback_days=126),
    "revisión trimestral": replace(MAIN, rebalance_days=63),
}
# El día del mes en que se revisa es arbitrario: se prueban varios para medir la suerte.
OFFSETS = range(0, 21, 3)
RANDOM_RUNS = 20


class Lab:
    """Prepara los precios una vez y ejecuta las pruebas."""

    def __init__(self, data: UniverseData) -> None:
        self.members = data.members[list(data.prices)]
        self._all_closes = pd.DataFrame({t: f["close"] for t, f in data.prices.items()})
        self.closes = self._all_closes.reindex(self.members.index)
        opens = pd.DataFrame({t: f["open"] for t, f in data.prices.items()})
        self.opens = opens.reindex(self.members.index)

    def _eligible(self, day: pd.Timestamp) -> pd.Series:
        return self.members.loc[day] & self.closes.loc[day].notna()

    def rotation(self, params: MomentumParams, offset: int = 0) -> pd.Series:
        scores = momentum(self._all_closes, params)
        return run_rotation(
            self.opens,
            self.closes,
            lambda day: select(scores.loc[day], self._eligible(day), params.positions),
            positions=params.positions,
            rebalance_days=params.rebalance_days,
            offset=offset,
        )

    def random_portfolio(self, seed: int) -> pd.Series:
        """Control: igual que la regla principal, pero eligiendo las empresas al azar."""
        generator = random.Random(seed)

        def pick(day: pd.Timestamp) -> list[str]:
            eligible = self._eligible(day)
            return generator.sample(list(eligible.index[eligible]), MAIN.positions)

        return run_rotation(
            self.opens,
            self.closes,
            pick,
            positions=MAIN.positions,
            rebalance_days=MAIN.rebalance_days,
        )


def describe(equity: pd.Series) -> dict[str, float]:
    """Medidas de una curva, en el periodo completo y por mitades."""
    returns = equity.pct_change().dropna()
    middle = equity.index[len(equity) // 2]
    last_year = equity.loc[equity.index[-1] - pd.Timedelta(days=365) :]
    return {
        "anual_pct": annual_return(equity),
        "peor_caida_pct": max_drawdown(equity),
        # Rentabilidad por unidad de riesgo: ganar más arriesgando más no tiene mérito.
        "sharpe": float(returns.mean() / returns.std() * 252**0.5),
        "1a_mitad_pct": annual_return(equity.loc[:middle]),
        "2a_mitad_pct": annual_return(equity.loc[middle:]),
        "ultimo_año_pct": float(last_year.iloc[-1] / last_year.iloc[0] - 1) * 100,
    }


def main() -> None:
    use_utf8_output()
    end = date.today() - timedelta(days=1)
    data = load_universe_data(START, end, WARM_UP)
    lab = Lab(data)

    shifted = pd.DataFrame([describe(lab.rotation(MAIN, offset)) for offset in OFFSETS])
    chance = pd.DataFrame([describe(lab.random_portfolio(seed)) for seed in range(RANDOM_RUNS)])
    rows: dict[str, dict[str, float] | pd.Series] = {
        "S&P 500 (SPY)": describe(data.benchmark),
        "todas a partes iguales": describe(data.equal_weight()),
        "20 al azar (media)": chance.mean(),
        "20 al azar (mejor de cada columna)": chance.max(),
        "MOMENTUM (media)": shifted.mean(),
        "  peor día de revisión": shifted.min(),
        "  mejor día de revisión": shifted.max(),
    }
    for name, params in VARIANTS.items():
        rows[f"variante: {name}"] = describe(lab.rotation(params))
    print(f"\nRotación por momentum, {START} → {end}\n")
    print(pd.DataFrame(rows).T.round(2).to_string())


if __name__ == "__main__":
    main()
