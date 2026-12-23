"""Tests del fondo del S&P 500: cálculos, riesgo y agente."""

from datetime import date, timedelta

import pytest

from broker.capital.allocation import sleeve_of
from broker.capital.fund import FundOrder, FundRules, adjustment, buying_account, holding
from broker.risk.manager import AccountSnapshot, Order, RiskManager
from broker.risk.profiles import PROFILES
from broker.scheduler.agent import BENCHMARK
from broker.scheduler.market_calendar import session_open
from tests.test_agent import BUY_DAY, OPENING, World

NEXT_DAY = session_open(date(2026, 12, 3)) + timedelta(minutes=5)


class FundWorld(World):
    """El mismo mundo de los tests del agente, con el fondo activado. SPY también vale 100."""

    def __init__(self, rules: FundRules | None = None) -> None:
        super().__init__()
        self.rules(rules or FundRules())
        self.market.quotes[BENCHMARK] = 100.0

    def rules(self, rules: FundRules) -> None:
        self.agent._fund = rules
        self.agent._done_today.clear()

    @property
    def units(self) -> int:
        return self.journal.fund().quantity

    def equity(self) -> float:
        return self.agent._account(BUY_DAY).equity


def test_oldest_units_are_sold_first() -> None:
    result = holding(
        [
            FundOrder("buy", 10, 100.0, 1.0),
            FundOrder("buy", 10, 200.0, 2.0),
            FundOrder("sell", 15, 300.0, 3.0),
        ]
    )
    assert result.quantity == 5
    assert result.cost == pytest.approx(5 * 200.2)
    assert result.realized == pytest.approx(15 * 300 - 3 - 1001 - 5 * 200.2)


def test_strategies_see_only_their_share_and_the_fund_as_cash() -> None:
    account = AccountSnapshot(
        cash=1_000, position_values={"AAA": 500}, position_quantities={"AAA": 5}, fund=8_500
    )
    limited = buying_account(account, 0.30, 0.0)
    assert (limited.equity, limited.cash) == (pytest.approx(3_000), pytest.approx(2_500))
    whole = buying_account(account, 1.0, 0.0)
    assert (whole.equity, whole.cash) == (pytest.approx(10_000), pytest.approx(9_500))


def test_losses_that_stop_buying_are_measured_on_the_whole_account() -> None:
    account = AccountSnapshot(cash=1_000, fund=8_000, previous_day_equity=10_000)
    limited = buying_account(account, 0.30, 0.0)
    risk = RiskManager(PROFILES["moderate"], 0.001)
    assert risk.buying_halted(limited) == risk.buying_halted(account) != []


def test_small_differences_are_not_worth_an_order() -> None:
    rules = FundRules()
    assert adjustment(rules, AccountSnapshot(cash=1_150, fund=8_850), 100, 88, 0.0) == 0
    assert adjustment(rules, AccountSnapshot(cash=700, fund=9_300), 100, 93, 0.0) == -3
    assert adjustment(rules, AccountSnapshot(cash=10_000), 100, 0, 0.0) == 90


def test_risk_manager_checks_fund_orders() -> None:
    risk = RiskManager(PROFILES["moderate"], 0.001)
    account = AccountSnapshot(cash=1_000)
    assert risk.check_fund(Order("buy", "SPY", 9, 100.0), account, 0).passed
    assert not risk.check_fund(Order("buy", "SPY", 10, 100.0), account, 0).passed
    assert not risk.check_fund(Order("sell", "SPY", 2, 100.0), account, 1).passed
    stopped = AccountSnapshot(cash=1_000, stopped=True)
    assert not risk.check_fund(Order("buy", "SPY", 1, 100.0), stopped, 0).passed
    assert risk.check_fund(Order("sell", "SPY", 1, 100.0), stopped, 1).passed
    # Una compra normal sigue necesitando stop.
    assert not risk.check(Order("buy", "AAA", 1, 100.0), account).passed


def test_idle_money_goes_to_the_fund_once_a_day() -> None:
    world = FundWorld()
    world.trade(OPENING, 100.0)
    assert world.units == 89
    assert world.journal.cash == pytest.approx(10_000 - 89 * 100.05 * 1.001)
    world.trade(OPENING + timedelta(minutes=5), 100.0)
    assert len(world.journal.rows("fund_orders")) == 1


def test_fund_is_sold_to_pay_for_a_purchase_within_the_share() -> None:
    # Casi sin efectivo: la compra obliga a vender fondo.
    world = FundWorld(FundRules(min_cash=0.0, band=0.0))
    world.trade(OPENING - timedelta(days=1), 100.0)
    assert world.journal.cash < 200
    world.close_day()
    world.trade(OPENING, 100.0)
    (position,) = world.journal.open_positions()
    # Un hueco del 10 % sobre el 30 % de la cuenta, en vez de sobre toda ella.
    assert position.quantity == 2
    assert [row["side"] for row in world.journal.rows("fund_orders")][:2] == ["buy", "sell"]
    assert world.journal.cash >= 0


def test_purchase_waits_if_the_fund_cannot_be_sold() -> None:
    world = FundWorld(FundRules(min_cash=0.0, band=0.0))
    world.trade(OPENING - timedelta(days=1), 100.0)
    world.close_day()
    del world.market.quotes[BENCHMARK]
    world.trade(OPENING, 100.0)
    assert world.journal.open_positions() == []
    assert world.journal.decisions()[0].status == "pending"
    world.market.quotes[BENCHMARK] = 100.0
    world.trade(OPENING + timedelta(minutes=5), 100.0)
    assert len(world.journal.open_positions()) == 1


def test_stop_button_blocks_the_fund_but_turning_it_off_sells() -> None:
    world = FundWorld()
    world.journal.stopped = True
    world.trade(OPENING, 100.0)
    assert world.units == 0
    world.journal.stopped = False
    world.trade(OPENING + timedelta(minutes=5), 100.0)
    assert world.units > 0

    world.journal.stopped = True
    world.rules(FundRules(enabled=False))
    world.trade(OPENING + timedelta(minutes=10), 100.0)
    assert world.units == 0
    assert world.journal.cash == pytest.approx(10_000, rel=0.01)


def test_without_rules_the_agent_never_touches_the_fund() -> None:
    world = FundWorld()
    world.trade(OPENING, 100.0)
    units = world.units
    world.agent._fund = None
    world.agent._done_today.clear()
    world.trade(OPENING + timedelta(minutes=5), 100.0)
    assert world.units == units


def test_account_value_follows_the_fund() -> None:
    world = FundWorld()
    world.trade(OPENING, 100.0)
    before = world.equity()
    world.market.quotes[BENCHMARK] = 110.0
    world.trade(OPENING + timedelta(minutes=5), 100.0)
    assert world.equity() - before == pytest.approx(89 * 10)
    world.close_day(BUY_DAY)
    (row,) = world.journal.rows("equity")
    assert row["cash"] + row["invested"] == pytest.approx(world.equity())


def test_possible_split_does_not_trade() -> None:
    world = FundWorld()
    world.trade(OPENING, 100.0)
    world.market.quotes[BENCHMARK] = 50.0
    world.trade(NEXT_DAY, 100.0)
    assert len(world.journal.rows("fund_orders")) == 1
    assert world.journal.fund_price[1] == 100.0


def test_fund_is_sold_to_move_money_to_the_long_term() -> None:
    world = FundWorld()
    world.trade(OPENING, 100.0)
    total = world.equity()
    world.agent.apply_allocation(60, 14, OPENING)
    world.trade(OPENING + timedelta(minutes=5), 100.0)
    assert world.journal.transition is None  # sin esperar al plazo
    assert world.journal.sleeve_cash("long") == pytest.approx(total * 0.6, rel=0.001)
    assert world.journal.sleeve_cash("short") >= 0
    assert sleeve_of("fund") == "short"
