"""Interfaz común de los notificadores."""

import logging
from typing import Protocol

logger = logging.getLogger(__name__)


class Notifier(Protocol):
    """Canal por el que el agente avisa y recibe órdenes de control.

    Ninguno de los dos métodos debe lanzar errores: que falle un aviso no puede impedir
    que el agente venda una posición.
    """

    def send(self, text: str) -> None:
        """Envía un aviso."""
        ...

    def poll_commands(self) -> list[str]:
        """Devuelve los comandos recibidos desde la última consulta (sin la barra inicial)."""
        ...


class LogNotifier:
    """Escribe los avisos en el log. Se usa cuando Telegram no está configurado."""

    def send(self, text: str) -> None:
        logger.info("Aviso: %s", text)

    def poll_commands(self) -> list[str]:
        return []
