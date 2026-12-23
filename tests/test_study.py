"""Tests del estudio de los fallos, con precios inventados."""

import numpy as np
import pandas as pd
import pytest

from broker.backtest.study import add_conditions, all_trades, compare_thirds, summarize

DAYS = pd.bdate_range("2020-01-01", periods=320, name="date")


class EveryTenDays:
    """Compra cada diez sesiones con el stop y el objetivo muy lejos."""

    name = "ten"
    max_holding_days = 3

    def signals(self, prices: pd.DataFrame) -> pd.DataFrame:
        entry = pd.Series(np.arange(len(prices)) % 10 == 0, index=prices.index)
        close = prices["close"]
        return pd.DataFrame({"entry": entry, "stop": close * 0.5, "target": close * 2})


def _prices(slope: float) -> pd.DataFrame:
    close = pd.Series(100 + slope * np.arange(len(DAYS)), index=DAYS)
    return pd.DataFrame(
        {"open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 1000.0}
    )


def test_all_signals_are_traded_and_conditions_do_not_see_the_future() -> None:
    prices = {f"T{number}": _prices(0.1 * number) for number in range(1, 16)}
    eligible = {ticker: pd.Series(True, index=DAYS) for ticker in prices}
    trades = all_trades(prices, EveryTenDays(), eligible)
    # 15 empresas a la vez: el límite normal de 10 posiciones no actúa.
    assert trades.groupby("entry_date").size().eq(15).all()

    benchmark = prices["T1"]["close"]
    before = add_conditions(trades, prices, benchmark)
    assert before["signals_that_day"].eq(15).all()

    # Cambiar el cierre y el volumen del día de la compra no puede cambiar las condiciones.
    day = before["entry_date"].iloc[-1]
    changed = {ticker: frame.copy() for ticker, frame in prices.items()}
    for frame in changed.values():
        frame.loc[day, ["close", "volume"]] = [500.0, 9e6]
    moved = benchmark.copy()
    moved[day] = 500.0
    after = add_conditions(trades, changed, moved)
    columns = ["market_trend", "market_volatility", "relative_volume", "rsi", "atr_pct", "gap"]
    pd.testing.assert_frame_equal(
        before.loc[before["entry_date"] == day, columns],
        after.loc[after["entry_date"] == day, columns],
    )


def _trades(returns: list[float], condition: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "entry_date": pd.date_range("2020-01-01", periods=len(returns), freq="7D"),
            "return_pct": returns,
            "market_return_pct": 0.0,
            "x": condition,
        }
    )


def test_summary_gives_the_win_rate_needed_to_break_even() -> None:
    result = summarize(_trades([6.0, -2.0, -2.0, -2.0], [0.0] * 4))
    assert result["acierto_pct"] == 25
    assert result["acierto_minimo_pct"] == pytest.approx(25)
    assert result["media_pct"] == pytest.approx(0)


def test_thirds_find_a_real_difference_and_ignore_noise() -> None:
    random = np.random.default_rng(1)
    condition = random.normal(size=600)
    noise = random.normal(size=600)
    real = compare_thirds(_trades(list(noise + condition), list(condition)), "x")
    assert real["diferencia"] > 1.5
    assert real["t"] > 3
    assert abs(compare_thirds(_trades(list(noise), list(condition)), "x")["t"]) < 3


def test_trades_of_the_same_month_do_not_count_as_independent() -> None:
    random = np.random.default_rng(2)
    condition = list(random.normal(size=300))
    trades = _trades(list(random.normal(size=300) + condition), condition)
    repeated = pd.concat([trades] * 5, ignore_index=True)
    # Repetir los mismos datos cinco veces no añade información.
    assert compare_thirds(repeated, "x")["t"] == pytest.approx(
        compare_thirds(trades, "x")["t"], rel=0.05
    )
