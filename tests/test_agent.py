"""Tests del agente completo, con mercado, noticias y avisos inventados."""

import threading
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from broker.brokers.base import Fill
from broker.brokers.simulated import SimulatedBroker
from broker.data.errors import DataSourceError
from broker.data.events import CompanyEvents
from broker.data.quotes import Quote
from broker.journal.store import Journal
from broker.risk.manager import RiskManager
from broker.risk.profiles import PROFILES
from broker.scheduler.agent import Agent, DataNotReadyError
from broker.scheduler.market_calendar import session_close, session_open
from broker.scheduler.runner import Runner, last_closed_session

SIGNAL_DAY = date(2026, 12, 1)  # martes
BUY_DAY = date(2026, 12, 2)
OPENING = session_open(BUY_DAY) + timedelta(minutes=5)


class FakeMarket:
    """Fuente de precios, cotizaciones y noticias. Todos los cierres valen 100 al final."""

    name = "fake"

    def __init__(self) -> None:
        self.now = OPENING
        self.quotes: dict[str, float] = {}
        self.stale = False
        self.scale = 1.0  # 0.5 simula que la fuente ha aplicado un split 2x1
        self.last_day = date(2026, 12, 31)

    def get_daily_prices(self, ticker: str, start: date, end: date) -> pd.DataFrame:
        index = pd.bdate_range(date(2024, 1, 1), min(end, self.last_day), name="date")
        # Tendencia alcista suave que termina en 100 el día de la señal.
        offset = (index - pd.Timestamp(SIGNAL_DAY)).days.to_numpy()
        noise = np.random.default_rng(3).normal(0, 0.004, len(index))
        noise[offset >= 0] = 0
        close = 100 * np.exp(0.0015 * np.minimum(offset, 0) + noise) * self.scale
        frame = pd.DataFrame(
            {
                "open": close,
                "high": close * 1.004,
                "low": close * 0.996,
                "close": close,
                "volume": 10_000_000,
            },
            index=index,
        ).loc[pd.Timestamp(start) :]
        if frame.empty:
            raise DataSourceError("Sin datos")
        return frame

    def get_quote(self, ticker: str) -> Quote:
        if ticker not in self.quotes:
            raise DataSourceError("Sin cotización")
        return Quote(self.quotes[ticker], self.now - timedelta(hours=2 if self.stale else 0))

    def get_events(self, ticker: str, today: date) -> CompanyEvents:
        return CompanyEvents()


class OneDayStrategy:
    """Señal de compra solo el SIGNAL_DAY, con stop en 95 y objetivo en 110."""

    name = "fake"
    max_holding_days = 5

    def signals(self, prices: pd.DataFrame) -> pd.DataFrame:
        entry = prices.index == pd.Timestamp(SIGNAL_DAY)
        result = pd.DataFrame({"entry": entry}, index=prices.index)
        result["stop"] = np.where(entry, 95.0, np.nan)
        result["target"] = np.where(entry, 110.0, np.nan)
        return result


class FakeNotifier:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.commands: list[str] = []

    def send(self, text: str) -> None:
        self.sent.append(text)

    def poll_commands(self) -> list[str]:
        commands, self.commands = self.commands, []
        return commands


class World:
    """Agente con todas sus piezas falsas a mano."""

    def __init__(self, trading_enabled: bool = True) -> None:
        self.market = FakeMarket()
        self.notifier = FakeNotifier()
        self.journal = Journal(":memory:")
        self.journal.start_account(10_000.0)
        broker = SimulatedBroker()
        self.agent = Agent(
            journal=self.journal,
            prices=self.market,
            quotes=self.market,
            events=self.market,
            broker=broker,
            risk=RiskManager(PROFILES["moderate"], broker.commission_rate),
            notifier=self.notifier,
            strategies=[OneDayStrategy()],
            watchlist=["AAA"],
            trading_enabled=trading_enabled,
        )

    def close_day(self, day: date = SIGNAL_DAY) -> None:
        self.agent.closing_cycle(day, session_close(day) + timedelta(hours=1))

    def trade(self, now: datetime, price: float) -> None:
        self.market.now, self.market.quotes["AAA"] = now, price
        self.agent.session_cycle(now)

    def statuses(self) -> list[tuple[str, str]]:
        return [(item.status, item.reason) for item in self.journal.decisions()]


@pytest.fixture
def world() -> World:
    return World()


def test_full_cycle_signal_buy_and_target(world: World) -> None:
    world.close_day()
    assert world.statuses()[0][0] == "pending"
    world.close_day()  # repetir el cierre no duplica nada
    assert len(world.journal.decisions()) == 1

    world.trade(OPENING, 101.0)
    position = world.journal.open_positions()[0]
    assert position.quantity == 9  # el 10 % de 10.000 $ a 101 $ por acción
    assert position.entry_price == pytest.approx(101 * 1.0005)

    world.trade(OPENING + timedelta(minutes=5), 105.0)
    assert len(world.journal.open_positions()) == 1  # ni vende ni vuelve a comprar

    world.trade(OPENING + timedelta(minutes=10), 111.0)
    assert world.journal.open_positions() == []
    trades = world.journal.table("trades")
    assert list(trades["reason"]) == ["target"]
    assert world.journal.cash == pytest.approx(10_000 + trades["pnl"].sum())
    assert any("He comprado" in text for text in world.notifier.sent)
    assert any("He cerrado" in text for text in world.notifier.sent)


def test_stop_and_time_exits(world: World) -> None:
    world.close_day()
    world.trade(OPENING, 100.0)
    last_day = date(2026, 12, 8)  # quinta sesión, contando la de compra
    world.trade(session_open(last_day) + timedelta(hours=1), 100.0)
    assert len(world.journal.open_positions()) == 1
    world.trade(session_close(last_day) - timedelta(minutes=10), 100.0)
    assert list(world.journal.table("trades")["reason"]) == ["time"]

    other = World()
    other.close_day()
    other.trade(OPENING, 100.0)
    other.trade(OPENING + timedelta(minutes=5), 94.0)
    assert list(other.journal.table("trades")["reason"]) == ["stop"]


def test_stop_button_blocks_buys_but_not_sells(world: World) -> None:
    world.close_day()
    world.trade(OPENING, 100.0)
    world.journal.stopped = True
    world.trade(OPENING + timedelta(minutes=5), 94.0)
    assert world.journal.open_positions() == []

    other = World()
    other.close_day()
    other.journal.stopped = True
    other.trade(OPENING, 100.0)
    assert other.journal.open_positions() == []
    assert "botón de parada" in other.statuses()[0][1]


@pytest.mark.parametrize(
    ("now", "price", "reason"),
    [
        (OPENING, 94.0, "ha saltado"),
        (OPENING, 111.0, "ha saltado"),
        (OPENING + timedelta(hours=2), 100.0, "momento de compra"),
        (OPENING + timedelta(days=1), 100.0, "momento de compra"),
    ],
)
def test_pending_buy_is_cancelled(world: World, now: datetime, price: float, reason: str) -> None:
    world.close_day()
    world.trade(now, price)
    status, why = world.statuses()[0]
    assert status == "cancelled"
    assert reason in why
    assert world.journal.cash == 10_000.0


def test_stale_quotes_are_never_used(world: World) -> None:
    world.close_day()
    world.market.stale = True
    world.trade(OPENING, 100.0)
    assert world.statuses()[0][0] == "pending"  # se reintenta
    world.market.stale = False
    world.trade(OPENING, 100.0)
    world.market.stale = True
    world.trade(OPENING, 90.0)
    world.trade(OPENING, 90.0)
    assert len(world.journal.open_positions()) == 1
    assert sum("Sin precio de AAA" in text for text in world.notifier.sent) == 1


def test_split_does_not_trigger_the_stop(world: World) -> None:
    world.close_day()
    world.trade(OPENING, 100.0)
    before = world.journal.open_positions()[0]
    next_day = OPENING + timedelta(days=1)

    # El precio ya es la mitad, pero la fuente todavía no ha reajustado el histórico.
    world.trade(next_day, 50.0)
    assert world.journal.open_positions() == [before]

    world.market.scale = 0.5
    world.trade(next_day + timedelta(minutes=5), 50.0)
    after = world.journal.open_positions()[0]
    assert after.quantity == 2 * before.quantity
    assert after.stop == 47.5
    assert world.journal.table("trades").empty


def test_record_only_mode_never_trades() -> None:
    world = World(trading_enabled=False)
    world.close_day()
    world.trade(OPENING, 100.0)
    assert world.statuses()[0][0] == "recorded"
    assert world.journal.open_positions() == []


def test_closing_waits_for_todays_prices(world: World) -> None:
    world.market.last_day = date(2026, 11, 30)
    with pytest.raises(DataNotReadyError):
        world.close_day()
    assert world.journal.table("equity").empty


def test_daily_loss_stops_new_buys(world: World) -> None:
    world.close_day()
    # Ayer la cuenta valía más: hoy pierde más del 2 % que permite el perfil moderado.
    world.journal.record_equity(SIGNAL_DAY, cash=10_300.0, invested=0.0, benchmark_close=100.0)
    world.trade(OPENING, 100.0)
    assert "pérdida diaria" in world.statuses()[0][1]
    assert "sin compras" in world.agent.status(OPENING)


def test_runner_schedules_each_cycle(world: World) -> None:
    runner = Runner(world.agent, world.journal, world.notifier)
    before_open = session_open(BUY_DAY) - timedelta(hours=2)
    runner.tick(before_open)  # recupera el cierre del día anterior
    assert world.journal.get_state("last_closing") == SIGNAL_DAY.isoformat()
    world.market.quotes["AAA"] = 100.0
    runner.tick(before_open + timedelta(minutes=5))
    assert world.journal.open_positions() == []  # todavía no ha abierto

    world.notifier.commands = ["parar", "estado", "loquesea"]
    runner.tick(before_open + timedelta(minutes=6))
    assert world.journal.stopped
    assert "Comandos" in world.notifier.sent[-1]
    world.notifier.commands = ["reanudar"]
    runner.tick(OPENING)
    assert len(world.journal.open_positions()) == 1


def test_runner_survives_errors_without_spamming(world: World) -> None:
    runner = Runner(world.agent, world.journal, world.notifier)

    def broken(ticker: str, start: date, end: date) -> pd.DataFrame:
        raise RuntimeError("fallo inesperado")

    world.market.get_daily_prices = broken  # type: ignore[method-assign]
    start = session_open(BUY_DAY) - timedelta(hours=2)
    for minutes in (0, 20, 40):
        runner.tick(start + timedelta(minutes=minutes))
    assert sum("Error" in text for text in world.notifier.sent) == 1
    assert world.journal.get_state("last_closing") is None  # se volverá a intentar


def test_last_closed_session() -> None:
    close = session_close(BUY_DAY)
    assert last_closed_session(close + timedelta(minutes=10)) == SIGNAL_DAY
    assert last_closed_session(close + timedelta(minutes=30)) == BUY_DAY
    assert last_closed_session(datetime(2026, 12, 27, tzinfo=UTC)) == date(2026, 12, 24)


def test_runner_stops_when_asked(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Al pedir la parada se termina el ciclo en curso y no empieza otro."""
    runner = Runner(world.agent, world.journal, world.notifier)
    stop_event = threading.Event()
    ticks: list[datetime] = []

    def tick(now: datetime) -> None:
        ticks.append(now)
        stop_event.set()

    monkeypatch.setattr(runner, "tick", tick)
    runner.run_forever(stop_event)
    assert len(ticks) == 1


def test_agent_sells_at_levels_set_by_hand(world: World) -> None:
    world.close_day()
    world.trade(OPENING, 100.0)
    position = world.journal.open_positions()[0]
    assert world.journal.set_levels(position, stop=99.0, target=position.target, at=OPENING)
    world.trade(OPENING + timedelta(minutes=5), 98.9)  # por encima del stop original
    assert list(world.journal.table("trades")["reason"]) == ["stop"]


def test_settings_change_while_running(world: World) -> None:
    """Al desactivar la operativa se cancela lo pendiente, pero se siguen vigilando las ventas."""

    def configure(trading: bool, paused: list[str]) -> None:
        world.agent.configure(
            risk=RiskManager(PROFILES["moderate"], 0.001),
            strategies=[OneDayStrategy()],
            paused=paused,
            trading_enabled=trading,
        )

    configure(True, ["fake"])
    world.close_day()
    assert world.journal.decisions() == []  # en pausa no busca señales

    configure(True, [])
    world.close_day()
    world.trade(OPENING, 100.0)
    configure(False, ["fake"])
    world.trade(OPENING + timedelta(minutes=5), 94.0)
    assert list(world.journal.table("trades")["reason"]) == ["stop"]

    other = World()
    other.close_day()
    other.agent.configure(
        risk=RiskManager(PROFILES["moderate"], 0.001),
        strategies=[OneDayStrategy()],
        paused=[],
        trading_enabled=False,
    )
    other.trade(OPENING, 100.0)
    assert other.statuses()[0][0] == "cancelled"


def add_order(world: World, quantity: int = 5) -> None:
    assert world.journal.add_order(
        at=OPENING,
        ticker="AAA",
        quantity=quantity,
        limit_price=95.0,
        stop=90.0,
        target=110.0,
        reference_date=SIGNAL_DAY,
        reference_close=100.0,
    )


def order_status(world: World) -> str:
    return str(world.journal.rows("orders")[0]["status"])


def test_manual_order_waits_for_its_price(world: World) -> None:
    add_order(world)
    world.trade(OPENING, 95.1)
    assert world.journal.open_positions() == []
    later = OPENING + timedelta(hours=3)  # no tiene ventana de compra
    world.trade(later, 94.9)
    (position,) = world.journal.open_positions()
    assert (position.strategy, position.quantity, position.stop) == ("manual", 5, 90.0)
    assert world.journal.cash == pytest.approx(
        10_000 - 5 * position.entry_price - position.entry_commission
    )
    assert order_status(world) == "executed"
    world.trade(later + timedelta(minutes=5), 94.0)
    assert len(world.journal.open_positions()) == 1  # no se compra dos veces

    # No tiene plazo máximo: semanas después sigue abierta hasta llegar al objetivo.
    month_later = session_open(date(2026, 12, 30)) + timedelta(minutes=5)
    world.trade(month_later, 100.0)
    assert len(world.journal.open_positions()) == 1
    world.trade(month_later + timedelta(minutes=5), 111.0)
    assert list(world.journal.table("trades")["strategy"]) == ["manual"]


def test_manual_order_respects_the_stop_button_and_the_limits(world: World) -> None:
    add_order(world)
    world.journal.stopped = True
    world.trade(OPENING, 94.0)
    world.trade(OPENING + timedelta(minutes=5), 94.0)
    assert order_status(world) == "active"  # espera, no se pierde
    assert sum("sigue esperando" in text for text in world.notifier.sent) == 1
    world.journal.stopped = False
    world.trade(OPENING + timedelta(minutes=10), 94.0)
    assert order_status(world) == "executed"

    other = World()
    add_order(other, quantity=1000)
    other.trade(OPENING, 94.0)
    assert other.journal.open_positions() == []


def test_manual_order_is_cancelled_when_prices_no_longer_make_sense() -> None:
    crash, split = World(), World()
    for world in (crash, split):
        add_order(world)
    crash.trade(OPENING, 89.0)
    split.market.scale = 0.5
    split.trade(OPENING, 50.0)
    for world in (crash, split):
        assert order_status(world) == "cancelled"
        assert world.journal.open_positions() == []


def test_manual_order_cancelled_while_buying(world: World) -> None:
    add_order(world)
    order = world.journal.active_orders()[0]
    world.journal.close_order(order.id, "cancelled", "cancelada desde el panel", OPENING)
    fill = Fill("buy", "AAA", 5, 95.0, 1.0, OPENING)
    with pytest.raises(RuntimeError, match="ya no está activa"):
        world.journal.fill_order(
            order, fill, strategy="manual", signal_date=SIGNAL_DAY, close=100.0, fx=None
        )
    assert (world.journal.cash, world.journal.decisions()) == (10_000.0, [])


class WideStrategy(OneDayStrategy):
    """La misma señal, pero con el objetivo más lejos: puntúa distinto."""

    name = "wide"

    def signals(self, prices: pd.DataFrame) -> pd.DataFrame:
        result = super().signals(prices)
        result["target"] = result["target"] + 10
        return result


def test_agent_picks_the_best_strategy_and_the_user_can_choose(world: World) -> None:
    world.agent._strategies["wide"] = WideStrategy()
    world.close_day()
    decisions = {item.strategy: item for item in world.journal.decisions()}
    best = max(decisions.values(), key=lambda item: item.score)
    assert best.status == "pending"
    (other,) = (item for item in decisions.values() if item is not best)
    assert other.status == "discarded"
    assert "otra estrategia puntúa mejor" in other.reason

    # El usuario puede cambiar de idea antes de la compra.
    world.journal.set_strategy_choice("AAA", other.strategy, OPENING)
    world.trade(OPENING, 100.0)
    assert world.journal.open_positions() == []

    for choice, expected in ((other.strategy, [other.strategy]), ("none", [])):
        fresh = World()
        fresh.agent._strategies["wide"] = WideStrategy()
        fresh.journal.set_strategy_choice("AAA", choice, OPENING)
        fresh.close_day()
        assert [item.strategy for item in fresh.journal.decisions()] == expected


def test_changing_the_choice_does_not_touch_open_positions(world: World) -> None:
    world.close_day()
    world.trade(OPENING, 100.0)
    world.journal.set_strategy_choice("AAA", "none", OPENING)
    world.trade(OPENING + timedelta(minutes=5), 100.0)
    assert len(world.journal.open_positions()) == 1
    world.trade(OPENING + timedelta(minutes=10), 94.0)
    assert list(world.journal.table("trades")["reason"]) == ["stop"]
