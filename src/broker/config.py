"""Carga de la configuración desde variables de entorno (archivo `.env`).

Sirve para tener un único sitio donde se leen y validan los ajustes del agente.
Así el resto del código recibe un objeto con tipos y no tiene que tocar
`os.environ` directamente. Las claves secretas solo viven en `.env`, nunca en el repo.
"""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

# Modos de funcionamiento permitidos. De momento solo la cuenta demo.
# TODO: cuando llegue el momento (v4, en standby), valorar si se añade otro modo.
ALLOWED_MODES = ("demo",)


class ConfigError(Exception):
    """Error de configuración: falta una variable obligatoria o tiene un valor no válido."""


@dataclass(frozen=True)
class Config:
    """Ajustes del agente. `frozen=True` impide modificarlos por error una vez cargados."""

    broker_mode: str
    log_level: str
    database_url: str
    etoro_api_key: str
    etoro_user_key: str
    telegram_bot_token: str
    telegram_chat_id: str


def _require(name: str) -> str:
    """Devuelve una variable obligatoria o lanza un error claro si no está definida."""
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigError(
            f"Falta la variable de entorno obligatoria '{name}'. "
            "Copia .env.example a .env y rellénala."
        )
    return value


def load_config() -> Config:
    """Lee el `.env` (si existe) y construye el objeto de configuración validado."""
    # Carga .env en os.environ sin pisar variables ya definidas en el sistema
    # (útil en el servidor, donde se pueden definir fuera del archivo).
    load_dotenv()

    broker_mode = _require("BROKER_MODE").lower()
    if broker_mode not in ALLOWED_MODES:
        raise ConfigError(
            f"BROKER_MODE='{broker_mode}' no es válido. Valores permitidos: {ALLOWED_MODES}."
        )

    return Config(
        broker_mode=broker_mode,
        log_level=_require("LOG_LEVEL").upper(),
        # Opcionales por ahora: se usarán en fases posteriores.
        database_url=os.getenv("DATABASE_URL", "sqlite:///data/broker.db"),
        etoro_api_key=os.getenv("ETORO_API_KEY", ""),
        etoro_user_key=os.getenv("ETORO_USER_KEY", ""),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", ""),
    )
