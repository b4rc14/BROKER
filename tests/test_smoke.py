"""Test de humo: comprueba que el paquete se puede importar.

Sirve como ejemplo de test y para verificar que el entorno (uv, layout src/,
pytest) está bien configurado. Los tests reales los escribiré yo.
"""

import broker


def test_package_has_version() -> None:
    """El paquete expone su versión en `__version__`."""
    assert isinstance(broker.__version__, str)
    assert broker.__version__


# TODO: añadir tests de cada módulo a medida que los implemente
# (empezando por el gestor de riesgo y el gestor de capital).
