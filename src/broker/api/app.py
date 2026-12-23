"""Rutas de la API del panel y sus medidas de seguridad."""

from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict
from starlette.middleware.trustedhost import TrustedHostMiddleware

from broker.api import queries
from broker.api.auth import SESSION_DURATION, Auth, TooManyAttemptsError
from broker.config import Config
from broker.data.cache import CachedPriceSource
from broker.journal.store import Journal
from broker.portfolio.exits import levels_error
from broker.risk.profiles import PROFILES
from broker.settings import (
    BREAKOUT_LIMITS,
    AgentSettings,
    SettingsError,
    load_settings,
    save_settings,
)
from broker.strategies.short_term.breakout import BreakoutParams

COOKIE = "broker_session"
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
    auth: Auth | None  # None solo en la demostración, que no tiene datos reales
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


class LevelsBody(BaseModel):
    """Stop y objetivo puestos a mano para una posición."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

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
        return options.auth is None or options.auth.is_valid(
            request.cookies.get(COOKIE), datetime.now(UTC)
        )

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
        return {
            "logged_in": logged_in(request),
            "needs_login": options.auth is not None,
            "demo": options.demo,
        }

    @app.post("/api/login")
    def login(
        password: Annotated[str, Body(embed=True, max_length=200)],
        request: Request,
        response: Response,
    ) -> dict[str, bool]:
        if options.auth is None:
            return {"ok": True}
        try:
            token = options.auth.login(password, datetime.now(UTC))
        except TooManyAttemptsError:
            raise HTTPException(429, "Demasiados intentos. Espera 5 minutos.") from None
        if token is None:
            raise HTTPException(401, "Contraseña incorrecta.")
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
        if options.auth is not None:
            options.auth.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/overview")
    def overview() -> dict[str, Any]:
        with open_journal() as journal:
            return queries.overview(journal, datetime.now(UTC))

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
            return {"tickers": tickers} | queries.stock(
                journal, ticker, saved, profile, datetime.now(UTC)
            )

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
