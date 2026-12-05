"""Configuración del registro (logs) del agente.

Sirve para que todos los módulos escriban mensajes con el mismo formato
(fecha, nivel y módulo de origen). En un agente 24/7 los logs son la principal
forma de saber qué ha hecho y por qué.
"""

import logging

# Formato de cada línea: fecha y hora | nivel | módulo que escribe | mensaje.
LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logging(level: str) -> None:
    """Configura el `logging` estándar con el nivel indicado (p. ej. "INFO", "DEBUG")."""
    # TODO: más adelante, valorar guardar los logs también en un archivo para el servidor.
    logging.basicConfig(level=level, format=LOG_FORMAT, datefmt=DATE_FORMAT)
