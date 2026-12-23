"""Puntuación de una oportunidad de compra, de 0 a 10, con su razonamiento."""

import math
from dataclasses import dataclass
from datetime import date

import pandas as pd

from broker.analysis.news import assess_news
from broker.analysis.simulation import monte_carlo, replay_rule, stable_seed
from broker.data.events import CompanyEvents
from broker.strategies.base import Strategy

# Peso de cada componente en la puntuación final (suman 1).
WEIGHTS: dict[str, float] = {
    "simulation": 0.35,
    "replay": 0.20,
    "reward_risk": 0.15,
    "liquidity": 0.15,
    "news": 0.15,
}
# Operaciones "imaginarias" de resultado neutro que se suman a la repetición histórica, para
# que dos o tres aciertos por casualidad no disparen la puntuación.
REPLAY_PRIOR_TRADES = 10
# Volumen negociado al día (en dólares): por debajo del mínimo no se opera.
MIN_DOLLAR_VOLUME = 5_000_000.0
FULL_DOLLAR_VOLUME = 500_000_000.0
LIQUIDITY_WINDOW = 20


@dataclass(frozen=True)
class Analysis:
    """Resultado del análisis de una oportunidad."""

    score: float
    components: dict[str, float]  # puntuación de cada componente (0 a 10)
    details: tuple[str, ...]  # explicación legible, para el diario
    vetoes: tuple[str, ...]  # motivos que descartan la compra aunque la puntuación sea alta

    def rejection(self, min_score: float) -> str | None:
        """Motivo para descartar la oportunidad, o None si supera el análisis."""
        if self.vetoes:
            return "análisis: " + "; ".join(self.vetoes)
        if self.score < min_score:
            return f"análisis: puntuación {self.score:.1f} inferior al mínimo {min_score:.1f}"
        return None


def analyze(
    *,
    ticker: str,
    prices: pd.DataFrame,
    stop: float,
    target: float,
    strategy: Strategy,
    events: CompanyEvents | None,
    today: date,
) -> Analysis:
    """Puntúa la compra de `ticker` al último cierre de `prices`.

    `prices` solo debe llegar hasta el día de la señal: así es imposible usar el futuro.
    """
    close = float(prices["close"].iloc[-1])
    components: dict[str, float] = {}
    details: list[str] = []
    vetoes: list[str] = []

    # 1) Simulación: un resultado esperado de 0 vale 5 puntos; ganar media vez el riesgo, 10.
    simulated = monte_carlo(
        prices,
        stop=stop,
        target=target,
        horizon_days=strategy.max_holding_days,
        seed=stable_seed(ticker, prices.index[-1].date(), strategy.name),
    )
    if simulated is None:
        components["simulation"] = 0.0
        vetoes.append("histórico insuficiente o niveles no válidos para simular")
    else:
        components["simulation"] = _clip(5 + 10 * simulated.expected_r)
        details.append(
            f"simulación: objetivo {simulated.target_probability:.0%}, "
            f"stop {simulated.stop_probability:.0%}, media {simulated.expected_r:+.2f}R"
        )

    # 2) Repetición histórica: cada 1 % de ganancia media por operación suma 2,5 puntos.
    replay = replay_rule(prices, strategy)
    shrunk = replay.average_return_pct * replay.trades / (replay.trades + REPLAY_PRIOR_TRADES)
    components["replay"] = _clip(5 + 2.5 * shrunk)
    details.append(
        f"misma regla en el pasado: {replay.trades} operaciones, "
        f"{replay.win_rate:.0%} ganadoras, media {replay.average_return_pct:+.2f} %"
    )

    # 3) Beneficio/riesgo: ganar el triple de lo que se arriesga es un 10.
    reward_risk = (target - close) / (close - stop) if stop < close else 0.0
    components["reward_risk"] = _clip(reward_risk / 3 * 10)
    details.append(f"beneficio/riesgo: {reward_risk:.1f}")

    # 4) Liquidez, en escala logarítmica (de 5 a 50 millones importa tanto como de 50 a 500).
    recent = prices.tail(LIQUIDITY_WINDOW)
    dollar_volume = float((recent["close"] * recent["volume"]).mean())
    # Escrito como `not >=` para que un NaN también cuente como falta de liquidez.
    if not dollar_volume >= MIN_DOLLAR_VOLUME:
        components["liquidity"] = 0.0
        vetoes.append("liquidez insuficiente")
    else:
        span = math.log(FULL_DOLLAR_VOLUME / MIN_DOLLAR_VOLUME)
        components["liquidity"] = _clip(10 * math.log(dollar_volume / MIN_DOLLAR_VOLUME) / span)
        details.append(f"liquidez: {dollar_volume / 1e6:.0f} M$ al día")

    # 5) Noticias y eventos.
    news = assess_news(events, today)
    components["news"] = news.score
    details.append(news.detail)
    if news.veto:
        vetoes.append(news.veto)

    score = sum(WEIGHTS[name] * value for name, value in components.items())
    return Analysis(round(score, 2), components, tuple(details), tuple(vetoes))


def _clip(value: float) -> float:
    """Limita un valor al rango de puntuación, de 0 a 10."""
    return min(10.0, max(0.0, value))
