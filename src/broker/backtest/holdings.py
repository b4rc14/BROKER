"""Backtest de una cartera con huecos, que apunta cada operación para poder medir el acierto.

`rotation.py` reajusta toda la cartera en cada revisión y solo da la curva. Aquí cada compra se
mantiene hasta que toca venderla, y el dinero libre puede ir a un fondo.
"""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from broker.backtest.metrics import annual_return, max_drawdown

# Recibe el día, lo que se va a mantener y lo que se va a vender, y devuelve las compras.
Chooser = Callable[[pd.Timestamp, list[str], list[str]], list[str]]


@dataclass(frozen=True)
class HoldingsConfig:
    """Cuánto se compra, cuándo se vende y lo que cuesta."""

    positions: int
    review_days: int
    max_days: int
    target: float | None = None
    cost_rate: float = 0.0015  # comisión más deslizamiento de cada orden, como en `rotation.py`


@dataclass(frozen=True)
class HoldingsResult:
    """Valor de la cuenta (empieza en 1), operaciones y parte invertida en acciones."""

    equity: pd.Series
    trades: pd.DataFrame  # solo las cerradas
    open_returns: pd.Series  # cómo van, en %, las que siguen abiertas el último día
    invested: pd.Series

    def summary(self) -> dict[str, float]:
        returns = self.equity.pct_change().dropna()
        wins = self.trades["return_pct"] > 0
        # Las que van perdiendo tardan más en cerrarse: sin ellas, el acierto sale mejor de lo real.
        everything = pd.concat([self.trades["return_pct"], self.open_returns])
        return {
            "anual_pct": annual_return(self.equity),
            "peor_caida_pct": max_drawdown(self.equity),
            "sharpe": float(returns.mean() / returns.std() * 252**0.5),
            "operaciones": float(len(self.trades)),
            "acierto_pct": float(wins.mean() * 100),
            "acierto_con_abiertas_pct": float((everything > 0).mean() * 100),
            "ganancia_media_pct": float(self.trades.loc[wins, "return_pct"].mean()),
            "perdida_media_pct": float(self.trades.loc[~wins, "return_pct"].mean()),
            "en_acciones_pct": float(self.invested.mean() * 100),
        }


@dataclass
class _Holding:
    shares: float
    entry_price: float
    entry_row: int


def run_holdings(
    opens: pd.DataFrame,
    closes: pd.DataFrame,
    choose: Chooser,
    config: HoldingsConfig,
    *,
    start: pd.Timestamp,
    fund: pd.DataFrame | None = None,
) -> HoldingsResult:
    """Se decide al cierre y se opera en la apertura siguiente.

    `fund` son los precios (`open` y `close`) del fondo al que va el dinero libre; sin él, se queda
    en efectivo. Lo que deja de cotizar se cobra a su último precio. Se admiten fracciones.
    """
    columns = {ticker: number for number, ticker in enumerate(closes.columns)}
    open_ = opens.to_numpy(dtype=float)
    close = closes.to_numpy(dtype=float)
    known = closes.ffill().to_numpy(dtype=float)
    rows = np.arange(len(close))[:, None]
    last_row = np.where(~np.isnan(close), rows, -1).max(axis=0)
    # Sin fondo, el dinero libre está en algo que siempre vale 1.
    flat = pd.DataFrame({"open": 1.0, "close": 1.0}, index=closes.index)
    prices = flat if fund is None else fund.reindex(closes.index).ffill()
    fund_open, fund_close = prices["open"].to_numpy(float), prices["close"].to_numpy(float)
    fund_cost = 0.0 if fund is None else config.cost_rate

    first = int(closes.index.searchsorted(start))
    cash, units = 1.0, 0.0
    held: dict[str, _Holding] = {}
    trades: list[dict[str, object]] = []
    selling: list[str] = []
    buying: list[str] = []
    equity: list[float] = []
    invested: list[float] = []

    def result_pct(item: _Holding, price: float) -> float:
        paid, got = item.entry_price * (1 + config.cost_rate), price * (1 - config.cost_rate)
        return (got / paid - 1) * 100

    def sell(ticker: str, row: int, price: float) -> float:
        item = held.pop(ticker)
        trades.append(
            {
                "ticker": ticker,
                "entry_date": closes.index[item.entry_row],
                "exit_date": closes.index[row],
                "sessions": row - item.entry_row,
                "return_pct": result_pct(item, price),
            }
        )
        return item.shares * price * (1 - config.cost_rate)

    for row in range(first, len(close)):
        in_fund = units * fund_open[row]
        cash += in_fund
        for ticker in [name for name in held if row > last_row[columns[name]]]:
            cash += sell(ticker, row, known[row, columns[ticker]])
        for ticker in selling:
            price = open_[row, columns[ticker]]
            if ticker in held and not np.isnan(price):
                cash += sell(ticker, row, price)
        value = sum(item.shares * known[row - 1, columns[name]] for name, item in held.items())
        slot = (cash + value) / config.positions
        for ticker in buying:
            price = open_[row, columns[ticker]]
            if ticker in held or np.isnan(price):
                continue
            amount = min(slot, cash / (1 + config.cost_rate))
            if amount < slot / 2:
                break  # no queda dinero para una posición que merezca la pena
            cash -= amount * (1 + config.cost_rate)
            held[ticker] = _Holding(amount / price, price, row)
        cash -= abs(cash - in_fund) * fund_cost
        units, cash = cash / fund_open[row], 0.0

        value = sum(item.shares * known[row, columns[name]] for name, item in held.items())
        total = units * fund_close[row] + value
        equity.append(total)
        invested.append(value / total)

        selling = [
            name
            for name, item in held.items()
            if row - item.entry_row >= config.max_days
            or (
                config.target is not None
                and known[row, columns[name]] >= item.entry_price * (1 + config.target)
            )
        ]
        buying = []
        if (row - first) % config.review_days == 0:
            kept = [name for name in held if name not in selling]
            buying = choose(closes.index[row], kept, selling)
    index = closes.index[first:]
    return HoldingsResult(
        equity=pd.Series(equity, index=index, name="equity"),
        trades=pd.DataFrame(
            trades, columns=["ticker", "entry_date", "exit_date", "sessions", "return_pct"]
        ),
        open_returns=pd.Series(
            {name: result_pct(item, known[-1, columns[name]]) for name, item in held.items()},
            dtype=float,
        ),
        invested=pd.Series(invested, index=index, name="invested"),
    )
