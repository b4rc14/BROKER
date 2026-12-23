"""Tests de la caché local de precios (con una fuente falsa, sin internet)."""

from datetime import date
from pathlib import Path

import pandas as pd
from pytest import MonkeyPatch

from broker.data.cache import CachedPriceSource
from broker.data.errors import DataSourceError

TODAY = date(2026, 12, 7)


def _prices(start: date, end: date) -> pd.DataFrame:
    index = pd.bdate_range(start, end, name="date")
    count = len(index)
    return pd.DataFrame(
        {
            "open": [10.0] * count,
            "high": [11.0] * count,
            "low": [9.0] * count,
            "close": [10.5] * count,
            "volume": [1000] * count,
        },
        index=index,
    )


class FakeSource:
    """Fuente falsa: devuelve precios inventados y apunta cada llamada."""

    name = "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[date, date]] = []

    def get_daily_prices(self, ticker: str, start: date, end: date) -> pd.DataFrame:
        self.calls.append((start, end))
        frame = _prices(start, end)
        if frame.empty:
            raise DataSourceError("Sin datos")
        return frame


def _cached(tmp_path: Path) -> tuple[CachedPriceSource, FakeSource]:
    fake = FakeSource()
    return CachedPriceSource(fake, tmp_path, today=lambda: TODAY), fake


def test_first_call_downloads_and_saves_csv(tmp_path: Path) -> None:
    cached, fake = _cached(tmp_path)
    frame = cached.get_daily_prices("AAPL", date(2026, 11, 2), date(2026, 11, 27))
    assert fake.calls == [(date(2026, 11, 2), date(2026, 11, 27))]
    assert len(frame) == 20
    assert (tmp_path / "fake" / "AAPL.csv").exists()


def test_second_call_uses_cache(tmp_path: Path) -> None:
    cached, fake = _cached(tmp_path)
    cached.get_daily_prices("AAPL", date(2026, 11, 2), date(2026, 11, 27))
    cached.get_daily_prices("AAPL", date(2026, 11, 9), date(2026, 11, 20))
    assert len(fake.calls) == 1


def test_call_with_no_data_raises(tmp_path: Path) -> None:
    cached, fake = _cached(tmp_path)
    try:
        cached.get_daily_prices("AAPL", date(2026, 11, 2), date(2026, 11, 27))
    except DataSourceError:
        pass
    try:
        cached.get_daily_prices("AAPL", date(2026, 11, 28), date(2026, 12, 4))
    except DataSourceError:
        pass
    assert len(fake.calls) == 2


def test_only_missing_days_are_downloaded(tmp_path: Path) -> None:
    cached, fake = _cached(tmp_path)
    cached.get_daily_prices("AAPL", date(2026, 11, 2), date(2026, 11, 27))
    cached.get_daily_prices("AAPL", date(2026, 11, 2), date(2026, 12, 4))
    # Incluye el último día guardado (27) para comprobar que la escala no ha cambiado.
    assert fake.calls[1] == (date(2026, 11, 27), date(2026, 12, 4))


def test_weekend_does_not_trigger_download(tmp_path: Path) -> None:
    cached, fake = _cached(tmp_path)
    cached.get_daily_prices("AAPL", date(2026, 11, 2), date(2026, 11, 27))
    cached.get_daily_prices("AAPL", date(2026, 11, 2), date(2026, 11, 29))
    assert len(fake.calls) == 1


def test_today_is_not_saved(tmp_path: Path) -> None:
    cached, _ = _cached(tmp_path)
    cached.get_daily_prices("AAPL", date(2026, 12, 1), TODAY)
    saved = pd.read_csv(tmp_path / "fake" / "AAPL.csv", index_col="date", parse_dates=["date"])
    assert saved.index[-1] == pd.Timestamp("2026-12-04")


def test_split_refreshes_whole_history(tmp_path: Path) -> None:
    """Tras un split 2x1 la fuente divide todo el pasado: no se pueden mezclar escalas."""

    class SplitSource(FakeSource):
        factor = 1.0

        def get_daily_prices(self, ticker: str, start: date, end: date) -> pd.DataFrame:
            frame = super().get_daily_prices(ticker, start, end)
            frame["close"] = frame["close"] * self.factor
            return frame

    fake = SplitSource()
    cached = CachedPriceSource(fake, tmp_path, today=lambda: TODAY)
    cached.get_daily_prices("AAPL", date(2026, 11, 2), date(2026, 11, 27))
    fake.factor = 0.5
    frame = cached.get_daily_prices("AAPL", date(2026, 11, 2), date(2026, 12, 4))
    assert (frame["close"] == 5.25).all()
    assert fake.calls[-1] == (date(2026, 11, 2), date(2026, 12, 4))


def test_file_being_written_counts_as_missing(tmp_path: Path) -> None:
    cached, _ = _cached(tmp_path)
    (tmp_path / "fake").mkdir()
    (tmp_path / "fake" / "AAPL.csv").touch()
    assert cached.saved_prices("AAPL") is None


def test_saving_never_leaves_a_half_written_file(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    cached, _ = _cached(tmp_path)
    cached.get_daily_prices("AAPL", date(2026, 11, 2), date(2026, 11, 20))

    def busy(*_: object) -> None:
        raise PermissionError  # otro proceso está leyendo el archivo

    monkeypatch.setattr(Path, "replace", busy)
    longer = cached.get_daily_prices("AAPL", date(2026, 11, 2), date(2026, 11, 27))
    assert len(longer) == 20
    saved = cached.saved_prices("AAPL")
    assert saved is not None and len(saved) == 15  # sigue el archivo anterior, entero
    assert [path.name for path in (tmp_path / "fake").iterdir()] == ["AAPL.csv"]
