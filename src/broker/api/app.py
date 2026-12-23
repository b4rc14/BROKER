"""Rutas de la API del panel y sus medidas de seguridad."""

from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import pandas as pd
from fastapi import Body, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict
from starlette.middleware.trustedhost import TrustedHostMiddleware

from broker.api import queries
from broker.api.auth import Auth, TooManyAttemptsError
from broker.api.security import SESSION_DURATION
from broker.brokers.simulated import SimulatedBroker
from broker.config import Config
from broker.data.cache import CachedPriceSource
from broker.journal.store import Journal
from broker.portfolio.exits import levels_error
from broker.portfolio.orders import MAX_ACTIVE_ORDERS, order_rejection
from broker.risk.manager import Order, RiskManager
from broker.risk.profiles import PROFILES
from broker.settings import (
    BREAKOUT_LIMITS,
    AgentSettings,
    SettingsError,
    load_settings,
    save_settings,
)
from broker.strategies.catalog import INDEX, catalog
from broker.strategies.choice import AUTO, CHOICES
from broker.strategies.short_term.breakout import BreakoutParams

COOKIE = "broker_session"
COMMISSION_RATE = SimulatedBroker().commission_rate
# Cabecera que envía el panel. Otra web no puede añadirla a una petición sin permiso, así que
# no puede pulsar el botón de parada ni cambiar ajustes en mi nombre (ataque CSRF).
CSRF_HEADER = "x-broker-panel"

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


@dataclass(frozen=True)
class PanelOptions:
    """Lo que necesita la API para funcionar."""

    config: Config
    database: Path
    auth: Auth
    web_folder: Path
    prices: CachedPriceSource  # el panel solo lee lo guardado: nunca descarga
    watchlist: list[str]
    demo: bool = False


class SettingsBody(BaseModel):
    """Ajustes que envía el panel. Un campo desconocido es un error, no se ignora."""

    model_config = ConfigDict(extra="forbid")

    risk_profile: str
    trading_enabled: bool
    breakout_enabled: bool
    breakout: BreakoutParams
    momentum_enabled: bool
    long_term_enabled: bool
    long_share_pct: int
    transition_days: int
    fund_enabled: bool
    strategy_share_pct: int
    min_cash_pct: int


class LevelsBody(BaseModel):
    """Stop y objetivo puestos a mano para una posición."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    stop: float
    target: float


class OrderBody(BaseModel):
    """Orden de compra: cuántas acciones, a qué precio como máximo y cuándo vender después."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    ticker: str
    quantity: int
    limit_price: float
    stop: float
    target: float


def create_app(options: PanelOptions) -> FastAPI:
    """Crea la aplicación web con la API y los archivos del panel."""
    # Sin documentación automática: daría la lista de rutas a cualquiera.
    app = FastAPI(title="Broker", openapi_url=None)
    hosts = ["localhost", "127.0.0.1"]
    if options.config.panel_domain:
        hosts.append(options.config.panel_domain)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    @app.middleware("http")
    async def protect(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Exige sesión en toda la API: una ruta nueva queda protegida sin acordarse de ello."""
        path = request.url.path
        if path.startswith("/api/"):
            if request.method != "GET" and CSRF_HEADER not in request.headers:
                return JSONResponse({"detail": "Petición no permitida."}, 403)
            public = path in ("/api/login", "/api/session")
            if not public and not logged_in(request):
                return JSONResponse({"detail": "Hay que iniciar sesión."}, 401)
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def logged_in(request: Request) -> bool:
        return options.auth.is_valid(request.cookies.get(COOKIE), datetime.now(UTC))

    @contextmanager
    def open_journal() -> Iterator[Journal]:
        """Una conexión por petición: SQLite no permite compartirla entre hilos."""
        journal = Journal(options.database)
        try:
            yield journal
        finally:
            journal.close()

    @app.get("/api/session")
    def session(request: Request) -> dict[str, bool]:
        return {"logged_in": logged_in(request), "demo": options.demo}

    @app.post("/api/login")
    def login(
        username: Annotated[str, Body(max_length=50)],
        password: Annotated[str, Body(max_length=200)],
        request: Request,
        response: Response,
    ) -> dict[str, bool]:
        try:
            token = options.auth.login(username.strip(), password, datetime.now(UTC))
        except TooManyAttemptsError:
            raise HTTPException(429, "Demasiados intentos. Espera 5 minutos.") from None
        if token is None:
            raise HTTPException(401, "Usuario o contraseña incorrectos.")
        response.set_cookie(
            COOKIE,
            token,
            max_age=int(SESSION_DURATION.total_seconds()),
            httponly=True,  # el JavaScript de la página no puede leerla
            samesite="strict",  # el navegador no la envía desde otras webs
            secure=request.url.scheme == "https",
        )
        return {"ok": True}

    @app.post("/api/logout")
    def logout(request: Request, response: Response) -> dict[str, bool]:
        options.auth.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/overview")
    def overview() -> dict[str, Any]:
        with open_journal() as journal:
            return queries.overview(journal, datetime.now(UTC))

    @app.get("/api/allocation")
    def allocation() -> dict[str, Any]:
        with open_journal() as journal:
            return queries.allocation(journal, datetime.now(UTC))

    @app.get("/api/allocation/preview")
    def allocation_preview(
        long_share_pct: Annotated[int, Query(ge=0, le=100)],
    ) -> dict[str, Any]:
        with open_journal() as journal:
            return queries.allocation_preview(journal, datetime.now(UTC), long_share_pct)

    @app.get("/api/positions")
    def positions() -> list[dict[str, Any]]:
        with open_journal() as journal:
            return queries.positions(journal, datetime.now(UTC))

    @app.get("/api/equity")
    def equity() -> list[dict[str, Any]]:
        with open_journal() as journal:
            return queries.equity_curve(journal)

    @app.get("/api/trades")
    def trades() -> dict[str, Any]:
        with open_journal() as journal:
            return queries.trades(journal)

    @app.get("/api/decisions")
    def decisions() -> list[dict[str, Any]]:
        with open_journal() as journal:
            return queries.decisions(journal)

    @app.get("/api/stocks/{ticker}")
    def stock(ticker: str) -> dict[str, Any]:
        with open_journal() as journal:
            tickers = queries.known_tickers(journal, options.watchlist)
            # Se compara con la lista antes de abrir el archivo: el nombre viene de fuera.
            if ticker not in tickers:
                raise HTTPException(404, "El agente no sigue esta acción.")
            saved = options.prices.saved_prices(ticker)
            profile = PROFILES[load_settings(journal, options.config).risk_profile]
            now = datetime.now(UTC)
            result = queries.stock(journal, ticker, saved, profile, now)
            active = [row for row in queries.orders(journal) if row["status"] == "active"]
            order = next((row for row in active if row["ticker"] == ticker), None)
            suggested = None
            # Solo se puede pedir una compra de algo que no se tiene y cuyo precio se conoce.
            if order is None and result["position"] is None and result["prices"]:
                suggested = queries.suggested_order(
                    result["prices"][-1]["close"],
                    queries.account_snapshot(journal, now, COMMISSION_RATE),
                    profile,
                    COMMISSION_RATE,
                )
            return {
                "tickers": tickers,
                "order": order,
                "suggested_order": suggested,
                "strategy_choice": journal.strategy_choices().get(ticker, AUTO),
            } | result

    @app.put("/api/stocks/{ticker}/strategy")
    def put_strategy(
        ticker: str, strategy: Annotated[str, Body(embed=True, max_length=30)]
    ) -> dict[str, bool]:
        """Elige qué estrategia puede comprar una acción. Lo que ya está en cartera no cambia."""
        with open_journal() as journal:
            if ticker not in queries.known_tickers(journal, options.watchlist):
                raise HTTPException(404, "El agente no sigue esta acción.")
            if strategy not in CHOICES:
                raise HTTPException(422, "Esa estrategia no existe.")
            journal.set_strategy_choice(ticker, strategy, datetime.now(UTC))
        return {"ok": True}

    @app.get("/api/strategies")
    def strategies() -> dict[str, Any]:
        with open_journal() as journal:
            chosen = journal.strategy_choices()
            open_positions = {item.ticker: item.strategy for item in journal.open_positions()}
            return {
                "strategies": [
                    asdict(info) for info in catalog(load_settings(journal, options.config))
                ],
                "index": asdict(INDEX),
                "long_capital": journal.long_share_pct > 0,
                "stocks": [
                    {
                        "id": ticker,
                        "choice": chosen.get(ticker, AUTO),
                        "position": open_positions.get(ticker),
                    }
                    for ticker in queries.known_tickers(journal, options.watchlist)
                ],
            }

    @app.get("/api/orders")
    def orders() -> list[dict[str, Any]]:
        with open_journal() as journal:
            return queries.orders(journal)

    @app.post("/api/orders")
    def create_order(body: OrderBody) -> dict[str, bool]:
        """Guarda una orden de compra. La ejecuta el agente cuando el precio baje hasta ella."""
        now = datetime.now(UTC)
        with open_journal() as journal:
            if body.ticker not in queries.known_tickers(journal, options.watchlist):
                raise HTTPException(404, "El agente no sigue esta acción.")
            saved = options.prices.saved_prices(body.ticker)
            closes = None if saved is None else saved["close"].dropna()
            if closes is None or closes.empty:
                raise HTTPException(422, "Todavía no hay precios guardados de esta acción.")
            if len(journal.active_orders()) >= MAX_ACTIVE_ORDERS:
                raise HTTPException(422, f"Hay un máximo de {MAX_ACTIVE_ORDERS} órdenes activas.")
            if any(item.ticker == body.ticker for item in journal.open_positions()):
                raise HTTPException(422, "No se puede: ya hay una posición abierta de esta acción.")
            profile = PROFILES[load_settings(journal, options.config).risk_profile]
            reason = order_rejection(
                Order("buy", body.ticker, body.quantity, body.limit_price, body.stop, body.target),
                queries.account_snapshot(journal, now, COMMISSION_RATE),
                RiskManager(profile, COMMISSION_RATE),
                COMMISSION_RATE,
            )
            if reason:
                raise HTTPException(422, f"No se puede: {reason}.")
            added = journal.add_order(
                at=now,
                **body.model_dump(),
                reference_date=pd.Timestamp(str(closes.index[-1])).date(),
                reference_close=float(closes.iloc[-1]),
            )
            if not added:
                raise HTTPException(409, "Ya hay una orden activa de esta acción.")
        return {"ok": True}

    @app.post("/api/orders/{order_id}/cancel")
    def cancel_order(order_id: int) -> dict[str, bool]:
        with open_journal() as journal:
            now = datetime.now(UTC)
            if not journal.close_order(order_id, "cancelled", "cancelada desde el panel", now):
                raise HTTPException(409, "Esta orden ya no está activa.")
        return {"ok": True}

    @app.put("/api/positions/{position_id}/levels")
    def put_levels(position_id: int, body: LevelsBody) -> dict[str, bool]:
        """Cambia el stop y el objetivo de una posición. El agente los usa en su próximo ciclo."""
        now = datetime.now(UTC)
        with open_journal() as journal:
            position = next((p for p in journal.open_positions() if p.id == position_id), None)
            row = next((r for r in queries.positions(journal, now) if r["id"] == position_id), None)
            if position is None or row is None:
                raise HTTPException(404, "Esta posición ya está cerrada.")
            profile = PROFILES[load_settings(journal, options.config).risk_profile]
            error = levels_error(
                stop=body.stop,
                target=body.target,
                price=row["price"],
                lowest=queries.lowest_stop_for(row, profile),
            )
            if error:
                raise HTTPException(422, error)
            if not journal.set_levels(position, stop=body.stop, target=body.target, at=now):
                raise HTTPException(409, "La posición acaba de cambiar. Revisa los datos.")
        return {"ok": True}

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        with open_journal() as journal:
            return {
                "settings": asdict(load_settings(journal, options.config)),
                "defaults": asdict(BreakoutParams()),
                "limits": BREAKOUT_LIMITS,
                "profiles": [asdict(profile) for profile in PROFILES.values()],
                "changes": queries.config_changes(journal),
            }

    @app.put("/api/settings")
    def put_settings(body: SettingsBody) -> dict[str, list[str]]:
        try:
            settings = AgentSettings(
                risk_profile=body.risk_profile,
                trading_enabled=body.trading_enabled,
                breakout_enabled=body.breakout_enabled,
                breakout=body.breakout,
                momentum_enabled=body.momentum_enabled,
                long_term_enabled=body.long_term_enabled,
                long_share_pct=body.long_share_pct,
                transition_days=body.transition_days,
                fund_enabled=body.fund_enabled,
                strategy_share_pct=body.strategy_share_pct,
                min_cash_pct=body.min_cash_pct,
            )
        except SettingsError as exc:
            raise HTTPException(422, str(exc)) from None
        with open_journal() as journal:
            now = datetime.now(UTC)
            # La primera vez no hay valores anteriores: se apuntan para que conste el cambio.
            journal.record_config(load_settings(journal, options.config).as_config(), now)
            return {"changed": save_settings(journal, settings, now)}

    def set_stopped(stopped: bool) -> dict[str, bool]:
        with open_journal() as journal:
            now = datetime.now(UTC)
            # Se apunta también el valor anterior, que ha podido cambiar desde Telegram.
            journal.record_config({"stopped": journal.stopped}, now)
            journal.stopped = stopped
            journal.record_config({"stopped": stopped}, now)
        return {"stopped": stopped}

    @app.post("/api/stop")
    def stop() -> dict[str, bool]:
        return set_stopped(True)

    @app.post("/api/resume")
    def resume() -> dict[str, bool]:
        return set_stopped(False)

    # Va al final: responde a todo lo que no sea una ruta de la API.
    if options.web_folder.exists():
        app.mount("/", StaticFiles(directory=options.web_folder, html=True))
    return app
