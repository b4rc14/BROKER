"""Login del panel: una sola contraseña y sesiones en memoria."""

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

MIN_PASSWORD_LENGTH = 12
SESSION_DURATION = timedelta(hours=12)
MAX_FAILURES = 5
FAILURE_WINDOW = timedelta(minutes=5)


class TooManyAttemptsError(Exception):
    """Demasiados intentos fallidos seguidos."""


class Auth:
    """Comprueba la contraseña y gestiona las sesiones. Al reiniciar hay que volver a entrar."""

    def __init__(self, password: str) -> None:
        if len(password) < MIN_PASSWORD_LENGTH:
            raise ValueError(
                f"PANEL_PASSWORD tiene que tener al menos {MIN_PASSWORD_LENGTH} caracteres."
            )
        self._password = _digest(password)
        self._sessions: dict[bytes, datetime] = {}
        self._failures: list[datetime] = []

    def login(self, password: str, now: datetime) -> str | None:
        """Devuelve el identificador de una sesión nueva, o None si la contraseña no es."""
        self._failures = [at for at in self._failures if now - at < FAILURE_WINDOW]
        if len(self._failures) >= MAX_FAILURES:
            raise TooManyAttemptsError
        # `compare_digest` tarda siempre lo mismo: el tiempo no da pistas sobre la contraseña.
        if not hmac.compare_digest(_digest(password), self._password):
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


def _digest(text: str) -> bytes:
    return hashlib.sha256(text.encode()).digest()
