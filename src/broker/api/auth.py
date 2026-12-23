"""Inicio de sesión del panel. Las contraseñas y los parámetros están en `security.py`."""

import hashlib
import secrets
from collections.abc import Callable
from datetime import datetime

from broker.api.security import FAILURE_WINDOW, MAX_FAILURES, SESSION_DURATION, matches, protect


class TooManyAttemptsError(Exception):
    """Demasiados intentos fallidos seguidos."""


class Auth:
    """Comprueba los usuarios y gestiona las sesiones. Al reiniciar hay que volver a entrar."""

    def __init__(self, find_password: Callable[[str], str | None]) -> None:
        """`find_password`: contraseña protegida de un usuario, o None si no existe."""
        self._find_password = find_password
        # Para un usuario que no existe se comprueba esta: así tarda lo mismo y no se puede
        # averiguar qué usuarios hay.
        self._nobody = protect(secrets.token_urlsafe(32))
        self._sessions: dict[bytes, datetime] = {}
        self._failures: list[datetime] = []

    def login(self, username: str, password: str, now: datetime) -> str | None:
        """Devuelve el identificador de una sesión nueva, o None si los datos no son correctos."""
        self._failures = [at for at in self._failures if now - at < FAILURE_WINDOW]
        if len(self._failures) >= MAX_FAILURES:
            raise TooManyAttemptsError
        saved = self._find_password(username)
        correct = matches(password, saved or self._nobody)
        if saved is None or not correct:
            self._failures.append(now)
            return None
        self._failures.clear()
        self._sessions = {key: end for key, end in self._sessions.items() if end > now}
        token = secrets.token_urlsafe(32)
        self._sessions[_digest(token)] = now + SESSION_DURATION
        return token

    def is_valid(self, token: str | None, now: datetime) -> bool:
        """Indica si la sesión existe y no ha caducado."""
        if not token:
            return False
        end = self._sessions.get(_digest(token))
        return end is not None and now < end

    def logout(self, token: str | None) -> None:
        if token:
            self._sessions.pop(_digest(token), None)


def _digest(token: str) -> bytes:
    """Las sesiones son textos largos al azar: para ellas basta una huella rápida."""
    return hashlib.sha256(token.encode()).digest()
