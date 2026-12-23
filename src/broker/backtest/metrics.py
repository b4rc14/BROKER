"""Métricas de un backtest y comparación con comprar y mantener un índice."""

import pandas as pd

from broker.backtest.engine import BacktestResult


def max_drawdown(equity: pd.Series) -> float:
    """Mayor caída desde un máximo, en % (negativo)."""
    return float((equity / equity.cummax() - 1).min() * 100)


def annual_return(equity: pd.Series) -> float:
    """Rentabilidad anual compuesta (CAGR), en %."""
    years = (equity.index[-1] - equity.index[0]).days / 365.25
    total = float(equity.iloc[-1] / equity.iloc[0])
    return (total ** (1 / years) - 1) * 100 if years > 0 else 0.0


def summarize(result: BacktestResult, benchmark_close: pd.Series) -> dict[str, float]:
    """Resumen de la estrategia frente a comprar y mantener el índice en el mismo periodo."""
    equity = result.equity
    benchmark = benchmark_close.loc[equity.index[0] : equity.index[-1]]
    trades = result.trades
    has_trades = not trades.empty
    return {
        "total_return_pct": float(equity.iloc[-1] / equity.iloc[0] - 1) * 100,
        "annual_return_pct": annual_return(equity),
        "max_drawdown_pct": max_drawdown(equity),
        "trades": float(len(trades)),
        "win_rate_pct": float((trades["pnl"] > 0).mean() * 100) if has_trades else 0.0,
        "avg_trade_return_pct": float(trades["return_pct"].mean()) if has_trades else 0.0,
        "benchmark_total_return_pct": float(benchmark.iloc[-1] / benchmark.iloc[0] - 1) * 100,
        "benchmark_annual_return_pct": annual_return(benchmark),
        "benchmark_max_drawdown_pct": max_drawdown(benchmark),
    }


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
