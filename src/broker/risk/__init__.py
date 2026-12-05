"""Gestor de riesgo y perfiles (v1).

Sirve para comprobar cada orden contra los límites del perfil de riesgo
(pérdida máxima por operación y diaria, número de operaciones, exposición,
concentración, apalancamiento) y devolver PASS o BLOCK con el motivo. Ninguna
orden se lo salta y sus topes duros no se pueden desactivar desde fuera del código.

# TODO: implementar los perfiles (conservador, moderado, agresivo) y las
# comprobaciones PASS/BLOCK. Es el módulo que más tests debería tener.
"""
