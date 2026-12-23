"""Punto de entrada: `python -m broker <orden>` o el comando `broker <orden>`.

Sin orden, arranca el agente 24/7. Las demás sirven para consultarlo o pararlo desde
la terminal, aunque el agente esté funcionando a la vez en otro proceso.
"""

import argparse
import getpass
import logging
import secrets
import signal
import subprocess
import sys
import threading
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import uvicorn

from broker import __version__
from broker.api.app import PanelOptions, create_app
from broker.api.auth import Auth
from broker.api.security import protect
from broker.brokers.simulated import SimulatedBroker
from broker.capital.allocation import LONG_TERM
from broker.config import Config, load_config
from broker.data.cache import CachedPriceSource
from broker.data.events import YahooEventSource
from broker.data.market_value import MarketCloseSource
from broker.data.quotes import YahooQuoteSource
from broker.data.sectors import load_sectors
from broker.data.sources.sec import SecFactsSource
from broker.data.sources.yahoo import YahooPriceSource
from broker.data.universe import load_index_history
from broker.data.watchlist import load_watchlist
from broker.demo import INITIAL_CAPITAL, build_demo
from broker.journal.report import decisions_report, equity_report, trades_report
from broker.journal.store import Journal, database_path
from broker.logging_setup import setup_logging, use_utf8_output
from broker.notifier.base import LogNotifier, Notifier
from broker.notifier.telegram import TelegramNotifier
from broker.risk.manager import RiskManager
from broker.risk.profiles import PROFILES
from broker.scheduler.agent import Agent
from broker.scheduler.lock import AlreadyRunningError, single_agent
from broker.scheduler.market_calendar import NEW_YORK
from broker.scheduler.runner import Runner
from broker.settings import AgentSettings, load_settings
from broker.strategies.long_term.fundamental import FundamentalParams
from broker.strategies.long_term.review import IndexReviewSource
from broker.strategies.short_term.breakout import BreakoutStrategy
from broker.strategies.short_term.trend_momentum import TrendMomentumStrategy

logger = logging.getLogger(__name__)

PRICES_DIR = Path("data/prices")
DEMO_DATABASE = Path("data/demo.db")
WEB_FOLDER = Path("web/dist")
UNIVERSE_DIR = Path("data/universe")
FACTS_DIR = Path("data/fundamentals")
CLOSES_DIR = Path("data/closes/live")  # aparte de los del backtest, que abarcan más años
BACKUPS_DIR = Path("data/backups")

COMMANDS = {
    "start": "arranca el agente y el panel juntos",
    "run": "arranca solo el agente 24/7 (por defecto)",
    "once": "hace una sola pasada con lo que toque ahora y termina",
    "status": "muestra el estado de la cuenta",
    "report": "muestra resultados de operaciones y decisiones",
    "stop": "botón de parada: no se hacen más compras",
    "resume": "quita la parada",
    "backup": "guarda una copia del diario en data/backups",
    "panel": "abre el panel de control web",
    "user": "crea un usuario del panel o le cambia la contraseña",
    "demo": "abre el panel con datos de demostración (no necesita .env)",
}


def build_notifier(config: Config) -> Notifier:
    """Telegram si está configurado; si no, los avisos solo van al log."""
    if config.telegram_bot_token and config.telegram_chat_id:
        return TelegramNotifier(config.telegram_bot_token, config.telegram_chat_id)
    logger.warning("Telegram no está configurado: los avisos solo se escriben en el log.")
    return LogNotifier()


def build_agent(config: Config, journal: Journal, notifier: Notifier) -> Agent:
    """Crea el agente con sus piezas reales. Es el único sitio donde se eligen."""
    broker = SimulatedBroker()
    # «Hoy» es el día de Nueva York: en el servidor puede ser ya el día siguiente.
    prices = CachedPriceSource(
        YahooPriceSource(), PRICES_DIR, today=lambda: datetime.now(NEW_YORK).date()
    )
    return Agent(
        journal=journal,
        prices=prices,
        quotes=YahooQuoteSource(),
        events=YahooEventSource(),
        broker=broker,
        risk=RiskManager(PROFILES[config.risk_profile], broker.commission_rate),
        notifier=notifier,
        strategies=[BreakoutStrategy(), TrendMomentumStrategy()],
        watchlist=load_watchlist(),
        trading_enabled=config.trading_enabled,
        long_term=IndexReviewSource(
            members=index_members,
            sectors=lambda: load_sectors(UNIVERSE_DIR),
            prices=prices,
            facts=SecFactsSource(FACTS_DIR, max_age=timedelta(days=1)),
            closes=MarketCloseSource(CLOSES_DIR),
            params=FundamentalParams(),
        ),
    )


def index_members(day: date) -> list[str]:
    """Empresas del S&P 500 en una fecha."""
    moment = pd.Timestamp(day)
    return load_index_history(UNIVERSE_DIR).between(moment, moment)


def apply_settings(agent: Agent, settings: AgentSettings) -> None:
    """Pasa al agente los ajustes elegidos en el panel."""
    agent.configure(
        risk=RiskManager(PROFILES[settings.risk_profile], SimulatedBroker().commission_rate),
        strategies=[BreakoutStrategy(settings.breakout), TrendMomentumStrategy()],
        paused=[
            name
            for name, enabled in (
                (BreakoutStrategy.name, settings.breakout_enabled),
                (TrendMomentumStrategy.name, settings.momentum_enabled),
                (LONG_TERM, settings.long_term_enabled),
            )
            if not enabled
        ],
        trading_enabled=settings.trading_enabled,
        fund=settings.fund,
    )
    agent.apply_allocation(settings.long_share_pct, settings.transition_days, datetime.now(UTC))


def run_with_panel(config: Config, journal: Journal, port: int) -> None:
    """Arranca el panel en otro proceso y el agente en este. Al cerrar, se paran los dos."""
    prepare_users(config, journal)
    panel = subprocess.Popen([sys.executable, "-m", "broker", "panel", "--port", str(port)])
    try:
        run_agent(config, journal, once=False)
    finally:
        panel.terminate()
        panel.wait()


def run_agent(config: Config, journal: Journal, *, once: bool) -> None:
    """Arranca el agente y lo mantiene funcionando hasta recibir una señal de fin."""
    changed = journal.record_config(
        {
            "version": __version__,
            "watchlist": ",".join(load_watchlist()),
            **load_settings(journal, config).as_config(),
        },
        datetime.now(UTC),
    )
    if changed:
        logger.info("Cambios de configuración registrados: %s", ", ".join(changed))

    notifier = build_notifier(config)
    agent = build_agent(config, journal, notifier)
    runner = Runner(
        agent,
        journal,
        notifier,
        refresh_settings=lambda: apply_settings(agent, load_settings(journal, config)),
    )
    if once:
        runner.tick(datetime.now(UTC))
        return

    # Ctrl+C o la parada del servicio: se termina el ciclo en curso y se sale limpiamente.
    stop_event = threading.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: stop_event.set())
    notifier.send(f"🚀 Broker {__version__} arrancado en modo {config.broker_mode}")
    runner.run_forever(stop_event)
    logger.info("Agente detenido.")


def run_panel(config: Config, database: Path, port: int, *, demo: bool) -> None:
    """Sirve el panel. Solo escucha en este equipo: para abrirlo fuera, ver deploy/README.md."""
    if not (WEB_FOLDER / "index.html").exists():
        raise SystemExit("Falta compilar el panel: cd web && npm ci && npm run build")

    def find_password(username: str) -> str | None:
        # Una conexión por intento: SQLite no permite compartirla entre hilos.
        journal = Journal(database)
        try:
            return journal.user_password(username)
        finally:
            journal.close()

    app = create_app(
        PanelOptions(
            config=config,
            database=database,
            auth=Auth(find_password),
            web_folder=WEB_FOLDER,
            prices=CachedPriceSource(YahooPriceSource(), PRICES_DIR),
            watchlist=load_watchlist(),
            demo=demo,
        )
    )
    print(f"\nPanel en http://127.0.0.1:{port} (Ctrl+C para cerrarlo)\n")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


def prepare_users(config: Config, journal: Journal) -> None:
    """Comprueba que alguien pueda entrar en el panel."""
    if journal.has_users():
        return
    if not config.panel_password:
        raise SystemExit("No hay usuarios. Crea uno con: uv run broker user")
    # Quien ya usaba el panel solo con PANEL_PASSWORD entra ahora como «admin».
    try:
        journal.save_user("admin", protect(config.panel_password), datetime.now(UTC))
    except ValueError as exc:
        raise SystemExit(f"PANEL_PASSWORD: {exc}") from None
    print("Usuario «admin» creado con la contraseña de PANEL_PASSWORD.")


def ask_user(journal: Journal) -> None:
    """Pide un usuario y su contraseña en la terminal, sin mostrarla al escribir."""
    username = input("Usuario: ").strip()
    if not 1 <= len(username) <= 50:
        raise SystemExit("El usuario tiene que tener entre 1 y 50 caracteres.")
    password = getpass.getpass("Contraseña: ")
    if password != getpass.getpass("Repítela: "):
        raise SystemExit("Las contraseñas no coinciden.")
    try:
        journal.save_user(username, protect(password), datetime.now(UTC))
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(f"Guardado. Ya puedes entrar en el panel como «{username}».")


def create_test_user(database: Path) -> tuple[str, str]:
    """Usuario al azar para la demostración. Cambia cada vez y no se guarda en el código."""
    username, password = f"prueba-{secrets.token_hex(2)}", secrets.token_urlsafe(12)
    journal = Journal(database)
    try:
        journal.delete_users()
        journal.save_user(username, protect(password), datetime.now(UTC))
    finally:
        journal.close()
    return username, password


def run_demo(port: int, *, reset: bool) -> None:
    """Prepara los datos de demostración, si hace falta, y abre el panel."""
    setup_logging("WARNING")
    if reset or not DEMO_DATABASE.exists():
        print("Preparando la demostración con precios reales (alrededor de un minuto)…")
        today = datetime.now(NEW_YORK).date()
        source = CachedPriceSource(YahooPriceSource(), PRICES_DIR, today=lambda: today)
        build_demo(DEMO_DATABASE, source, load_watchlist(), today)
    config = Config(
        broker_mode="demo",
        log_level="WARNING",
        database_url="",
        etoro_api_key="",
        etoro_user_key="",
        telegram_bot_token="",
        telegram_chat_id="",
        risk_profile="moderate",
        initial_capital=INITIAL_CAPITAL,
        trading_enabled=True,
        panel_password="",
        panel_domain="",
    )
    username, password = create_test_user(DEMO_DATABASE)
    print(f"\nUsuario de prueba: {username}\nContraseña:        {password}")
    run_panel(config, DEMO_DATABASE, port, demo=True)


def main(argv: list[str] | None = None) -> None:
    """Lee la orden, prepara la configuración, los logs y el diario, y la ejecuta."""
    use_utf8_output()
    parser = argparse.ArgumentParser(
        prog="broker",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="órdenes:\n" + "\n".join(f"  {name:<8} {text}" for name, text in COMMANDS.items()),
    )
    parser.add_argument("command", nargs="?", default="run", choices=COMMANDS, metavar="orden")
    parser.add_argument("--port", type=int, default=8000, help="puerto del panel")
    parser.add_argument("--reset", action="store_true", help="vuelve a crear la demostración")
    arguments = parser.parse_args(argv)
    command = arguments.command
    if command == "demo":
        run_demo(arguments.port, reset=arguments.reset)
        return

    config = load_config()
    setup_logging(config.log_level)
    journal = Journal(database_path(config.database_url))
    try:
        journal.start_account(config.initial_capital)
        if command in ("start", "run", "once"):
            with single_agent(database_path(config.database_url)):
                logger.info("Broker %s arrancado en modo %s", __version__, config.broker_mode)
                if command == "start":
                    run_with_panel(config, journal, arguments.port)
                else:
                    run_agent(config, journal, once=command == "once")
        elif command == "status":
            print(build_agent(config, journal, LogNotifier()).status(datetime.now(UTC)))
        elif command == "report":
            reports = (equity_report, trades_report, decisions_report)
            print("\n\n".join(report(journal) for report in reports))
        elif command == "backup":
            print(f"Copia guardada en {journal.backup(BACKUPS_DIR, datetime.now(UTC))}")
        elif command == "user":
            ask_user(journal)
        elif command == "panel":
            prepare_users(config, journal)
            run_panel(config, database_path(config.database_url), arguments.port, demo=False)
        else:
            journal.stopped = command == "stop"
            print("Parado: no se harán más compras." if journal.stopped else "Reanudado.")
    except AlreadyRunningError as exc:
        raise SystemExit(str(exc)) from None
    finally:
        journal.close()


# Permite ejecutar este archivo directamente además de con `python -m broker`.
if __name__ == "__main__":
    main()
