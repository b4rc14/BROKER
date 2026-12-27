"""Test de la caché de cierres sin ajustar: un periodo no puede dejar a otro sin años."""

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from broker.data.market_value import MarketCloseSource


def test_cache_serves_any_period(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def download(ticker: str, start: date, end: date) -> pd.DataFrame:
        nonlocal calls
        calls += 1
        days = pd.bdate_range(start, end, name="date")
        return pd.DataFrame({"close": 1.0, "split": 1.0}, index=days)

    monkeypatch.setattr(MarketCloseSource, "_download", staticmethod(download))
    source = MarketCloseSource(tmp_path)
    source.get("AAA", date(2005, 1, 3), date(2014, 12, 31))
    for start, end in ((date(1997, 1, 2), date(2004, 12, 31)), (date(2015, 1, 2), date.today())):
        frame = source.get("AAA", start, end)
        assert frame.index[0] <= pd.Timestamp(start)
        assert frame.index[-1] >= pd.Timestamp(end) - pd.Timedelta(days=4)
    assert calls == 1
