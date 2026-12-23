"""Tests de la API del panel: seguridad, datos y ajustes."""

import shutil
from collections.abc import Iterator
from dataclasses import asdict, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from broker.__main__ import create_test_user, prepare_users
from broker.api.app import COOKIE, PanelOptions, create_app
from broker.api.auth import Auth, TooManyAttemptsError
from broker.api.security import MAX_FAILURES, SESSION_DURATION, matches, protect
from broker.brokers.base import Fill
from broker.config import Config
from broker.data.cache import CachedPriceSource
from broker.journal.store import Journal
from broker.settings import AgentSettings, SettingsError, load_settings, save_settings
from broker.strategies.short_term.breakout import BreakoutParams

PASSWORD = "una-clave-de-prueba"
LOGIN = {"username": "ana", "password": PASSWORD}
USERS = {"ana": protect(PASSWORD)}
HEADERS = {"X-Broker-Panel": "1"}
NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
CONFIG = Config(
    broker_mode="demo",
    log_level="INFO",
    database_url="",
    etoro_api_key="clave-etoro",
    etoro_user_key="",
    telegram_bot_token="token-telegram",
    telegram_chat_id="",
    risk_profile="moderate",
    initial_capital=10_000.0,
    trading_enabled=True,
    panel_password=PASSWORD,
    panel_domain="",
)


@pytest.fixture
def database(tmp_path: Path) -> Path:
    """Diario con una posición abierta (AAA) y una operación cerrada (BBB)."""
    path = tmp_path / "broker.db"
    journal = Journal(path)
    journal.start_account(10_000.0)
    for ticker in ("AAA", "BBB"):
        journal.add_decision(
            at=NOW,
            signal_date=date(2026, 11, 30),
            ticker=ticker,
            strategy="breakout",
            status="pending",
            reason="supera el análisis",
            score=7.0,
            reasoning={"components": {"news": 5.0}, "details": ["texto"]},
            price=100.0,
            stop=95.0,
            target=110.0,
        )
        decision = journal.decisions("pending")[0]
        journal.open_position(decision, Fill("buy", ticker, 10, 100.0, 1.0, NOW), fx=1.0)
    sold = journal.open_positions()[1]
    fill = Fill("sell", "BBB", 10, 110.0, 1.0, NOW + timedelta(days=3))
    journal.close_position(sold, fill, reason="target", fx=1.0, kind="simulated")
    journal.set_last_price(journal.open_positions()[0].id, 105.0, NOW)
    journal.set_state("eurusd", "1.0")
    journal.record_equity(date(2026, 12, 1), cash=9_000, invested=1_000, benchmark_close=500)
    journal.record_equity(date(2026, 12, 2), cash=9_000, invested=1_100, benchmark_close=550)
    journal.close()
    return path


class OfflineSource:
    """Fuente que falla si alguien intenta descargar: el panel no debe hacerlo nunca."""

    name = "offline"

    def get_daily_prices(self, ticker: str, start: date, end: date) -> pd.DataFrame:
        raise AssertionError("El panel no puede descargar precios.")


@pytest.fixture
def client(database: Path, tmp_path: Path) -> Iterator[TestClient]:
    folder = tmp_path / "prices"
    (folder / "offline").mkdir(parents=True)
    # La última fila está a medias, como si el agente estuviera escribiendo el archivo.
    (folder / "offline" / "AAA.csv").write_text(
        "date,open,high,low,close,volume\n"
        "2026-11-27,98,101,97,99,1000\n2026-11-30,99,102,98,100,1000\n2026-12-01,99",
        encoding="utf-8",
    )
    shutil.copy(folder / "offline" / "AAA.csv", folder / "offline" / "CCC.csv")
    prices = CachedPriceSource(OfflineSource(), folder)
    app = create_app(
        PanelOptions(CONFIG, database, Auth(USERS.get), tmp_path / "web", prices, ["AAA", "CCC"])
    )
    with TestClient(app, base_url="http://localhost", headers=HEADERS) as client:
        yield client


@pytest.fixture
def logged(client: TestClient) -> TestClient:
    assert client.post("/api/login", json=LOGIN).status_code == 200
    return client


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "overview"),
        ("GET", "positions"),
        ("GET", "equity"),
        ("GET", "trades"),
        ("GET", "decisions"),
        ("GET", "stocks/AAA"),
        ("GET", "settings"),
        ("GET", "strategies"),
        ("PUT", "stocks/AAA/strategy"),
        ("GET", "allocation"),
        ("GET", "allocation/preview?long_share_pct=50"),
        ("PUT", "settings"),
        ("PUT", "positions/1/levels"),
        ("GET", "orders"),
        ("POST", "orders"),
        ("POST", "orders/1/cancel"),
        ("POST", "stop"),
        ("POST", "resume"),
        ("GET", "ruta-que-no-existe"),
    ],
)
def test_everything_needs_login(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, f"/api/{path}").status_code == 401


def test_login_and_logout(client: TestClient) -> None:
    wrong = [
        client.post("/api/login", json=LOGIN | change)
        for change in ({"password": "otra"}, {"username": "nadie"})
    ]
    # La misma respuesta en los dos casos: no se dice si el usuario existe.
    assert [item.status_code for item in wrong] == [401, 401]
    assert wrong[0].json() == wrong[1].json()
    response = client.post("/api/login", json=LOGIN)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert client.get("/api/overview").status_code == 200
    token = client.cookies[COOKIE]
    client.post("/api/logout")
    # La sesión muere en el servidor: tampoco vale una cookie copiada.
    client.cookies.set(COOKIE, token)
    assert client.get("/api/overview").status_code == 401


def test_too_many_attempts_and_expiry() -> None:
    auth = Auth(USERS.get)
    token = auth.login("ana", PASSWORD, NOW)
    assert auth.is_valid(token, NOW + SESSION_DURATION - timedelta(seconds=1))
    assert not auth.is_valid(token, NOW + SESSION_DURATION)
    for _ in range(MAX_FAILURES):
        assert auth.login("ana", "mal", NOW) is None
    with pytest.raises(TooManyAttemptsError):
        auth.login("ana", PASSWORD, NOW)
    assert auth.login("ana", PASSWORD, NOW + timedelta(minutes=5))


def test_passwords_are_protected() -> None:
    first, second = protect(PASSWORD), protect(PASSWORD)
    assert PASSWORD not in first
    assert first != second  # cada una con su sal
    assert matches(PASSWORD, first) and matches(PASSWORD, second)
    assert not matches(PASSWORD + "x", first)
    for password in ("", "corta"):
        with pytest.raises(ValueError, match="12 caracteres"):
            protect(password)


def test_users_are_stored_in_the_journal(tmp_path: Path) -> None:
    journal = Journal(tmp_path / "users.db")
    with pytest.raises(SystemExit, match="broker user"):
        prepare_users(replace(CONFIG, panel_password=""), journal)
    prepare_users(CONFIG, journal)  # PANEL_PASSWORD pasa a ser la de «admin»
    saved = journal.user_password("Admin") or ""
    assert matches(PASSWORD, saved)
    prepare_users(replace(CONFIG, panel_password="otra-clave-distinta"), journal)
    assert journal.user_password("admin") == saved  # ya no la sustituye
    assert journal.user_password("nadie") is None
    with pytest.raises(ValueError, match="desconocida"):
        journal.rows("users")
    journal.close()


def test_demo_user_is_new_every_time(tmp_path: Path) -> None:
    path = tmp_path / "demo.db"
    first, _ = create_test_user(path)
    username, password = create_test_user(path)
    journal = Journal(path)
    assert journal.user_password(first) is None or first == username
    assert matches(password, journal.user_password(username) or "")
    journal.close()


def test_other_websites_cannot_act_for_me(logged: TestClient) -> None:
    del logged.headers["X-Broker-Panel"]
    assert logged.post("/api/stop").status_code == 403
    response = logged.get("/api/overview", headers={"host": "malo.example"})
    assert response.status_code == 400


def test_secrets_are_never_sent(logged: TestClient) -> None:
    for path in ("overview", "settings"):
        text = logged.get(f"/api/{path}").text
        for secret in (PASSWORD, "clave-etoro", "token-telegram"):
            assert secret not in text


def test_positions_and_overview(logged: TestClient) -> None:
    (row,) = logged.get("/api/positions").json()
    assert (row["ticker"], row["quantity"], row["entry_price"]) == ("AAA", 10, 100.0)
    assert row["price"] == 105.0
    assert row["pnl"] == pytest.approx(49.0)  # 50 $ menos la comisión de compra
    overview = logged.get("/api/overview").json()
    assert overview["realized"] == pytest.approx(98.0)
    assert overview["unrealized"] == pytest.approx(49.0)
    # Todo cuadra: capital inicial más ganancias realizadas y sin realizar.
    assert overview["equity"] == pytest.approx(10_147.0)
    assert overview["benchmark_return_pct"] == pytest.approx(10.0)
    assert not overview["agent"]["alive"]


def test_trades_equity_and_decisions(logged: TestClient) -> None:
    trades = logged.get("/api/trades").json()
    (trade,) = trades["trades"]
    assert (trade["entry_price"], trade["exit_price"], trade["days"]) == (100.0, 110.0, 3)
    assert trades["by_month"][0]["key"] == "2026-12"
    assert trades["by_month"][0]["wins"] == 1
    curve = logged.get("/api/equity").json()
    assert curve[-1] == {"day": "2026-12-02", "account": 10_100.0, "benchmark": 11_000.0}
    decision = logged.get("/api/decisions").json()[0]
    assert decision["details"] == ["texto"]


def test_stock_page(logged: TestClient) -> None:
    stock = logged.get("/api/stocks/AAA").json()
    assert stock["tickers"] == ["AAA", "BBB", "CCC"]
    assert [bar["day"] for bar in stock["prices"]] == ["2026-11-27", "2026-11-30", "2026-12-01"]
    # El último punto es el precio que ha visto el agente durante la sesión.
    assert stock["prices"][-1]["close"] == 105.0
    assert stock["position"]["quantity"] == 10
    assert (len(stock["trades"]), len(stock["decisions"])) == (0, 1)

    sold = logged.get("/api/stocks/BBB").json()
    assert (sold["prices"], sold["position"], len(sold["trades"])) == ([], None, 1)
    assert logged.get("/api/stocks/CCC").status_code == 200


@pytest.mark.parametrize("ticker", ["ZZZ", "aaa", "..%5Coffline%5CAAA", "%2E%2E%2Fbroker"])
def test_unknown_stocks_are_rejected(logged: TestClient, ticker: str) -> None:
    assert logged.get(f"/api/stocks/{ticker}").status_code == 404


def test_change_levels(logged: TestClient, database: Path) -> None:
    # Cuenta de 10.147 $ con perfil moderado: 1 % de riesgo entre 10 acciones, unos 10 $ cada una.
    assert logged.get("/api/stocks/AAA").json()["lowest_stop"] == pytest.approx(89.853)
    # Bajarlo dentro del límite, y después subirlo por encima de la entrada.
    for stop, target in ((90.0, 120.0), (102.0, 108.0)):
        body = {"stop": stop, "target": target}
        assert logged.put("/api/positions/1/levels", json=body).status_code == 200
        row = logged.get("/api/positions").json()[0]
        assert (row["stop"], row["target"], row["entry_price"]) == (stop, target, 100.0)
    changes = logged.get("/api/settings").json()["changes"]
    assert [(c["name"], c["old_value"], c["new_value"]) for c in changes][-2:] == [
        ("target:AAA:1", "110.00", "120.00"),
        ("stop:AAA:1", "95.00", "90.00"),
    ]
    # Si el agente cambia la posición mientras tanto, no se pisa su cambio.
    journal = Journal(database)
    old = journal.open_positions()[0]
    journal.apply_split(old, 0.5)
    assert not journal.set_levels(old, stop=101.0, target=130.0, at=NOW)
    assert journal.open_positions()[0].stop == 51.0
    journal.close()


@pytest.mark.parametrize(
    ("stop", "target"),
    [
        (105.0, 120.0),  # vendería al momento
        (95.0, 104.0),  # vendería al momento
        (89.0, 120.0),  # más riesgo del que permite el perfil
        (-5.0, 120.0),
        (95.0, None),
        ("NaN", 120.0),
    ],
)
def test_bad_levels_are_rejected(logged: TestClient, stop: object, target: object) -> None:
    body = {"stop": stop, "target": target}
    assert logged.put("/api/positions/1/levels", json=body).status_code == 422
    row = logged.get("/api/positions").json()[0]
    assert (row["stop"], row["target"]) == (95.0, 110.0)


def test_closed_positions_have_no_levels(logged: TestClient) -> None:
    body = {"stop": 95.0, "target": 120.0}
    assert logged.put("/api/positions/2/levels", json=body).status_code == 404


ORDER = {"ticker": "CCC", "quantity": 5, "limit_price": 95.0, "stop": 90.0, "target": 110.0}


def test_create_and_cancel_order(logged: TestClient) -> None:
    stock = logged.get("/api/stocks/CCC").json()
    assert stock["order"] is None
    # Lo que se propone en el formulario siempre se puede aceptar.
    suggested = {"ticker": "CCC"} | stock["suggested_order"]
    assert logged.post("/api/orders", json=suggested).status_code == 200
    assert logged.post("/api/orders", json=ORDER).status_code == 409  # una por acción
    order = logged.get("/api/stocks/CCC").json()["order"]
    assert (order["status"], order["reference_date"]) == ("active", "2026-11-30")
    assert logged.post(f"/api/orders/{order['id']}/cancel").status_code == 200
    assert logged.post(f"/api/orders/{order['id']}/cancel").status_code == 409
    assert logged.post("/api/orders", json=ORDER).status_code == 200
    assert [row["status"] for row in logged.get("/api/orders").json()] == ["active", "cancelled"]


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"ticker": "ZZZ"}, 404),
        ({"ticker": "BBB"}, 422),  # sin precios guardados
        ({"ticker": "AAA"}, 422),  # ya está en cartera
        ({"quantity": 0}, 422),
        ({"quantity": 1.5}, 422),
        ({"quantity": 1000}, 422),  # supera los límites del perfil
        ({"stop": 95.0}, 422),
        ({"stop": 10.0}, 422),  # demasiado lejos
        ({"target": 95.0}, 422),
        ({"limit_price": "NaN"}, 422),
    ],
)
def test_bad_orders_are_rejected(
    logged: TestClient, change: dict[str, object], status: int
) -> None:
    assert logged.post("/api/orders", json=ORDER | change).status_code == status
    assert logged.get("/api/orders").json() == []


def test_stop_button(logged: TestClient, database: Path) -> None:
    logged.post("/api/stop")
    assert logged.get("/api/overview").json()["agent"]["stopped"]
    journal = Journal(database)
    assert journal.stopped
    journal.close()
    logged.post("/api/resume")
    changes = logged.get("/api/settings").json()["changes"]
    assert [change["new_value"] for change in changes] == ["False", "True"]


def test_change_settings(logged: TestClient, database: Path) -> None:
    settings = logged.get("/api/settings").json()["settings"]
    settings["risk_profile"] = "conservative"
    settings["breakout"]["stop_atr"] = 3.0
    response = logged.put("/api/settings", json=settings)
    assert sorted(response.json()["changed"]) == ["breakout.stop_atr", "risk_profile"]
    journal = Journal(database)
    loaded = load_settings(journal, CONFIG)
    journal.close()
    assert (loaded.risk_profile, loaded.breakout.stop_atr) == ("conservative", 3.0)


@pytest.mark.parametrize(
    "change",
    [
        {"risk_profile": "sin-limites"},
        {"max_exposure_pct": 5},
        {"breakout": asdict(BreakoutParams()) | {"stop_atr": 500}},
        {"breakout": asdict(BreakoutParams()) | {"max_holding_days": None}},
    ],
)
def test_bad_settings_are_rejected(logged: TestClient, change: dict[str, object]) -> None:
    settings = logged.get("/api/settings").json()["settings"]
    assert logged.put("/api/settings", json=settings | change).status_code == 422
    assert logged.get("/api/settings").json()["settings"] == settings


def test_settings_default_to_env_and_reject_nan(tmp_path: Path) -> None:
    journal = Journal(tmp_path / "x.db")
    assert load_settings(journal, CONFIG) == AgentSettings()
    save_settings(journal, AgentSettings(trading_enabled=False), NOW)
    assert not load_settings(journal, CONFIG).trading_enabled
    journal.close()
    with pytest.raises(SettingsError):
        AgentSettings(breakout=BreakoutParams(stop_atr=float("nan")))


def test_allocation_and_preview(logged: TestClient, database: Path) -> None:
    before = logged.get("/api/allocation").json()
    short, long = before["sleeves"]
    assert (short["share_pct"], long["total"], before["transition"]) == (100, 0, None)
    preview = logged.get("/api/allocation/preview?long_share_pct=95").json()
    assert preview["source"] == "short"
    assert preview["amount"] == pytest.approx(short["total"] * 0.95)
    assert preview["free_now"] == pytest.approx(short["cash"])
    assert preview["to_release"] == pytest.approx(preview["amount"] - short["cash"])
    assert logged.get("/api/allocation/preview?long_share_pct=0").json()["amount"] == 0
    assert logged.get("/api/allocation/preview?long_share_pct=101").status_code == 422
    # Consultar no cambia nada.
    assert logged.get("/api/allocation").json() == before


@pytest.mark.parametrize("change", [{"long_share_pct": 101}, {"transition_days": 0}])
def test_impossible_allocation(logged: TestClient, change: dict[str, int]) -> None:
    settings = logged.get("/api/settings").json()["settings"]
    assert logged.put("/api/settings", json=settings | change).status_code == 422


def test_choose_the_strategy_of_a_stock(logged: TestClient) -> None:
    assert logged.get("/api/stocks/AAA").json()["strategy_choice"] == "auto"
    url = "/api/stocks/AAA/strategy"
    assert logged.put(url, json={"strategy": "momentum"}).status_code == 200
    assert logged.get("/api/stocks/AAA").json()["strategy_choice"] == "momentum"
    change = logged.get("/api/settings").json()["changes"][0]
    assert (change["name"], change["old_value"], change["new_value"]) == (
        *("strategy:AAA", "auto", "momentum"),
    )
    assert logged.put(url, json={"strategy": "inventada"}).status_code == 422
    unknown = logged.put("/api/stocks/ZZZ/strategy", json={"strategy": "auto"})
    assert unknown.status_code == 404


def test_strategies_page_uses_the_real_parameters(logged: TestClient) -> None:
    settings = logged.get("/api/settings").json()["settings"]
    settings["breakout"]["breakout_window"] = 33
    settings["momentum_enabled"] = False
    assert logged.put("/api/settings", json=settings).status_code == 200
    data = logged.get("/api/strategies").json()
    breakout, momentum, long_term = data["strategies"]
    assert "33 días" in breakout["buys"][0]
    assert (momentum["enabled"], long_term["sleeve"]) == (False, "long")
    assert data["stocks"][0] == {"id": "AAA", "choice": "auto", "position": "breakout"}


def test_fund_counts_in_the_account_and_in_the_money_to_move(
    logged: TestClient, database: Path
) -> None:
    before = logged.get("/api/overview").json()
    journal = Journal(database)
    journal.add_fund_order(Fill("buy", "SPY", 2, 100.0, 1.0, NOW), fx=1.1)
    journal.set_fund_price("2026-12-22", 110.0)
    journal.close()
    after = logged.get("/api/overview").json()
    assert after["fund"]["value"] == pytest.approx(220)
    assert after["fund"]["unrealized"] == pytest.approx(19)
    assert after["equity"] == pytest.approx(before["equity"] + 19)
    assert sum(part["total"] for part in logged.get("/api/allocation").json()["sleeves"]) == (
        pytest.approx(after["equity"])
    )
    preview = logged.get("/api/allocation/preview?long_share_pct=95").json()
    assert preview["free_now"] == pytest.approx(after["cash"] + 220)


@pytest.mark.parametrize("change", [{"strategy_share_pct": 0}, {"min_cash_pct": 101}])
def test_impossible_fund_settings(logged: TestClient, change: dict[str, int]) -> None:
    settings = logged.get("/api/settings").json()["settings"]
    assert (settings["strategy_share_pct"], settings["min_cash_pct"]) == (30, 10)
    assert logged.put("/api/settings", json=settings | change).status_code == 422
