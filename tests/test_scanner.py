"""Tests del escáner diario (con una estrategia inventada)."""

import pandas as pd

from broker.scanner import SCAN_COLUMNS, scan_latest


class LastDayStrategy:
    """Da señal de compra el último día solo a los activos cuyo último cierre supera 100."""

    name = "fake"
    max_holding_days = 5

    def signals(self, prices: pd.DataFrame) -> pd.DataFrame:
        entry = [False] * (len(prices) - 1) + [bool(prices["close"].iloc[-1] > 100)]
        result = pd.DataFrame(index=prices.index)
        result["entry"] = entry
        result["stop"] = (prices["close"] * 0.95).where(result["entry"])
        result["target"] = (prices["close"] * 1.10).where(result["entry"])
        return result


def _prices(last_close: float) -> pd.DataFrame:
    index = pd.bdate_range("2026-12-01", periods=3, name="date")
    closes = [100.0, 100.0, last_close]
    return pd.DataFrame(
        {"open": closes, "high": closes, "low": closes, "close": closes, "volume": 1000},
        index=index,
    )


def test_scan_returns_only_tickers_with_signal_today() -> None:
    found = scan_latest({"AAA": _prices(110.0), "BBB": _prices(90.0)}, LastDayStrategy())
    assert list(found["ticker"]) == ["AAA"]
    row = found.iloc[0]
    assert row["stop"] == 104.5
    assert round(row["risk_pct"], 2) == 5.0
    assert round(row["reward_pct"], 2) == 10.0


def test_scan_without_signals_is_empty_with_columns() -> None:
    found = scan_latest({"BBB": _prices(90.0)}, LastDayStrategy())
    assert found.empty
    assert list(found.columns) == SCAN_COLUMNS
