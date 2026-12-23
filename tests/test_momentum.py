"""Tests de la rotación por momentum (con precios inventados)."""

import numpy as np
import pandas as pd
import pytest

from broker.backtest.rotation import run_rotation
from broker.strategies.short_term.momentum import MomentumParams, momentum, select
from broker.strategies.short_term.trend_momentum import TrendMomentumStrategy

NAN = float("nan")


def _frame(**columns: list[float]) -> pd.DataFrame:
    length = len(next(iter(columns.values())))
    return pd.DataFrame(columns, index=pd.bdate_range("2026-01-05", periods=length))


def test_momentum_skips_the_last_days() -> None:
    closes = _frame(AAA=[100.0, 110.0, 120.0, 60.0])
    result = momentum(closes, MomentumParams(lookback_days=3, skip_days=1))
    # Compara el día 2 (120) con el 0 (100). La caída del último día no cuenta.
    assert result["AAA"].iloc[-1] == pytest.approx(0.2)
    assert result["AAA"].iloc[:-1].isna().all()


def test_select_best_eligible() -> None:
    scores = pd.Series({"AAA": 0.1, "BBB": 0.5, "CCC": 0.9, "DDD": NAN, "EEE": 0.5})
    eligible = pd.Series({"AAA": True, "BBB": True, "CCC": False, "DDD": True, "EEE": True})
    assert select(scores, eligible, 2) == ["BBB", "EEE"]
    assert select(scores, eligible, 10) == ["BBB", "EEE", "AAA"]


def test_buys_at_next_open_and_pays_costs() -> None:
    opens = _frame(AAA=[50.0, 100.0, 100.0])
    closes = _frame(AAA=[50.0, 110.0, 120.0])
    free = run_rotation(
        opens, closes, lambda _: ["AAA"], positions=1, rebalance_days=99, cost_rate=0.0
    )
    assert list(free) == pytest.approx([1.0, 1.1, 1.2])  # no gana la subida de 50 a 100
    paid = run_rotation(
        opens, closes, lambda _: ["AAA"], positions=1, rebalance_days=99, cost_rate=0.01
    )
    assert list(paid) == pytest.approx([1.0, 1.09, 1.19])


def test_empty_slots_stay_in_cash() -> None:
    prices = _frame(AAA=[100.0, 100.0, 200.0])
    equity = run_rotation(
        prices, prices, lambda _: ["AAA"], positions=4, rebalance_days=99, cost_rate=0.0
    )
    assert equity.iloc[-1] == pytest.approx(1.25)


def test_rotation_sells_what_is_no_longer_chosen() -> None:
    prices = _frame(AAA=[100.0, 100.0, 100.0, 1.0], BBB=[100.0, 100.0, 100.0, 200.0])
    choices = iter([["AAA"], ["BBB"], ["BBB"], []])
    equity = run_rotation(
        prices, prices, lambda _: next(choices), positions=1, rebalance_days=1, cost_rate=0.0
    )
    assert equity.iloc[-1] == pytest.approx(2.0)


def test_delisted_asset_becomes_cash() -> None:
    prices = _frame(AAA=[100.0, 100.0, 90.0, NAN, NAN], BBB=[1.0] * 5)
    equity = run_rotation(
        prices, prices, lambda _: ["AAA"], positions=1, rebalance_days=99, cost_rate=0.0
    )
    assert list(equity) == pytest.approx([1.0, 1.0, 0.9, 0.9, 0.9])


def rising_prices(yearly: float) -> pd.DataFrame:
    """Dos años de subida constante hasta el 1 de diciembre de 2026, primera sesión del mes."""
    index = pd.bdate_range("2024-12-02", "2026-12-01")
    close = 100 * (1 + yearly) ** (np.arange(len(index)) / 252)
    return pd.DataFrame(
        {"open": close, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": 1e6},
        index=index,
    )


def test_trend_momentum_buys_strong_stocks_once_a_month() -> None:
    strong = TrendMomentumStrategy().signals(rising_prices(0.50))
    assert bool(strong["entry"].iloc[-1])
    assert strong["entry"].groupby(strong.index.to_period("M")).sum().max() == 1
    assert not strong["entry"].iloc[:252].any()  # sin un año de datos no hay señal
    row, close = strong.iloc[-1], rising_prices(0.50)["close"].iloc[-1]
    assert row["target"] - close == pytest.approx(2 * (close - row["stop"]))
    assert not TrendMomentumStrategy().signals(rising_prices(0.10))["entry"].any()


def test_trend_momentum_does_not_use_the_future() -> None:
    prices = rising_prices(0.50)
    full = TrendMomentumStrategy().signals(prices)
    cut = TrendMomentumStrategy().signals(prices.iloc[:-30])
    pd.testing.assert_frame_equal(full.iloc[:-30], cut)
