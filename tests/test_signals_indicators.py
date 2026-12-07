"""Tests de los indicadores técnicos."""

import math

import pandas as pd
import pytest

from broker.signals.indicators import atr, relative_volume, rolling_high, rsi, sma


def _values(series: pd.Series) -> list[float | None]:
    """Convierte una serie a lista, con None donde no hay valor (NaN)."""
    return [None if math.isnan(value) else round(value, 6) for value in series]


def test_sma() -> None:
    result = sma(pd.Series([1.0, 2.0, 3.0, 4.0, 5.0]), window=3)
    assert _values(result) == [None, None, 2.0, 3.0, 4.0]


def test_rolling_high_ignores_current_day() -> None:
    result = rolling_high(pd.Series([1.0, 3.0, 2.0, 5.0, 4.0]), window=2)
    assert _values(result) == [None, None, 3.0, 3.0, 5.0]


def test_rsi_only_gains_is_100() -> None:
    result = rsi(pd.Series([float(value) for value in range(1, 21)]), window=14)
    assert result.iloc[:14].isna().all()
    assert result.iloc[-1] == 100.0


def test_rsi_only_losses_is_0() -> None:
    result = rsi(pd.Series([float(value) for value in range(20, 0, -1)]), window=14)
    assert result.iloc[-1] == 0.0


def test_rsi_stays_between_0_and_100() -> None:
    close = pd.Series([10.0, 11.0, 10.5, 12.0, 11.0, 13.0, 12.5, 12.0, 14.0, 13.0] * 3)
    result = rsi(close, window=5).dropna()
    assert ((result >= 0) & (result <= 100)).all()


def test_atr_with_constant_range() -> None:
    prices = pd.DataFrame({"high": [12.0] * 20, "low": [10.0] * 20, "close": [11.0] * 20})
    result = atr(prices, window=14)
    assert result.iloc[:13].isna().all()
    assert result.iloc[-1] == pytest.approx(2.0)


def test_relative_volume() -> None:
    volume = pd.Series([100.0] * 5 + [300.0])
    result = relative_volume(volume, window=5)
    assert result.iloc[-1] == pytest.approx(3.0)


def test_invalid_window_raises() -> None:
    with pytest.raises(ValueError):
        sma(pd.Series([1.0, 2.0]), window=0)
