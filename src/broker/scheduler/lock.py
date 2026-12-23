"""Bloqueo para que solo funcione un agente por cuenta."""

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO


class AlreadyRunningError(Exception):
    """Ya hay un agente funcionando con esa cuenta."""


@contextmanager
def single_agent(database: Path) -> Iterator[None]:
    """Mantiene el bloqueo mientras el agente funciona.

    Dos agentes a la vez podrían comprar lo mismo dos veces. El bloqueo lo lleva el sistema
    operativo, así que se suelta solo aunque el programa se cierre de golpe.
    """
    with database.with_suffix(".lock").open("ab") as file:
        try:
            _lock(file)
        except OSError:
            raise AlreadyRunningError(
                "Ya hay un agente funcionando con esta cuenta. Ciérralo antes de abrir otro."
            ) from None
        yield


def _lock(file: BinaryIO) -> None:
    """Bloquea el archivo o lanza `OSError` si ya lo está. Se suelta al cerrarlo."""
    if sys.platform == "win32":
        import msvcrt

        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
