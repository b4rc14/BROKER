"""Punto de entrada del agente: se ejecuta con `python -m broker` o con el comando `broker`."""

import logging

from broker import __version__
from broker.config import load_config
from broker.logging_setup import setup_logging


def main() -> None:
    """Carga la configuración, prepara los logs y arranca el agente."""
    config = load_config()
    setup_logging(config.log_level)

    logger = logging.getLogger(__name__)
    logger.info("Broker %s arrancado en modo %s", __version__, config.broker_mode)

    # TODO: aquí irá el arranque del planificador (módulo `scheduler`), que ejecutará
    # el ciclo 24/7 del agente. De momento el programa solo arranca y termina.


# Permite ejecutar este archivo directamente además de con `python -m broker`.
if __name__ == "__main__":
    main()
