"""Motor de backtesting: simula una estrategia sobre varios activos con un capital común."""

from dataclasses import dataclass

import pandas as pd

from broker.capital.sizing import shares_to_buy
from broker.strategies.base import Strategy


@dataclass(frozen=True)
class BacktestConfig:
    """Supuestos de la simulación."""

    initial_capital: float = 10_000.0
    risk_per_trade: float = 0.01  # parte del capital que se arriesga en cada operación
    max_positions: int = 10
    commission_rate: float = 0.001  # comisión sobre el importe de cada orden
    slippage_rate: float = 0.0005  # cada orden se ejecuta un poco peor que el precio teórico


@dataclass
class _Position:
    ticker: str
    entry_date: pd.Timestamp
    entry_price: float
    shares: int
    stop: float
    target: float
    days_held: int = 0


@dataclass(frozen=True)
class BacktestResult:
    """Operaciones cerradas y valor de la cartera al cierre de cada día."""

    trades: pd.DataFrame
    equity: pd.Series


def position_size(
    equity: float, price: float, stop: float, cash: float, config: BacktestConfig
) -> int:
    """Acciones a comprar: limitadas por el riesgo, por el hueco de cartera y por el efectivo."""
    # Usa la misma fórmula que el agente en real, para que el backtest sea representativo.
    return shares_to_buy(
        equity=equity,
        cash=cash,
        price=price,
        stop=stop,
        risk_per_trade=config.risk_per_trade,
        max_position_pct=1 / config.max_positions,
        commission_rate=config.commission_rate,
    )


def run_backtest(
    prices: dict[str, pd.DataFrame],
    strategy: Strategy,
    config: BacktestConfig | None = None,
) -> BacktestResult:
    """Recorre los días en orden. Las señales de un cierre se compran en la apertura siguiente."""
    config = config or BacktestConfig()
    signals = {ticker: strategy.signals(frame) for ticker, frame in prices.items()}
    dates = sorted(set().union(*(frame.index for frame in prices.values())))
    cash = config.initial_capital
    last_equity = config.initial_capital
    positions: dict[str, _Position] = {}
    pending: list[tuple[str, float, float]] = []
    trades: list[dict[str, object]] = []
    equity: dict[pd.Timestamp, float] = {}
    for day in dates:
        # 1) Compras pendientes de la señal de ayer, a la apertura de hoy.
        for ticker, stop, target in pending:
            bars = prices[ticker]
            if day not in bars.index or ticker in positions:
                continue
            if len(positions) >= config.max_positions:
                break
            price = _value(bars, day, "open") * (1 + config.slippage_rate)
            shares = position_size(last_equity, price, stop, cash, config)
            if shares == 0:
                continue
            cash -= shares * price * (1 + config.commission_rate)
            positions[ticker] = _Position(ticker, day, price, shares, stop, target)
        pending = []
        # 2) Salidas de las posiciones abiertas.
        for ticker in list(positions):
            bars = prices[ticker]
            if day not in bars.index:
                continue
            position = positions[ticker]
            position.days_held += 1
            exit_ = _exit(position, bars.loc[day], strategy.max_holding_days)
            if exit_ is None:
                continue
            exit_price, reason = exit_
            exit_price *= 1 - config.slippage_rate
            cash += position.shares * exit_price * (1 - config.commission_rate)
            trades.append(_trade_record(position, day, exit_price, reason, config))
            del positions[ticker]
        # 3) Señales al cierre de hoy: se comprarán mañana.
        for ticker, frame in signals.items():
            if day in frame.index and ticker not in positions and _value(frame, day, "entry"):
                pending.append((ticker, _value(frame, day, "stop"), _value(frame, day, "target")))
        # 4) Valor de la cartera al cierre.
        invested = sum(
            position.shares * float(prices[ticker]["close"].loc[:day].iloc[-1])
            for ticker, position in positions.items()
        )
        last_equity = cash + invested
        equity[day] = last_equity
    return BacktestResult(trades=pd.DataFrame(trades), equity=pd.Series(equity, name="equity"))


def _value(frame: pd.DataFrame, day: pd.Timestamp, column: str) -> float:
    """Valor numérico de la celda (día, columna)."""
    return float(frame[column].loc[day])


def _exit(position: _Position, bar: pd.Series, max_holding_days: int) -> tuple[float, str] | None:
    """Precio y motivo de salida del día, o None si la posición sigue abierta."""
    open_, high, low, close = (float(bar[column]) for column in ("open", "high", "low", "close"))
    if low <= position.stop:
        return min(open_, position.stop), "stop"
    if high >= position.target:
        return max(open_, position.target), "target"
    if position.days_held >= max_holding_days:
        return close, "time"
    return None


def _trade_record(
    position: _Position, day: pd.Timestamp, exit_price: float, reason: str, config: BacktestConfig
) -> dict[str, object]:
    cost = position.shares * position.entry_price * (1 + config.commission_rate)
    proceeds = position.shares * exit_price * (1 - config.commission_rate)
    return {
        "ticker": position.ticker,
        "entry_date": position.entry_date,
        "entry_price": position.entry_price,
        "exit_date": day,
        "exit_price": exit_price,
        "shares": position.shares,
        "reason": reason,
        "pnl": proceeds - cost,
        "return_pct": (proceeds / cost - 1) * 100,
    }
