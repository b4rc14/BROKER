"""Motor de backtesting: simula una estrategia sobre varios activos con un capital común."""

import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

from broker.backtest.cash_fund import CashFund, FundAccount
from broker.capital.sizing import shares_to_buy
from broker.strategies.base import Strategy


@dataclass(frozen=True)
class BacktestConfig:
    """Supuestos de la simulación."""

    initial_capital: float = 10_000.0
    risk_per_trade: float = 0.01  # parte del capital que se arriesga en cada operación
    max_positions: int = 10
    # Parte del capital con la que trabaja la estrategia. El riesgo y el tamaño de cada posición se
    # calculan sobre esa parte, igual que hace el agente con el reparto entre corto y largo plazo.
    strategy_share: float = 1.0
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
    stocks_pct: pd.Series  # parte del capital en acciones al cierre de cada día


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
    prices: Mapping[str, pd.DataFrame],
    strategy: Strategy,
    config: BacktestConfig | None = None,
    eligible: Mapping[str, pd.Series] | None = None,
    cash_fund: CashFund | None = None,
) -> BacktestResult:
    """Recorre los días en orden. Las señales de un cierre se compran en la apertura siguiente.

    `eligible` indica, por activo y día, si se puede comprar (p. ej. si ese día estaba en el
    S&P 500). Sin él se puede comprar siempre. No afecta a las ventas.
    `cash_fund` invierte en un fondo el dinero que no está en acciones.
    Si hay más señales que huecos en la cartera, se compran en el orden de `prices`.
    """
    config = config or BacktestConfig()
    tickers = list(prices)
    dates = pd.DatetimeIndex(sorted(set().union(*(frame.index for frame in prices.values()))))
    market = _Market.build(prices, strategy, dates, eligible)

    cash = config.initial_capital
    last_equity = config.initial_capital
    positions: dict[int, _Position] = {}  # por número de columna en `market`
    pending: list[int] = []
    trades: list[dict[str, object]] = []
    equity: list[float] = []
    stocks: list[float] = []
    fund = None
    if cash_fund is not None:
        fund = FundAccount(cash_fund, dates, config.commission_rate + config.slippage_rate)
    for row, day in enumerate(dates):
        # 1) Compras pendientes de la señal de ayer, a la apertura de hoy.
        # El dinero del fondo cuenta como disponible: se vende lo que haga falta.
        redeemable = fund.available(row) if fund else 0.0
        budget = last_equity * config.strategy_share
        in_stocks = sum(
            position.shares * float(market.last_close[max(row - 1, 0), column])
            for column, position in positions.items()
        )
        for column in pending:
            if math.isnan(market.close[row, column]):
                continue
            if len(positions) >= config.max_positions:
                break
            stop, target = market.stop[row - 1, column], market.target[row - 1, column]
            price = float(market.open[row, column]) * (1 + config.slippage_rate)
            money = cash + redeemable
            if config.strategy_share < 1:
                money = min(money, budget - in_stocks)
            shares = position_size(budget, price, stop, money, config)
            if shares == 0:
                continue
            cash -= shares * price * (1 + config.commission_rate)
            in_stocks += shares * price
            positions[column] = _Position(tickers[column], day, price, shares, stop, target)
        if fund:
            cash = fund.rebalance(row, cash, last_equity)
        # 2) Salidas de las posiciones abiertas.
        for column in list(positions):
            position = positions[column]
            exit_: tuple[float, str] | None
            if row > market.last_row[column]:
                # Ha dejado de cotizar (compra de la empresa, quiebra…): se liquida al último
                # precio. Si no, el dinero se quedaría bloqueado hasta el final.
                exit_ = float(market.last_close[row, column]), "delisted"
            elif math.isnan(market.close[row, column]):
                continue
            else:
                position.days_held += 1
                bar = (
                    float(market.open[row, column]),
                    float(market.high[row, column]),
                    float(market.low[row, column]),
                    float(market.close[row, column]),
                )
                exit_ = _exit(position, bar, strategy.max_holding_days)
            if exit_ is None:
                continue
            exit_price, reason = exit_
            exit_price *= 1 - config.slippage_rate
            cash += position.shares * exit_price * (1 - config.commission_rate)
            trades.append(_trade_record(position, day, exit_price, reason, config))
            del positions[column]
        # 3) Señales al cierre de hoy: se comprarán mañana.
        signalled = np.flatnonzero(market.entry[row])
        pending = [int(column) for column in signalled if int(column) not in positions]
        # 4) Valor de la cartera al cierre.
        invested = sum(
            position.shares * float(market.last_close[row, column])
            for column, position in positions.items()
        )
        last_equity = cash + invested + (fund.value(row) if fund else 0.0)
        equity.append(last_equity)
        stocks.append(invested / last_equity * 100)
    return BacktestResult(
        trades=pd.DataFrame(trades),
        equity=pd.Series(equity, index=dates, name="equity"),
        stocks_pct=pd.Series(stocks, index=dates, name="stocks_pct"),
    )


@dataclass(frozen=True)
class _Market:
    """Precios y señales en matrices (una fila por día y una columna por activo).

    Leer una celda de una matriz de numpy es mucho más rápido que buscarla en un DataFrame, y
    con cientos de activos la diferencia es de minutos.
    """

    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray  # NaN los días sin cotización
    last_close: np.ndarray  # último cierre conocido cada día
    last_row: list[int]  # última fila en la que cotiza cada activo
    entry: np.ndarray
    stop: np.ndarray
    target: np.ndarray

    @classmethod
    def build(
        cls,
        prices: Mapping[str, pd.DataFrame],
        strategy: Strategy,
        dates: pd.DatetimeIndex,
        eligible: Mapping[str, pd.Series] | None,
    ) -> "_Market":
        signals = {ticker: strategy.signals(frame) for ticker, frame in prices.items()}

        def matrix(frames: Mapping[str, pd.DataFrame], column: str) -> np.ndarray:
            return np.column_stack(
                [frame[column].reindex(dates).to_numpy(dtype=float) for frame in frames.values()]
            )

        close = matrix(prices, "close")
        entry = matrix(signals, "entry") == 1  # los días sin datos (NaN) no son señal
        if eligible is not None:
            allowed = [
                eligible[ticker].reindex(dates, fill_value=False).to_numpy(dtype=bool)
                for ticker in prices
            ]
            entry &= np.column_stack(allowed)
        return cls(
            open=matrix(prices, "open"),
            high=matrix(prices, "high"),
            low=matrix(prices, "low"),
            close=close,
            last_close=pd.DataFrame(close).ffill().to_numpy(),
            last_row=[int(np.flatnonzero(~np.isnan(column))[-1]) for column in close.T],
            entry=entry,
            stop=matrix(signals, "stop"),
            target=matrix(signals, "target"),
        )


def _exit(
    position: _Position, bar: tuple[float, float, float, float], max_holding_days: int
) -> tuple[float, str] | None:
    """Precio y motivo de salida del día, o None si la posición sigue abierta."""
    open_, high, low, close = bar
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
