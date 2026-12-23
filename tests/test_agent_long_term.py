"""Tests del agente con el capital repartido entre corto y largo plazo."""

from collections.abc import Collection
from dataclasses import replace
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from broker.brokers.base import Fill
from broker.capital.allocation import LONG_TERM
from broker.data.errors import DataSourceError
from broker.data.fundamentals import Fundamentals
from broker.risk.manager import RiskManager
from broker.risk.profiles import PROFILES, long_term_profile
from broker.scheduler.market_calendar import previous_session, session_close, session_open
from broker.strategies.long_term.fundamental import Company, FundamentalParams, levels
from broker.strategies.long_term.review import ReviewData

from .test_agent import BUY_DAY, OPENING, SIGNAL_DAY, World


def company(*, revenue: float = 1100, income: float = 110, value: float = 2200) -> Company:
    data = Fundamentals(
        filed=date(2026, 11, 1),
        period_end=date(2026, 9, 30),
        revenue=revenue,
        revenue_year_ago=1000,
        net_income=income,
        net_income_year_ago=100,
        shares=22,
        shares_filed=date(2026, 11, 1),
    )
    return Company(data, market_value=value, price=100.0, trend=90.0)


class FakeReview:
    """Revisión con las empresas que se le digan."""

    def __init__(self, companies: dict[str, Company]) -> None:
        self.companies = companies
        self.failed: frozenset[str] = frozenset()
        self.broken = False
        self.calls = 0

    def load(self, day: date, held: Collection[str]) -> ReviewData:
        self.calls += 1
        if self.broken:
            raise DataSourceError("sin datos")
        return ReviewData(self.companies, self.failed)


class LongWorld(World):
    def __init__(self, share: int = 50) -> None:
        super().__init__()
        self.review = FakeReview({"LLL": company()})
        self.agent._long_term = self.review
        self.agent.apply_allocation(share, 14, OPENING - timedelta(days=1))

    def quote(self, now: datetime, **prices: float) -> None:
        self.market.now = now
        self.market.quotes = dict(prices)
        self.agent.session_cycle(now)

    def total(self) -> float:
        return self.journal.sleeve_cash("short") + self.journal.sleeve_cash("long")

    def own(self, ticker: str, strategy: str, quantity: int = 9) -> None:
        """Posición ya comprada a 100 $."""
        self.journal.add_decision(
            at=OPENING,
            signal_date=SIGNAL_DAY,
            ticker=ticker,
            strategy=strategy,
            status="pending",
            reason="",
            score=7.0,
            reasoning={},
            price=100.0,
            stop=65.0,
            target=300.0,
        )
        decision = next(d for d in self.journal.decisions("pending") if d.ticker == ticker)
        fill = Fill("buy", ticker, quantity, 100.0, 0.0, OPENING)
        self.journal.open_position(decision, fill, fx=1.0)


def test_each_part_buys_only_with_its_own_money() -> None:
    world = LongWorld(share=50)
    assert world.journal.sleeve_cash("long") == 5_000
    world.close_day()
    assert {item.ticker: item.status for item in world.journal.decisions()} == {
        "AAA": "pending",
        "LLL": "pending",
    }
    world.quote(OPENING, AAA=100.0, LLL=100.0)
    positions = {item.ticker: item for item in world.journal.open_positions()}
    # 10 % y 5 % de los 5.000 $ de cada parte, no de los 10.000 $ de la cuenta.
    assert (positions["AAA"].quantity, positions["LLL"].quantity) == (5, 2)
    assert positions["LLL"].stop == pytest.approx(65)
    assert positions["LLL"].target == pytest.approx(300)  # PER 20 → 60
    assert world.journal.sleeve_cash("long") == pytest.approx(4_800, abs=2)
    assert world.total() == pytest.approx(world.journal.cash)

    # Meses después no hay venta por plazo.
    later = date(2027, 3, 3)
    world.market.last_day = later
    world.quote(session_close(later) - timedelta(minutes=10), LLL=101.0)
    assert "LLL" in {item.ticker for item in world.journal.open_positions()}


def test_no_long_term_by_default() -> None:
    world = LongWorld(share=0)
    world.close_day()
    assert world.review.calls == 0
    assert [item.ticker for item in world.journal.decisions()] == ["AAA"]


def test_review_once_a_month_and_sale_when_the_thesis_fails() -> None:
    world = LongWorld()
    world.own("LLL", LONG_TERM)
    world.own("GONE", LONG_TERM)
    world.own("FAIL", LONG_TERM)
    world.close_day()
    # LLL sigue bien; GONE no tiene resultados; de FAIL no se ha podido saber nada.
    sold = world.journal.get_state("long_sells") or ""
    assert "sin resultados recientes" in sold

    world.review.companies = {"LLL": company(income=-5)}
    world.review.failed = frozenset({"FAIL"})
    world.close_day(BUY_DAY)
    assert world.review.calls == 1  # todavía no ha pasado un mes
    world.journal.set_state("long_review", "")
    world.close_day(BUY_DAY)
    assert world.review.calls == 2

    next_day = date(2026, 12, 3)
    world.quote(session_open(next_day) + timedelta(minutes=5), LLL=100.0, GONE=100.0, FAIL=100.0)
    assert [item.ticker for item in world.journal.open_positions()] == ["FAIL"]
    trades = world.journal.table("trades").set_index("ticker")
    assert set(trades["reason"]) == {"thesis"}
    assert trades.loc["LLL", "note"] == "ha dejado de ganar dinero"


def test_failed_review_sells_nothing_and_is_retried() -> None:
    world = LongWorld()
    world.own("LLL", LONG_TERM)
    world.review.broken = True
    world.close_day()
    assert world.journal.get_state("long_sells") is None
    assert not world.journal.get_state("long_review")
    world.review.broken = False
    world.close_day(BUY_DAY)
    assert world.journal.get_state("long_review") == BUY_DAY.isoformat()


def test_target_rises_with_better_results_unless_set_by_hand() -> None:
    world = LongWorld()
    world.own("LLL", LONG_TERM)
    better = company(income=165)
    world.review.companies = {"LLL": better}
    world.close_day()
    (position,) = world.journal.open_positions()
    assert position.target == pytest.approx(levels(better, FundamentalParams())[1])

    world.journal.set_levels(position, stop=65.0, target=200.0, at=OPENING)
    world.journal.set_state("long_review", "")
    world.close_day(BUY_DAY)
    assert world.journal.open_positions()[0].target == 200


def test_gradual_change_of_allocation() -> None:
    world = LongWorld(share=0)
    world.own("AAA", "fake", 40)
    world.own("BBB", "manual", 40)
    # 2.000 $ libres y 8.000 $ invertidos. Largo plazo pide 5.000 $: faltan 3.000 $.
    world.agent.apply_allocation(50, 14, OPENING)
    assert world.journal.sleeve_cash("long") == pytest.approx(2_000)
    transition = world.journal.transition
    assert transition is not None and transition.remaining == pytest.approx(3_000)

    # Durante el plazo no se vende nada ni se abren posiciones de corto.
    world.quote(OPENING + timedelta(minutes=5), AAA=100.0, BBB=100.0)
    assert world.journal.table("trades").empty
    assert world.journal.sleeve_cash("short") == pytest.approx(0)

    # Al acabar, se vende solo lo necesario, con su motivo.
    last = transition.deadline
    world.market.last_day = previous_session(last)
    world.agent._strategies["fake"].max_holding_days = 99
    world.quote(session_open(last) + timedelta(hours=1), AAA=100.0, BBB=100.0)
    trades = world.journal.table("trades")
    assert trades["quantity"].sum() == 31  # 30 no llegan, por los costes
    assert set(trades["reason"]) == {"allocation"}
    assert set(trades["note"]) == {"reparto 100/0 → 50/50"}
    assert world.journal.transition is None
    assert world.journal.sleeve_cash("long") == pytest.approx(5_000)
    assert world.total() == pytest.approx(world.journal.cash)


def test_money_from_a_normal_sale_goes_to_the_other_part() -> None:
    world = LongWorld(share=0)
    world.own("AAA", "fake", 90)
    world.agent.apply_allocation(50, 14, OPENING)
    world.quote(OPENING + timedelta(minutes=5), AAA=60.0)
    # El precio se ha movido demasiado para fiarse: no se vende.
    assert world.journal.table("trades").empty
    world.quote(OPENING + timedelta(minutes=10), AAA=66.0)
    (position,) = world.journal.open_positions()
    world.journal.set_levels(position, stop=80.0, target=300.0, at=OPENING)
    world.quote(OPENING + timedelta(minutes=15), AAA=79.0)
    assert list(world.journal.table("trades")["reason"]) == ["stop"]
    assert world.journal.sleeve_cash("long") == pytest.approx(5_000)
    assert world.journal.transition is None


def test_a_new_percentage_replaces_the_transition() -> None:
    world = LongWorld(share=0)
    world.own("AAA", "fake", 90)
    world.agent.apply_allocation(50, 14, OPENING)
    world.agent.apply_allocation(0, 14, OPENING)
    # Los 1.000 $ que ya se habían pasado vuelven.
    assert world.journal.transition is None
    assert world.journal.sleeve_cash("long") == pytest.approx(0)
    world.agent.apply_allocation(0, 14, OPENING)  # repetirlo no hace nada
    changes = world.journal.table("config_changes")
    assert (changes["name"] == "allocation").sum() == 2


def test_allocation_is_not_corrected_when_the_parts_drift() -> None:
    world = LongWorld(share=50)
    world.own("LLL", LONG_TERM, 40)
    world.agent.apply_allocation(50, 14, OPENING)
    assert world.journal.transition is None


def test_losses_of_the_whole_account_stop_both_parts() -> None:
    world = LongWorld(share=50)
    world.journal.record_equity(SIGNAL_DAY, cash=11_000, invested=0, benchmark_close=1)
    for sleeve in ("short", "long"):
        account = world.agent._sleeve_account(BUY_DAY, sleeve)  # type: ignore[arg-type]
        (reason, *_) = world.agent._risk_for(sleeve).buying_halted(account)  # type: ignore[arg-type]
        assert "9.1%" in reason


def test_long_term_limits_stay_under_the_hard_limits() -> None:
    for profile in PROFILES.values():
        limits = long_term_profile(profile)
        assert limits.max_exposure_pct == profile.max_exposure_pct
        RiskManager(replace(limits), 0.001)


def test_same_stock_cannot_be_in_both_parts() -> None:
    world = LongWorld()
    world.own("AAA", LONG_TERM)
    world.review.companies = {"AAA": company()}
    world.close_day()
    decision = next(d for d in world.journal.decisions() if d.strategy == "fake")
    assert (decision.status, decision.reason) == ("discarded", "riesgo: ya está en cartera")
    assert pd.isna(world.journal.table("trades")["note"]).sum() == 0


def test_long_term_respects_the_chosen_strategy() -> None:
    world = LongWorld()
    world.review.companies = {name: company() for name in ("AUTO", "MINE", "OTHER", "AAA")}
    world.journal.set_strategy_choice("MINE", LONG_TERM, OPENING)
    world.journal.set_strategy_choice("OTHER", "breakout", OPENING)
    world.close_day()
    bought = {d.ticker for d in world.journal.decisions("pending") if d.strategy == LONG_TERM}
    assert bought == {"AUTO", "MINE"}  # AAA ya la va a comprar corto plazo
