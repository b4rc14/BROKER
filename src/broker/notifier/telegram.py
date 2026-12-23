"""Bot de Telegram: envía avisos y recibe el botón de parada."""

import json
import logging
import urllib.request
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10
MAX_MESSAGE_LENGTH = 4_000  # Telegram admite 4096 caracteres
# Botones fijos bajo el chat: al pulsarlos se envía ese texto.
KEYBOARD = {"keyboard": [["/parar", "/reanudar"], ["/estado"]], "resize_keyboard": True}

# Función que llama a un método de la API de Telegram. Se puede sustituir en los tests.
Transport = Callable[[str, dict[str, Any]], Any]


class TelegramNotifier:
    """Notificador por Telegram. Solo obedece al chat configurado. Cumple `Notifier`."""

    def __init__(self, token: str, chat_id: str, transport: Transport | None = None) -> None:
        self._token = token
        self._chat_id = chat_id
        self._call = transport or self._http_call
        # Primer mensaje sin leer. Telegram borra los anteriores al pedir los siguientes.
        self._offset = 0

    def send(self, text: str) -> None:
        """Envía un aviso. Sin formato: los titulares de noticias podrían romper el HTML."""
        try:
            self._call(
                "sendMessage",
                {
                    "chat_id": self._chat_id,
                    "text": text[:MAX_MESSAGE_LENGTH],
                    "reply_markup": KEYBOARD,
                },
            )
        except Exception as exc:
            self._log_failure("enviar el aviso", exc)

    def poll_commands(self) -> list[str]:
        """Lee los mensajes nuevos y devuelve los comandos de mi chat."""
        try:
            updates = self._call("getUpdates", {"offset": self._offset, "timeout": 0})
        except Exception as exc:
            self._log_failure("leer los comandos", exc)
            return []

        commands: list[str] = []
        for update in updates:
            self._offset = max(self._offset, int(update["update_id"]) + 1)
            message = update.get("message") or {}
            text = str(message.get("text") or "").strip()
            # Cualquiera puede escribir al bot si encuentra su nombre: se ignora a los demás.
            if str((message.get("chat") or {}).get("id")) != self._chat_id:
                logger.warning("Mensaje de Telegram de un chat no autorizado: ignorado")
            elif text.startswith("/") and len(text) > 1:
                # «/parar@MiBot ahora» → «parar»
                commands.append(text[1:].split()[0].split("@")[0].lower())
        return commands

    @staticmethod
    def _log_failure(action: str, exc: Exception) -> None:
        # Solo el tipo de error: el mensaje completo podría incluir la URL, que lleva el token.
        logger.warning("No se ha podido %s en Telegram (%s)", action, type(exc).__name__)

    def _http_call(self, method: str, payload: dict[str, Any]) -> Any:
        """Llama a la API con la librería estándar, sin dependencias nuevas."""
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{self._token}/{method}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)["result"]
