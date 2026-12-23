"""Simulación de los resultados posibles de una compra."""

import hashlib
from dataclasses import dataclass

import numpy as np
import pandas as pd

from broker.backtest.engine import BacktestConfig, run_backtest
from broker.strategies.base import Strategy

# Mínimo de días de histórico para que el muestreo tenga sentido.
MIN_HISTORY_DAYS = 60


@dataclass(frozen=True)
class MonteCarloResult:
    """Qué ha pasado en el conjunto de futuros simulados."""

    target_probability: float  # llega antes al objetivo que al stop
    stop_probability: float  # llega antes al stop que al objetivo
    expected_r: float  # resultado medio, en múltiplos del riesgo (1 = lo que se pierde con el stop)


@dataclass(frozen=True)
class ReplayResult:
    """Qué habría pasado aplicando la misma regla al mismo activo en el pasado."""

    trades: int
    win_rate: float  # fracción de operaciones ganadoras
    average_return_pct: float


def stable_seed(*parts: object) -> int:
    """Semilla que solo depende de sus argumentos.

    Con la misma oportunidad salen siempre los mismos números "aleatorios", así que el
    agente es determinista. No sirve `hash()`, que cambia en cada ejecución de Python.
    """
    text = "|".join(str(part) for part in parts)
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")


def monte_carlo(
    prices: pd.DataFrame,
    *,
    stop: float,
    target: float,
    horizon_days: int,
    seed: int,
    paths: int = 5_000,
) -> MonteCarloResult | None:
    """Simula `paths` futuros mezclando al azar días reales del pasado del activo.

    Cada día simulado copia los movimientos (mínimo, máximo y cierre) de un día real, en
    lugar de suponer una distribución normal, que infravalora las caídas bruscas.
    Devuelve None si no hay histórico suficiente. Limitación: supone que los próximos
    días se parecerán a los del histórico, incluida su tendencia.
    """
    entry = float(prices["close"].iloc[-1])
    if len(prices) <= MIN_HISTORY_DAYS or not stop < entry < target:
        return None

    # Movimientos de cada día respecto al cierre anterior (la primera fila no tiene anterior).
    previous_close = prices["close"].shift(1)
    moves = prices[["low", "high", "close"]].div(previous_close, axis=0).iloc[1:].to_numpy()

    generator = np.random.default_rng(seed)
    sampled = moves[generator.integers(0, len(moves), size=(paths, horizon_days))]
    closes = entry * np.cumprod(sampled[:, :, 2], axis=1)
    day_starts = np.column_stack([np.full(paths, entry), closes[:, :-1]])

    hit_stop = day_starts * sampled[:, :, 0] <= stop
    hit_target = day_starts * sampled[:, :, 1] >= target
    # Primer día en que se toca cada nivel; `horizon_days` significa "nunca".
    first_stop = np.where(hit_stop.any(axis=1), hit_stop.argmax(axis=1), horizon_days)
    first_target = np.where(hit_target.any(axis=1), hit_target.argmax(axis=1), horizon_days)

    # Si se tocan los dos el mismo día no se sabe cuál fue antes: se supone lo peor.
    stopped = (first_stop < horizon_days) & (first_stop <= first_target)
    reached = first_target < first_stop
    # Sin tocar ninguno, se sale al cierre del último día.
    exits = np.where(stopped, stop, np.where(reached, target, closes[:, -1]))
    return MonteCarloResult(
        target_probability=float(reached.mean()),
        stop_probability=float(stopped.mean()),
        expected_r=float(((exits - entry) / (entry - stop)).mean()),
    )


def replay_rule(prices: pd.DataFrame, strategy: Strategy) -> ReplayResult:
    """Repite la estrategia sobre el pasado del activo, con las reglas del backtest."""
    # Una sola posición y capital de sobra: interesa el resultado de cada operación.
    config = BacktestConfig(initial_capital=1_000_000.0, max_positions=1)
    trades = run_backtest({"asset": prices}, strategy, config).trades
    if trades.empty:
        return ReplayResult(trades=0, win_rate=0.0, average_return_pct=0.0)
    return ReplayResult(
        trades=len(trades),
        win_rate=float((trades["pnl"] > 0).mean()),
        average_return_pct=float(trades["return_pct"].mean()),
    )
