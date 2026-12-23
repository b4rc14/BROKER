"""Bucle 24/7: decide cuándo toca cada ciclo y aguanta los errores."""

import logging
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from broker.journal.store import Journal
from broker.notifier.base import Notifier
from broker.scheduler.agent import Agent, DataNotReadyError
from broker.scheduler.market_calendar import (
    NEW_YORK,
    is_session,
    previous_session,
    session_close,
    session_open,
)

logger = logging.getLogger(__name__)

TICK_SECONDS = 10  # cada cuánto se miran los comandos: es lo que tarda el botón de parada
SESSION_INTERVAL = timedelta(minutes=5)
# Margen tras el cierre para que Yahoo publique los precios definitivos.
CLOSING_DELAY = timedelta(minutes=30)
CLOSING_RETRY = timedelta(minutes=15)
ERROR_NOTICE_INTERVAL = timedelta(hours=1)

HELP = "Comandos: /parar (no comprar más), /reanudar, /estado"


class Runner:
    """Ejecuta el agente. `tick` no espera ni mira el reloj, así que se puede testear."""

    def __init__(
        self,
        agent: Agent,
        journal: Journal,
        notifier: Notifier,
        refresh_settings: Callable[[], None] = lambda: None,
    ) -> None:
        # Se llama en cada pasada para aplicar los cambios hechos desde el panel.
        self._refresh_settings = refresh_settings
        self._agent = agent
        self._journal = journal
        self._notifier = notifier
        self._next_session_cycle = datetime.min.replace(tzinfo=UTC)
        self._next_closing_try = datetime.min.replace(tzinfo=UTC)
        self._last_error_notice: dict[str, datetime] = {}

    def run_forever(self, stop_event: threading.Event) -> None:
        """Repite `tick` hasta que se pida terminar (nunca a mitad de un ciclo)."""
        while not stop_event.is_set():
            self.tick(datetime.now(UTC))
            stop_event.wait(TICK_SECONDS)

    def tick(self, now: datetime) -> None:
        """Hace lo que toque en este momento."""
        # Señal de vida: el panel la usa para saber si el agente está en marcha.
        self._guard("latido", now, lambda: self._journal.set_state("heartbeat", now.isoformat()))
        self._guard("ajustes", now, self._refresh_settings)
        # Los comandos van primero: el botón de parada tiene prioridad sobre las compras.
        self._guard("comandos", now, lambda: self._handle_commands(now))

        # Si el servidor estuvo apagado, aquí se recupera el último cierre sin procesar. Va antes
        # que la sesión para que ese cierre no incluya operaciones de hoy.
        closed = last_closed_session(now)
        if self._journal.get_state("last_closing") != closed.isoformat() and (
            now >= self._next_closing_try
        ):
            self._next_closing_try = now + CLOSING_RETRY
            self._guard("cierre", now, lambda: self._close(closed, now))

        day = now.astimezone(NEW_YORK).date()
        if (
            is_session(day)
            and session_open(day) <= now < session_close(day)
            and now >= self._next_session_cycle
        ):
            self._next_session_cycle = now + SESSION_INTERVAL
            self._guard("sesión", now, lambda: self._agent.session_cycle(now))

    def _close(self, day: date, now: datetime) -> None:
        try:
            self._agent.closing_cycle(day, now)
        except DataNotReadyError as exc:
            logger.info("%s Se reintentará.", exc)
            return
        # Se marca al final: si algo falla a medias, el ciclo se repite entero.
        self._journal.set_state("last_closing", day.isoformat())
        self._next_closing_try = now

    def _handle_commands(self, now: datetime) -> None:
        for command in self._notifier.poll_commands():
            logger.info("Comando recibido: %s", command)
            if command in ("parar", "stop"):
                self._journal.stopped = True
                self._notifier.send(
                    "🛑 Parado: no haré más compras. Sigo vigilando las ventas de lo que hay "
                    "en cartera. Usa /reanudar para volver a comprar."
                )
            elif command == "reanudar":
                self._journal.stopped = False
                self._notifier.send("✅ Reanudado.")
            elif command == "estado":
                self._notifier.send(self._agent.status(now))
            else:
                self._notifier.send(HELP)

    def _guard(self, name: str, now: datetime, action: Callable[[], None]) -> None:
        """Ejecuta una tarea sin que un error detenga el agente."""
        try:
            action()
        except Exception as exc:
            logger.exception("Error en la tarea «%s»", name)
            self._remember_error(f"{name}: {type(exc).__name__}", now)
            last = self._last_error_notice.get(name)
            # Un error que se repite cada pocos segundos no debe llenar el móvil de avisos.
            if last is None or now - last >= ERROR_NOTICE_INTERVAL:
                self._last_error_notice[name] = now
                self._notifier.send(f"⚠️ Error en «{name}»: {type(exc).__name__}. Mira los logs.")

    def _remember_error(self, text: str, now: datetime) -> None:
        """Guarda el último error para el panel. Si es el diario lo que falla, no insiste."""
        try:
            self._journal.set_state("last_error", f"{now.isoformat()}|{text}")
        except Exception:
            logger.exception("No se ha podido guardar el error en el diario")


def last_closed_session(now: datetime) -> date:
    """Última sesión cuyos precios de cierre ya deberían estar publicados."""
    day = now.astimezone(NEW_YORK).date()
    if is_session(day) and now >= session_close(day) + CLOSING_DELAY:
        return day
    return previous_session(day)
