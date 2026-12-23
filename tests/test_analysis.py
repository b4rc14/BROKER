"""Tests del motor de análisis (con precios y noticias inventados)."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from broker.analysis.engine import WEIGHTS, Analysis, analyze
from broker.analysis.news import assess_news
from broker.analysis.simulation import monte_carlo, replay_rule, stable_seed
from broker.data.events import CompanyEvents, Headline, parse_headlines, parse_next_earnings
from broker.strategies.short_term.breakout import BreakoutStrategy

TODAY = date(2026, 12, 23)


def _prices(drift: float, days: int = 300, volume: int = 10_000_000) -> pd.DataFrame:
    """Precios al azar (siempre los mismos) con una tendencia diaria `drift`."""
    changes = np.random.default_rng(1).normal(drift, 0.01, days)
    close = 100 * np.cumprod(1 + changes)
    index = pd.bdate_range(end=TODAY, periods=days, name="date")
    return pd.DataFrame(
        {
            "open": close,
            "high": close * 1.005,
            "low": close * 0.995,
            "close": close,
            "volume": volume,
        },
        index=index,
    )


def _simulate(prices: pd.DataFrame, seed: int = 1):  # type: ignore[no-untyped-def]
    close = float(prices["close"].iloc[-1])
    return monte_carlo(prices, stop=close * 0.96, target=close * 1.08, horizon_days=15, seed=seed)


def test_monte_carlo_is_deterministic_and_follows_the_trend() -> None:
    rising, falling = _simulate(_prices(0.004)), _simulate(_prices(-0.004))
    assert rising == _simulate(_prices(0.004))
    assert rising.target_probability > falling.target_probability
    assert rising.expected_r > 0 > falling.expected_r
    assert rising.target_probability + rising.stop_probability <= 1


def test_monte_carlo_with_certain_outcomes() -> None:
    """Si todos los días sube un 1 %, siempre se llega al objetivo (+2R)."""
    close = 100 * np.cumprod(np.full(100, 1.01))
    frame = pd.DataFrame({"low": close, "high": close, "close": close})
    last = float(close[-1])
    result = monte_carlo(frame, stop=last * 0.98, target=last * 1.04, horizon_days=15, seed=1)
    assert result is not None
    assert result.target_probability == 1
    assert result.expected_r == pytest.approx(2.0)


def test_monte_carlo_needs_history_and_valid_levels() -> None:
    assert _simulate(_prices(0.0, days=30)) is None
    assert monte_carlo(_prices(0.0), stop=500, target=600, horizon_days=5, seed=1) is None


def test_stable_seed_depends_only_on_arguments() -> None:
    assert stable_seed("AAA", 1) == stable_seed("AAA", 1) != stable_seed("AAB", 1)


def test_replay_without_signals() -> None:
    assert replay_rule(_prices(0.0), BreakoutStrategy()).trades == 0


def test_news_alerts_lower_the_score_and_old_news_do_not_count() -> None:
    events = CompanyEvents(
        headlines=(
            Headline("Company sued over accounting fraud", TODAY),
            Headline("Company opens a new office", TODAY),
            Headline("Company under investigation", TODAY - timedelta(days=30)),
        )
    )
    news = assess_news(events, TODAY)
    assert news.score == 7.5
    assert news.veto is None
    assert assess_news(None, TODAY).score == 5.0


@pytest.mark.parametrize(("days", "vetoed"), [(0, True), (3, True), (4, False), (-1, False)])
def test_upcoming_earnings_veto(days: int, vetoed: bool) -> None:
    events = CompanyEvents(next_earnings=TODAY + timedelta(days=days))
    assert (assess_news(events, TODAY).veto is not None) == vetoed


def test_parse_yahoo_events_ignores_bad_items() -> None:
    raw = [
        {"content": {"title": " Good \n news ", "pubDate": "2026-12-23T11:00:00Z"}},
        {"content": {"title": "No date"}},
        {"content": None},
        "garbage",
    ]
    assert parse_headlines(raw) == (Headline("Good news", TODAY),)
    calendar = {"Earnings Date": [date(2026, 11, 1), date(2027, 2, 24)]}
    assert parse_next_earnings(calendar, TODAY) == date(2027, 2, 24)
    assert parse_next_earnings({}, TODAY) is None


def _analyze(prices: pd.DataFrame, events: CompanyEvents | None = None) -> Analysis:
    close = float(prices["close"].iloc[-1])
    return analyze(
        ticker="AAA",
        prices=prices,
        stop=close * 0.96,
        target=close * 1.08,
        strategy=BreakoutStrategy(),
        events=events,
        today=TODAY,
    )


def test_analysis_scores_and_explains() -> None:
    good, bad = _analyze(_prices(0.004)), _analyze(_prices(-0.004))
    assert sum(WEIGHTS.values()) == pytest.approx(1)
    assert set(good.components) == set(WEIGHTS)
    assert 0 <= bad.score < good.score <= 10
    assert good == _analyze(_prices(0.004))
    assert good.rejection(min_score=5.0) is None
    assert "inferior al mínimo" in str(good.rejection(min_score=10.0))


def test_analysis_vetoes() -> None:
    assert "liquidez" in str(_analyze(_prices(0.004, volume=10)).rejection(0.0))
    assert "histórico" in str(_analyze(_prices(0.004, days=30)).rejection(0.0))
    soon = CompanyEvents(next_earnings=TODAY + timedelta(days=1))
    assert "resultados" in str(_analyze(_prices(0.004), soon).rejection(0.0))
