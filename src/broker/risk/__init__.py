"""Gestor de riesgo y perfiles (v1).

Sirve para comprobar cada orden contra los límites del perfil de riesgo
(pérdida máxima por operación y diaria, número de operaciones, exposición,
concentración, apalancamiento) y devolver PASS o BLOCK con el motivo. Ninguna
orden se lo salta y sus topes duros no se pueden desactivar desde fuera del código.

- `profiles.py`: límites de cada perfil y topes duros comunes a todos.
- `manager.py`: órdenes, foto de la cuenta y comprobaciones PASS/BLOCK.
"""
