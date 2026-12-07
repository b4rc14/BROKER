"""Tests de la estrategia de ruptura (con precios inventados)."""

import pandas as pd
import pytest

from broker.signals.indicators import atr
from broker.strategies.base import SIGNAL_COLUMNS
from broker.strategies.short_term.breakout import BreakoutStrategy


def _prices(trend: float, last_jump: float, last_volume: float) -> pd.DataFrame:
    """70 días oscilando alrededor de una tendencia y un último día que sube `last_jump`."""
    closes = [100 + trend * day + (1 if day % 2 else -1) for day in range(70)]
    closes.append(max(closes[-20:]) + last_jump)
    volumes = [1000.0] * 70 + [last_volume]
    index = pd.bdate_range("2026-01-01", periods=len(closes), name="date")
    return pd.DataFrame(
        {
            "open": closes,
            "high": [close + 0.5 for close in closes],
            "low": [close - 0.5 for close in closes],
            "close": closes,
            "volume": volumes,
        },
        index=index,
    )


def test_breakout_with_volume_and_uptrend_is_entry() -> None:
    prices = _prices(trend=0.1, last_jump=2.0, last_volume=3000.0)
    signals = BreakoutStrategy().signals(prices)
    last = signals.iloc[-1]
    close = prices["close"].iloc[-1]
    last_atr = atr(prices).iloc[-1]
    assert last["entry"]
    assert last["stop"] == pytest.approx(close - 2 * last_atr)
    assert last["target"] == pytest.approx(close + 4 * last_atr)


def test_no_entry_without_volume() -> None:
    prices = _prices(trend=0.1, last_jump=2.0, last_volume=1000.0)
    assert not BreakoutStrategy().signals(prices)["entry"].iloc[-1]


def test_no_entry_in_downtrend() -> None:
    prices = _prices(trend=-1.0, last_jump=2.0, last_volume=3000.0)
    assert not BreakoutStrategy().signals(prices)["entry"].iloc[-1]


def test_signals_have_standard_columns_and_no_stop_without_entry() -> None:
    prices = _prices(trend=0.1, last_jump=2.0, last_volume=3000.0)
    signals = BreakoutStrategy().signals(prices)
    assert list(signals.columns) == list(SIGNAL_COLUMNS)
    assert signals.index.equals(prices.index)
    assert signals.loc[~signals["entry"], "stop"].isna().all()
