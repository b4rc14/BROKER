"""Tests del motor de backtesting (con una estrategia y precios inventados)."""

import pandas as pd
import pytest

from broker.backtest.engine import BacktestConfig, position_size, run_backtest
from broker.backtest.metrics import max_drawdown, summarize

NO_COSTS = BacktestConfig(
    initial_capital=10_000.0,
    risk_per_trade=0.01,
    max_positions=10,
    commission_rate=0.0,
    slippage_rate=0.0,
)


class FakeStrategy:
    """Da una única señal de compra el segundo día, con stop 95 y objetivo 110."""

    name = "fake"
    max_holding_days = 5

    def signals(self, prices: pd.DataFrame) -> pd.DataFrame:
        result = pd.DataFrame(index=prices.index)
        result["entry"] = [index == 1 for index in range(len(prices))]
        result["stop"] = [95.0 if index == 1 else float("nan") for index in range(len(prices))]
        result["target"] = [110.0 if index == 1 else float("nan") for index in range(len(prices))]
        return result


def _prices(rows: list[tuple[float, float, float, float]]) -> pd.DataFrame:
    """Precios a partir de una lista de (open, high, low, close)."""
    index = pd.bdate_range("2026-01-05", periods=len(rows), name="date")
    frame = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=index)
    frame["volume"] = 1000
    return frame


def test_position_size_is_limited_by_risk() -> None:
    # Por riesgo serían 20 acciones (100 € / 5 €), pero el hueco de cartera (1.000 €) limita a 10.
    assert position_size(10_000.0, 100.0, 95.0, 10_000.0, NO_COSTS) == 10
    config = BacktestConfig(max_positions=1, commission_rate=0.0)
    assert position_size(10_000.0, 100.0, 95.0, 10_000.0, config) == 20


def test_position_size_without_risk_is_zero() -> None:
    assert position_size(10_000.0, 100.0, 100.0, 10_000.0, NO_COSTS) == 0


def test_buys_next_open_and_exits_at_target() -> None:
    prices = _prices(
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),  # señal al cierre
            (100, 102, 99, 101),  # compra a la apertura (100)
            (105, 111, 104, 109),  # toca el objetivo (110)
        ]
    )
    result = run_backtest({"AAA": prices}, FakeStrategy(), NO_COSTS)
    trade = result.trades.iloc[0]
    assert trade["entry_price"] == 100
    assert trade["exit_price"] == 110
    assert trade["reason"] == "target"
    assert trade["pnl"] == pytest.approx(10 * 10)
    assert result.equity.iloc[-1] == pytest.approx(10_100.0)


def test_gap_below_stop_exits_at_open() -> None:
    prices = _prices(
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (90, 92, 88, 91),  # abre por debajo del stop (95): sale a 90
        ]
    )
    trade = run_backtest({"AAA": prices}, FakeStrategy(), NO_COSTS).trades.iloc[0]
    assert trade["reason"] == "stop"
    assert trade["exit_price"] == 90


def test_time_exit_after_max_holding_days() -> None:
    prices = _prices([(100, 101, 99, 100)] * 9)
    trade = run_backtest({"AAA": prices}, FakeStrategy(), NO_COSTS).trades.iloc[0]
    assert trade["reason"] == "time"
    assert trade["exit_date"] == prices.index[6]


def test_max_drawdown() -> None:
    assert max_drawdown(pd.Series([100.0, 120.0, 90.0, 130.0])) == pytest.approx(-25.0)


def test_summarize_compares_with_benchmark() -> None:
    prices = _prices(
        [(100, 101, 99, 100), (100, 101, 99, 100), (100, 102, 99, 101), (105, 111, 104, 109)]
    )
    result = run_backtest({"AAA": prices}, FakeStrategy(), NO_COSTS)
    summary = summarize(result, prices["close"])
    assert summary["trades"] == 1
    assert summary["win_rate_pct"] == 100
    assert summary["benchmark_total_return_pct"] == pytest.approx(9.0)


def test_only_eligible_days_can_be_bought() -> None:
    prices = _prices([(100, 101, 99, 100)] * 9)
    never = pd.Series(False, index=prices.index)
    result = run_backtest({"AAA": prices}, FakeStrategy(), NO_COSTS, {"AAA": never})
    assert result.trades.empty
    assert result.equity.iloc[-1] == 10_000.0


def test_delisted_asset_is_sold_at_its_last_price() -> None:
    delisted = _prices([(100, 101, 99, 100)] * 3 + [(100, 101, 97, 98)])
    other = _prices([(50, 51, 49, 50)] * 8)
    never = pd.Series(False, index=other.index)
    always = pd.Series(True, index=other.index)
    result = run_backtest(
        {"AAA": delisted, "BBB": other}, FakeStrategy(), NO_COSTS, {"AAA": always, "BBB": never}
    )
    trade = result.trades.iloc[0]
    assert (trade["reason"], trade["exit_price"]) == ("delisted", 98)
    assert trade["exit_date"] == other.index[4]
