"""Estudio de los fallos: en qué condiciones ganan y pierden las señales de una estrategia."""

import math
from collections.abc import Mapping

import numpy as np
import pandas as pd

from broker.backtest.engine import BacktestConfig, run_backtest
from broker.signals.indicators import atr, relative_volume, rsi, sma
from broker.strategies.base import Strategy

# Condiciones que se estudian. Todas se conocen antes de comprar.
CONDITIONS: dict[str, str] = {
    "market_trend": "S&P 500 sobre su media de 200 (%)",
    "market_volatility": "Volatilidad del S&P 500, 20 días (%)",
    "signals_that_day": "Señales el mismo día",
    "relative_volume": "Volumen relativo",
    "rsi": "RSI",
    "atr_pct": "Movimiento diario normal, ATR (%)",
    "stock_trend": "Acción sobre su media de 200 (%)",
    "rise_12m": "Subida en 12 meses sin el último (%)",
    "gap": "Salto en la apertura de compra (%)",
}


def all_trades(
    prices: Mapping[str, pd.DataFrame], strategy: Strategy, eligible: Mapping[str, pd.Series]
) -> pd.DataFrame:
    """Operaciones de todas las señales, como si siempre hubiera hueco y dinero.

    Usa el motor normal (mismas salidas y comisiones) con un hueco por empresa. Así no se pierden
    señales por el azar de cuál se compra antes.
    """
    config = BacktestConfig(initial_capital=1e12, max_positions=len(prices))
    return run_backtest(prices, strategy, config, eligible).trades


def add_conditions(
    trades: pd.DataFrame, prices: Mapping[str, pd.DataFrame], benchmark: pd.Series
) -> pd.DataFrame:
    """Añade a cada operación sus condiciones y lo que hizo el S&P 500 mientras duró.

    Las condiciones son las del cierre de la señal (la sesión anterior a la compra), salvo el
    salto, que se conoce en la apertura.
    """
    market = pd.DataFrame(
        {
            "market_trend": (benchmark / sma(benchmark, 200) - 1) * 100,
            "market_volatility": benchmark.pct_change().rolling(20).std() * math.sqrt(252) * 100,
        }
    ).shift(1)
    parts = []
    for ticker, group in trades.groupby("ticker"):
        frame = prices[str(ticker)]
        close = frame["close"]
        known = pd.DataFrame(
            {
                "relative_volume": relative_volume(frame["volume"]),
                "rsi": rsi(close),
                "atr_pct": atr(frame) / close * 100,
                "stock_trend": (close / sma(close, 200) - 1) * 100,
                "rise_12m": (close.shift(21) / close.shift(252) - 1) * 100,
            }
        ).shift(1)
        known["gap"] = (frame["open"] / close.shift(1) - 1) * 100
        parts.append(group.join(known, on="entry_date"))
    result = pd.concat(parts).join(market, on="entry_date").sort_values("entry_date")
    result["signals_that_day"] = result.groupby("entry_date")["ticker"].transform("size")
    # Cierre anterior a la compra → cierre del día de la venta.
    start = benchmark.shift(1).reindex(result["entry_date"]).to_numpy()
    end = benchmark.reindex(result["exit_date"]).to_numpy()
    result["market_return_pct"] = (end / start - 1) * 100
    return result.reset_index(drop=True)


def summarize(trades: pd.DataFrame) -> dict[str, float]:
    """Acierto y ganancia media, y el acierto que haría falta para no perder."""
    returns = trades["return_pct"]
    win = float(returns[returns > 0].mean())
    loss = float(-returns[returns <= 0].mean())
    return {
        "operaciones": len(returns),
        "acierto_pct": float((returns > 0).mean() * 100),
        "acierto_minimo_pct": loss / (win + loss) * 100,
        "gana_pct": win,
        "pierde_pct": loss,
        "media_pct": float(returns.mean()),
        "mercado_pct": float(trades["market_return_pct"].mean()),
    }


def compare_thirds(trades: pd.DataFrame, condition: str) -> dict[str, float]:
    """Divide las operaciones en tres grupos iguales y compara el tercio alto con el bajo."""
    data = trades.dropna(subset=[condition])
    # Por puesto y no por valor: así los tres grupos son iguales aunque haya valores repetidos.
    ranks = data[condition].rank(method="average", pct=True)
    low, high = data[ranks <= 1 / 3], data[ranks > 2 / 3]
    middle = data[(ranks > 1 / 3) & (ranks <= 2 / 3)]
    return {
        "bajo_hasta": float(low[condition].max()),
        "alto_desde": float(high[condition].min()),
        "acierto_bajo": float((low["return_pct"] > 0).mean() * 100),
        "acierto_alto": float((high["return_pct"] > 0).mean() * 100),
        "media_bajo": float(low["return_pct"].mean()),
        "media_medio": float(middle["return_pct"].mean()),
        "media_alto": float(high["return_pct"].mean()),
        "diferencia": float(high["return_pct"].mean() - low["return_pct"].mean()),
        "t": clustered_t(low, high),
    }


def clustered_t(low: pd.DataFrame, high: pd.DataFrame) -> float:
    """Diferencia de medias dividida entre su error (|t| grande = difícil que sea azar).

    Las operaciones de un mismo mes suben y bajan juntas, así que no son pruebas independientes:
    el error se calcula por meses y no por operaciones.
    """
    errors = []
    for group, sign in ((low, -1), (high, 1)):
        returns = group["return_pct"]
        months = pd.DatetimeIndex(group["entry_date"]).to_period("M")
        errors.append(
            pd.Series((sign * (returns - returns.mean()) / len(returns)).to_numpy(), index=months)
        )
    by_month = pd.concat(errors).groupby(level=0).sum()
    error = float(np.sqrt((by_month**2).sum()))
    difference = float(high["return_pct"].mean() - low["return_pct"].mean())
    return difference / error if error > 0 else math.nan
