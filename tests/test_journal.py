"""Tests del diario, el evaluador y los informes."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from broker.brokers.base import Fill
from broker.data.errors import DataSourceError
from broker.journal.evaluator import evaluate_decisions
from broker.journal.report import decisions_report, equity_report, trades_report
from broker.journal.schema import MIGRATIONS
from broker.journal.store import Decision, Journal, Position, database_path

NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
DAY = date(2026, 12, 1)


@pytest.fixture
def journal() -> Journal:
    journal = Journal(":memory:")
    journal.start_account(10_000.0)
    return journal


def _decide(journal: Journal, ticker: str = "AAA", status: str = "pending") -> bool:
    return journal.add_decision(
        at=NOW,
        signal_date=DAY,
        ticker=ticker,
        strategy="fake",
        status=status,
        reason="",
        score=7.0,
        reasoning={"details": ["ñ"]},
        price=100.0,
        stop=95.0,
        target=110.0,
    )


def _buy(journal: Journal, quantity: int = 10) -> tuple[Decision, Position]:
    _decide(journal)
    decision = journal.decisions("pending")[0]
    fill = Fill("buy", "AAA", quantity, 100.0, 1.0, NOW)
    journal.open_position(decision, fill, fx=1.0)
    return decision, journal.open_positions()[0]


def test_account_and_state_survive_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "broker.db"
    first = Journal(path)
    first.start_account(5_000.0)
    first.stopped = True
    first.close()
    second = Journal(path)
    second.start_account(9_999.0)  # ya estaba iniciada: no cambia nada
    assert second.cash == 5_000.0
    assert second.stopped
    second.close()


def test_repeated_signal_is_not_duplicated(journal: Journal) -> None:
    assert _decide(journal)
    assert not _decide(journal)
    assert len(journal.decisions()) == 1


def test_buy_and_partial_sells(journal: Journal) -> None:
    _, position = _buy(journal)
    assert journal.cash == pytest.approx(8_999.0)
    assert journal.decisions()[0].status == "executed"
    assert journal.buys_between(NOW, NOW + timedelta(days=1), "short") == 1

    # Vende 4 de 10 a 110 $: gana 40 $ menos 0,40 $ (compra) y 0,50 $ (venta).
    fill = Fill("sell", "AAA", 4, 110.0, 0.5, NOW + timedelta(days=2))
    trade = journal.close_position(position, fill, reason="target", fx=1.1, kind="simulated")
    assert trade.pnl == pytest.approx(39.1)
    assert trade.pnl_eur == pytest.approx(439.5 / 1.1 - 400.4)
    rest = journal.open_positions()[0]
    assert rest.quantity == 6
    assert rest.entry_commission == pytest.approx(0.6)

    # Repetir la venta con la posición antigua no puede vender dos veces.
    with pytest.raises(RuntimeError, match="ha cambiado"):
        journal.close_position(position, fill, reason="target", fx=1.1, kind="simulated")

    fill = Fill("sell", "AAA", 6, 90.0, 0.6, NOW)
    journal.close_position(rest, fill, reason="stop", fx=None, kind="simulated")
    assert journal.open_positions() == []
    # El dinero cuadra: capital inicial más la suma de ganancias y pérdidas.
    assert journal.cash == pytest.approx(10_000.0 + journal.table("trades")["pnl"].sum())
    assert "1 operaciones sin tipo de cambio" in trades_report(journal)


def test_failed_buy_changes_nothing(journal: Journal) -> None:
    decision, _ = _buy(journal)
    cash = journal.cash
    with pytest.raises(RuntimeError, match="ya no está pendiente"):
        fill = Fill("buy", "AAA", 10, 100.0, 1.0, NOW)
        journal.open_position(decision, fill, fx=1.0)
    assert journal.cash == cash
    assert len(journal.open_positions()) == 1


def test_split_keeps_the_cost(journal: Journal) -> None:
    _, position = _buy(journal)
    journal.apply_split(position, 0.5)
    after = journal.open_positions()[0]
    assert (after.quantity, after.entry_price) == (20, 50.0)
    assert (after.stop, after.target, after.reference_close) == (47.5, 55.0, 50.0)


def test_config_changes_are_recorded_once(journal: Journal) -> None:
    assert journal.record_config({"risk": "moderate"}, NOW) == ["risk"]
    assert journal.record_config({"risk": "moderate"}, NOW) == []
    assert journal.record_config({"risk": "aggressive"}, NOW) == ["risk"]
    changes = journal.table("config_changes")
    assert list(changes["new_value"]) == ["moderate", "aggressive"]
    assert changes["old_value"].iloc[1] == "moderate"


def test_equity_before(journal: Journal) -> None:
    assert journal.equity_before(DAY) is None
    journal.record_equity(DAY, cash=4_000.0, invested=6_500.0, benchmark_close=500.0)
    assert journal.equity_before(DAY) is None
    assert journal.equity_before(DAY + timedelta(days=1)) == 10_500.0
    assert "+5.00 %" in equity_report(journal)


class RisingSource:
    """El activo sube 1 $ por sesión desde 100 $; el índice no se mueve."""

    name = "rising"

    def get_daily_prices(self, ticker: str, start: date, end: date) -> pd.DataFrame:
        if ticker == "BAD":
            raise DataSourceError("Sin datos")
        index = pd.bdate_range(start, end, name="date")
        step = 0.0 if ticker == "SPY" else 1.0
        return pd.DataFrame({"close": [100 + step * i for i in range(len(index))]}, index=index)


def test_evaluator_includes_discarded_and_waits_for_each_horizon(journal: Journal) -> None:
    _decide(journal, "AAA", "discarded")
    _decide(journal, "BAD", "discarded")
    source = RisingSource()
    assert evaluate_decisions(journal, source, "SPY", DAY) == 0
    assert evaluate_decisions(journal, source, "SPY", date(2026, 12, 9)) == 2  # 1 y 7 días
    assert evaluate_decisions(journal, source, "SPY", date(2026, 12, 9)) == 0
    table = journal.table("evaluations")
    assert list(table["return_pct"]) == pytest.approx([1.0, 5.0])
    assert list(table["benchmark_return_pct"]) == [0.0, 0.0]
    assert "discarded" in decisions_report(journal)


def test_empty_reports_and_bad_input(journal: Journal) -> None:
    for report in (trades_report, decisions_report, equity_report):
        assert "Todavía no hay" in report(journal)
    with pytest.raises(ValueError, match="desconocida"):
        journal.table("state; DROP TABLE trades")
    assert database_path("sqlite:///data/broker.db") == Path("data/broker.db")
    with pytest.raises(ValueError, match="sqlite"):
        database_path("postgres://x")


def test_old_database_is_migrated_once_by_many_connections(tmp_path: Path) -> None:
    """El agente y varias peticiones del panel abren a la vez una base de datos antigua."""
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(MIGRATIONS[0] + "PRAGMA user_version = 1;")
    old.execute("INSERT INTO state VALUES ('cash', '123.0')")
    old.commit()
    old.close()

    def open_and_read(_: int) -> float:
        journal = Journal(path)
        try:
            assert journal.active_orders() == []
            return journal.cash
        finally:
            journal.close()

    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(open_and_read, range(16))) == [123.0] * 16
