"""Estrategias: interfaz común (v1).

Sirve para definir el "contrato" que cumple toda estrategia: qué datos necesita,
cómo detecta compras (activos que no tengo), cómo detecta ventas (activos que
tengo) y qué parámetros tiene. Gracias a esta interfaz las estrategias son
intercambiables y se pueden añadir nuevas sin tocar el resto del agente.

# TODO: diseñar la interfaz común de estrategia que implementarán
# `short_term` (v1) y `long_term` (v2).
"""
