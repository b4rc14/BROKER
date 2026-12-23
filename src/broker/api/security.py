"""ZONA DE SEGURIDAD: cómo se guardan y se comprueban las contraseñas del panel.

Todo lo que se puede decidir sobre seguridad del login está aquí. El resto del programa solo usa
`protect` y `matches`, así que se pueden cambiar por dentro sin tocar nada más.

Cómo funciona ahora:

1. La contraseña NO se guarda. Se guarda una huella (hash), que no se puede deshacer.
2. Cada usuario tiene una «sal» al azar: dos personas con la misma contraseña tienen huellas
   distintas, y no sirven las listas de huellas ya calculadas.
3. La huella se calcula miles de veces (PBKDF2) para que probar contraseñas en masa sea lento.
"""

import hashlib
import hmac
import secrets
from datetime import timedelta

# --- Parámetros -----------------------------------------------------------------------------

MIN_PASSWORD_LENGTH = 12
ITERATIONS = 200_000  # más = más seguro, pero cada inicio de sesión tarda más
SESSION_DURATION = timedelta(hours=12)  # después hay que volver a entrar
MAX_FAILURES = 5  # intentos fallidos antes de bloquear el login...
FAILURE_WINDOW = timedelta(minutes=5)  # ...durante este tiempo

# TODO: revisar estos valores (p. ej. las iteraciones que recomienda OWASP para PBKDF2-SHA256).
# TODO: decidir si se cambia PBKDF2 por un algoritmo más resistente (scrypt, Argon2).
# TODO: decidir si el bloqueo por intentos es por usuario o por IP; ahora es para todo el panel.


# --- Contraseñas ----------------------------------------------------------------------------


def protect(password: str) -> str:
    """Convierte una contraseña en el texto que se guarda: `iteraciones$sal$huella`."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"La contraseña necesita al menos {MIN_PASSWORD_LENGTH} caracteres.")
    salt = secrets.token_hex(16)
    return f"{ITERATIONS}${salt}${_fingerprint(password, salt, ITERATIONS)}"


def matches(password: str, saved: str) -> bool:
    """Comprueba una contraseña contra lo guardado por `protect`."""
    # Se usan las iteraciones guardadas: cambiar ITERATIONS no invalida las contraseñas antiguas.
    iterations, salt, fingerprint = saved.split("$")
    # `compare_digest` tarda siempre lo mismo: el tiempo no da pistas sobre la huella.
    return hmac.compare_digest(_fingerprint(password, salt, int(iterations)), fingerprint)


def _fingerprint(password: str, salt: str, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), iterations).hex()
