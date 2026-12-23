"""Tests de la composición histórica del índice (con datos inventados)."""

import pandas as pd

from broker.data.universe import IndexHistory, parse_index_history


def _history() -> IndexHistory:
    intervals = pd.DataFrame(
        [
            ("OLD", "2015-01-01", "2020-01-10"),  # cambió de ticker dos veces
            ("MID", "2020-01-10", "2021-01-10"),
            ("NEW.B", "2021-01-10", None),
            ("GONE", "2015-01-01", "2018-01-10"),  # salió del índice...
            ("GONE", "2019-01-10", None),  # ...y volvió
        ],
        columns=["ticker", "start_date", "end_date"],
    )
    changes = pd.DataFrame(
        [
            ("2020-01-10", "remove", "OLD", "rename", "MID"),
            ("2020-01-10", "add", "MID", "rename", "OLD"),
            ("2021-01-10", "remove", "MID", "rename", "NEW.B"),
            ("2018-01-10", "remove", "GONE", "market cap", "XXX"),
        ],
        columns=["date", "action", "ticker", "reason", "related"],
    )
    for frame, columns in ((intervals, ["start_date", "end_date"]), (changes, ["date"])):
        for column in columns:
            frame[column] = pd.to_datetime(frame[column])
    return parse_index_history(intervals, changes)


def test_renamed_company_is_a_single_ticker() -> None:
    history = _history()
    assert set(history.intervals["ticker"]) == {"NEW-B", "GONE"}
    dates = pd.DatetimeIndex(["2014-12-31", "2015-01-01", "2020-01-10", "2026-01-01"])
    assert list(history.membership("NEW-B", dates)) == [False, True, True, True]


def test_company_that_leaves_and_returns() -> None:
    dates = pd.DatetimeIndex(["2018-01-09", "2018-01-10", "2019-01-10"])
    assert list(_history().membership("GONE", dates)) == [True, False, True]


def test_between() -> None:
    history = _history()
    assert history.between(pd.Timestamp("2018-06-01"), pd.Timestamp("2018-07-01")) == ["NEW-B"]
    assert history.between(pd.Timestamp("2018-01-01"), pd.Timestamp("2018-07-01")) == [
        "GONE",
        "NEW-B",
    ]
