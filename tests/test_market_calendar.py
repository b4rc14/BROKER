"""Tests del calendario de la bolsa, comparados con el calendario oficial de la NYSE."""

from datetime import date

import pytest

from broker.scheduler.market_calendar import (
    holidays,
    is_session,
    previous_session,
    session_close,
    session_open,
    sessions_held,
)


def test_official_holidays_2026_and_2027() -> None:
    assert sorted(holidays(2026)) == [
        date(2026, 1, 1),
        date(2026, 1, 19),
        date(2026, 2, 16),
        date(2026, 4, 3),
        date(2026, 5, 25),
        date(2026, 6, 19),
        date(2026, 7, 3),
        date(2026, 9, 7),
        date(2026, 11, 26),
        date(2026, 12, 25),
    ]
    assert sorted(holidays(2027)) == [
        date(2027, 1, 1),
        date(2027, 1, 18),
        date(2027, 2, 15),
        date(2027, 3, 26),
        date(2027, 5, 31),
        date(2027, 6, 18),
        date(2027, 7, 5),
        date(2027, 9, 6),
        date(2027, 11, 25),
        date(2027, 12, 24),
    ]


def test_new_year_on_saturday_is_not_moved() -> None:
    assert is_session(date(2027, 12, 31))  # el 1 de enero de 2028 es sábado


@pytest.mark.parametrize(
    ("day", "hour"),
    [(date(2026, 12, 23), 16), (date(2026, 12, 24), 13), (date(2026, 11, 27), 13)],
)
def test_early_closes(day: date, hour: int) -> None:
    assert session_close(day).hour == hour


def test_opening_follows_new_york_daylight_saving() -> None:
    """La apertura son las 14:30 UTC en invierno y las 13:30 en verano."""
    for day, hour in ((date(2026, 12, 23), 14), (date(2026, 7, 6), 13)):
        offset = session_open(day).utcoffset()
        assert offset is not None
        assert 9 - offset.total_seconds() / 3600 == hour


def test_previous_session_and_sessions_held() -> None:
    assert previous_session(date(2026, 12, 28)) == date(2026, 12, 24)
    assert sessions_held(date(2026, 12, 23), date(2026, 12, 23)) == 1
    assert sessions_held(date(2026, 12, 23), date(2026, 12, 28)) == 3
