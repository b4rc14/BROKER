"""Punto de entrada: `python -m broker <orden>` o el comando `broker <orden>`.

Sin orden, arranca el agente 24/7. Las demás sirven para consultarlo o pararlo desde
la terminal, aunque el agente esté funcionando a la vez en otro proceso.
"""

import argparse
import logging
import signal
import threading
from datetime import UTC, datetime
from pathlib import Path

from broker import __version__
from broker.brokers.simulated import SimulatedBroker
from broker.config import Config, load_config
from broker.data.cache import CachedPriceSource
from broker.data.events import YahooEventSource
from broker.data.quotes import YahooQuoteSource
from broker.data.sources.yahoo import YahooPriceSource
from broker.data.watchlist import load_watchlist
from broker.journal.report import decisions_report, equity_report, trades_report
from broker.journal.store import Journal, database_path
from broker.logging_setup import setup_logging, use_utf8_output
from broker.notifier.base import LogNotifier, Notifier
from broker.notifier.telegram import TelegramNotifier
from broker.risk.manager import RiskManager
from broker.risk.profiles import PROFILES
from broker.scheduler.agent import Agent
from broker.scheduler.market_calendar import NEW_YORK
from broker.scheduler.runner import Runner
from broker.strategies.short_term.breakout import BreakoutStrategy

logger = logging.getLogger(__name__)

PRICES_DIR = Path("data/prices")
BACKUPS_DIR = Path("data/backups")

COMMANDS = {
    "run": "arranca el agente 24/7 (por defecto)",
    "once": "hace una sola pasada con lo que toque ahora y termina",
    "status": "muestra el estado de la cuenta",
    "report": "muestra resultados de operaciones y decisiones",
    "stop": "botón de parada: no se hacen más compras",
    "resume": "quita la parada",
    "backup": "guarda una copia del diario en data/backups",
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
    return Agent(
        journal=journal,
        # «Hoy» es el día de Nueva York: en el servidor puede ser ya el día siguiente.
        prices=CachedPriceSource(
            YahooPriceSource(), PRICES_DIR, today=lambda: datetime.now(NEW_YORK).date()
        ),
        quotes=YahooQuoteSource(),
        events=YahooEventSource(),
        broker=broker,
        risk=RiskManager(PROFILES[config.risk_profile], broker.commission_rate),
        notifier=notifier,
        strategies=[BreakoutStrategy()],
        watchlist=load_watchlist(),
        trading_enabled=config.trading_enabled,
    )


def run_agent(config: Config, journal: Journal, *, once: bool) -> None:
    """Arranca el agente y lo mantiene funcionando hasta recibir una señal de fin."""
    changed = journal.record_config(
        {
            "version": __version__,
            "risk_profile": PROFILES[config.risk_profile],
            "trading_enabled": config.trading_enabled,
            "breakout": BreakoutStrategy().params,
            "watchlist": ",".join(load_watchlist()),
        },
        datetime.now(UTC),
    )
    if changed:
        logger.info("Cambios de configuración registrados: %s", ", ".join(changed))

    notifier = build_notifier(config)
    runner = Runner(build_agent(config, journal, notifier), journal, notifier)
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


def main(argv: list[str] | None = None) -> None:
    """Lee la orden, prepara la configuración, los logs y el diario, y la ejecuta."""
    use_utf8_output()
    parser = argparse.ArgumentParser(
        prog="broker",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="órdenes:\n" + "\n".join(f"  {name:<8} {text}" for name, text in COMMANDS.items()),
    )
    parser.add_argument("command", nargs="?", default="run", choices=COMMANDS, metavar="orden")
    command = parser.parse_args(argv).command

    config = load_config()
    setup_logging(config.log_level)
    journal = Journal(database_path(config.database_url))
    try:
        journal.start_account(config.initial_capital)
        if command in ("run", "once"):
            logger.info("Broker %s arrancado en modo %s", __version__, config.broker_mode)
            run_agent(config, journal, once=command == "once")
        elif command == "status":
            print(build_agent(config, journal, LogNotifier()).status(datetime.now(UTC)))
        elif command == "report":
            reports = (equity_report, trades_report, decisions_report)
            print("\n\n".join(report(journal) for report in reports))
        elif command == "backup":
            print(f"Copia guardada en {journal.backup(BACKUPS_DIR, datetime.now(UTC))}")
        else:
            journal.stopped = command == "stop"
            print("Parado: no se harán más compras." if journal.stopped else "Reanudado.")
    finally:
        journal.close()


# Permite ejecutar este archivo directamente además de con `python -m broker`.
if __name__ == "__main__":
    main()
