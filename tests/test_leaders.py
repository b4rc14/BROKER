"""Tests de los líderes mundiales: candidatas, elección, topes y motor con huecos."""

import numpy as np
import pandas as pd
import pytest

from broker.backtest.holdings import HoldingsConfig, HoldingsResult, run_holdings
from broker.data.world import MISSING, WORLD
from broker.strategies.long_term.leaders import (
    HOME,
    LeadersParams,
    Profile,
    choose_leaders,
    leader_scores,
    most_traded,
)

DAYS = pd.bdate_range("2024-01-01", periods=12)
FREE = HoldingsConfig(positions=1, review_days=100, max_days=100, target=0.10, cost_rate=0.0)


def _run(
    prices: list[float], config: HoldingsConfig = FREE, fund: pd.DataFrame | None = None
) -> HoldingsResult:
    """Una sola acción, que se compra en la segunda sesión. La apertura es igual al cierre."""
    values = [*prices, *[float("nan")] * (len(DAYS) - len(prices))]
    frame = pd.DataFrame({"AAA": values}, index=DAYS)
    return run_holdings(
        frame, frame, lambda *_: ["AAA"], config, start=pd.Timestamp(DAYS[0]), fund=fund
    )


def test_scores_prefer_the_biggest_gain_in_uptrend() -> None:
    days = pd.bdate_range("2022-01-03", periods=300)
    steps = np.arange(300)
    closes = pd.DataFrame(
        {"mucho": 1.002**steps, "poco": 1.001**steps, "baja": 0.999**steps}, index=days
    )
    last = leader_scores(closes, LeadersParams()).iloc[-1]
    assert last["mucho"] > last["poco"] > 0
    assert np.isnan(last["baja"])
    # Con lo que se sabía ese día sale lo mismo: no se usa el futuro.
    before = leader_scores(closes.iloc[:280], LeadersParams()).iloc[-1]
    pd.testing.assert_series_equal(before, leader_scores(closes, LeadersParams()).iloc[279])


def test_most_traded_counts_only_members() -> None:
    days = pd.bdate_range("2024-01-01", periods=130)
    volumes = {"US1": 9.0, "US2": 5.0, "US3": 3.0, "JP1": 2.0, "JP2": 1.0}
    money = pd.DataFrame({ticker: [value] * 130 for ticker, value in volumes.items()}, index=days)
    members = money > 0
    members["US1"] = False  # la que más mueve, pero no está en el índice
    profiles = {t: Profile(HOME if t.startswith("US") else "Japón", "") for t in volumes}
    params = LeadersParams(most_traded_home=1, most_traded_abroad=1)
    last = most_traded(money, members, profiles, params).iloc[-1]
    # US1 no le quita el sitio a US2, y las extranjeras se comparan entre ellas.
    assert list(last[last].index) == ["US2", "JP1"]


def test_limits_by_sector_country_and_month() -> None:
    params = LeadersParams(
        positions=6, buys_per_review=6, max_per_sector=2, max_home=3, max_per_country=1
    )
    profiles = {
        "US1": Profile(HOME, "Energy"),
        "US2": Profile(HOME, "Energy"),
        "US3": Profile(HOME, "Energy"),
        "US4": Profile(HOME, ""),
        "US5": Profile(HOME, ""),
        "JP1": Profile("Japón", "Financials"),
        "JP2": Profile("Japón", "Health Care"),
        "FR1": Profile("Francia", "Energy"),
        "BR1": Profile("Brasil", "Materials"),
    }
    # US3 y FR1 pasan el tope de energía; US5, el de EE. UU.; JP2, el de Japón.
    chosen = choose_leaders(list(profiles), [], profiles, params)
    assert chosen == ["US1", "US2", "US4", "JP1", "BR1"]
    # Lo que ya hay en cartera también cuenta.
    held = ["US1", "US2", "US4", "BR1", "JP2"]
    assert choose_leaders(["US5", "JP1", "FR1"], held, profiles, params) == []
    # Aunque sobren huecos, no se compran más de dos en un mes.
    monthly = LeadersParams()
    assert choose_leaders(["US1", "JP1", "BR1"], [], profiles, monthly) == ["US1", "JP1"]


def test_sells_at_the_target_or_at_the_deadline() -> None:
    result = _run([100, 100, 105, 111, 120, 130])
    (trade,) = result.trades.to_dict("records")
    # Cierra a 111, un 11 % arriba, y se vende en la apertura siguiente, a 120.
    assert (trade["sessions"], trade["return_pct"]) == (3, pytest.approx(20.0))
    late = _run([100, 100, 90, 80, 70, 60, 50], HoldingsConfig(1, 100, 3, 0.10, 0.0))
    assert late.trades["return_pct"].tolist() == [pytest.approx(-40.0)]


def test_hit_rate_includes_positions_still_open() -> None:
    result = _run([100, 100, *[90.0] * 10])
    assert result.trades.empty
    assert result.open_returns.to_dict() == {"AAA": pytest.approx(-10.0)}
    assert result.summary()["acierto_con_abiertas_pct"] == 0.0


def test_costs_and_companies_that_disappear() -> None:
    config = HoldingsConfig(1, 100, 100, None, cost_rate=0.01)
    result = _run([100, 100, 80], config)
    # Deja de cotizar: se cobra su último precio.
    assert result.trades["return_pct"].tolist() == [pytest.approx((0.8 * 0.99 / 1.01 - 1) * 100)]
    assert result.equity.iloc[-1] == pytest.approx(0.8 * 0.99 / 1.01)


def test_free_money_goes_to_the_fund() -> None:
    price = 100 * 1.01 ** np.arange(len(DAYS))
    fund = pd.DataFrame({"open": price, "close": price}, index=DAYS)
    half = HoldingsConfig(positions=2, review_days=100, max_days=100, target=None, cost_rate=0.0)
    result = _run([100.0] * len(DAYS), half, fund)
    # La primera sesión, todo en el fondo; desde la segunda, la mitad en una acción que no se mueve.
    grown = 1.01 ** (len(DAYS) - 2)
    assert result.equity.iloc[-1] == pytest.approx(1.01 * (0.5 + 0.5 * grown))
    assert result.invested.iloc[1] == pytest.approx(0.5)


def test_world_list_is_diverse() -> None:
    assert len(WORLD) > 100 and all(ticker == item.ticker for ticker, item in WORLD.items())
    assert len({item.country for item in WORLD.values()}) >= 25
    sectors = pd.Series([item.sector for item in WORLD.values()]).value_counts(normalize=True)
    assert len(sectors) == 10 and sectors["Information Technology"] < 0.20
    assert not {item.name for item in WORLD.values()} & set(MISSING)
