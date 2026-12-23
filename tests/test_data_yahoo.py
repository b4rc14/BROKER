"""Tests de la normalización de precios de Yahoo (sin conexión a internet)."""

import pandas as pd
import pytest

from broker.data.errors import DataSourceError
from broker.data.sources.base import PRICE_COLUMNS
from broker.data.sources.yahoo import fill_missing_days, normalize_yahoo_frame


def _raw_frame() -> pd.DataFrame:
    """Tabla con la forma que devuelve Yahoo: desordenada y con un día repetido."""
    index = pd.DatetimeIndex(["2026-12-02", "2026-12-01", "2026-12-02"], tz="America/New_York")
    return pd.DataFrame(
        {
            "Open": [11.0, 10.0, 11.5],
            "High": [12.0, 11.0, 12.5],
            "Low": [10.5, 9.5, 11.0],
            "Close": [11.5, 10.5, 12.0],
            "Volume": [1000, 900, 1100],
            "Dividends": [0.0, 0.0, 0.0],
            "Stock Splits": [0.0, 0.0, 0.0],
        },
        index=index,
    )


def test_normalize_keeps_only_standard_columns() -> None:
    frame = normalize_yahoo_frame(_raw_frame(), "TEST")
    assert list(frame.columns) == list(PRICE_COLUMNS)
    assert frame.index.name == "date"


def test_normalize_sorts_dates_and_removes_duplicates() -> None:
    frame = normalize_yahoo_frame(_raw_frame(), "TEST")
    assert list(frame.index) == [pd.Timestamp("2026-12-01"), pd.Timestamp("2026-12-02")]
    # Del día repetido se queda el último valor que llegó.
    assert frame.loc[pd.Timestamp("2026-12-02"), "close"] == 12.0


def test_normalize_removes_timezone() -> None:
    frame = normalize_yahoo_frame(_raw_frame(), "TEST")
    assert isinstance(frame.index, pd.DatetimeIndex)
    assert frame.index.tz is None


def test_normalize_empty_frame_raises() -> None:
    with pytest.raises(DataSourceError):
        normalize_yahoo_frame(pd.DataFrame(), "TEST")


def test_missing_day_is_rebuilt_from_hourly_bars() -> None:
    day = pd.Timestamp("2026-12-22", tz="America/New_York")
    nan = float("nan")
    raw = pd.DataFrame(
        {"Open": [nan], "High": [nan], "Low": [nan], "Close": [nan], "Volume": [500]}, index=[day]
    )
    hourly = pd.DataFrame(
        {
            "Open": [9.0, 10.0, 11.0],
            "High": [9.5, 12.0, 11.5],
            "Low": [8.0, 9.8, 10.5],
            "Close": [9.0, 11.0, 11.2],
        },
        # La primera barra es del día anterior: no debe contar.
        index=[day - pd.Timedelta(hours=9), day + pd.Timedelta(hours=9.5), day.replace(hour=15)],
    )
    filled = normalize_yahoo_frame(fill_missing_days(raw, hourly), "AAPL").iloc[0]
    assert list(filled) == [10.0, 12.0, 9.8, 11.2, 500]
