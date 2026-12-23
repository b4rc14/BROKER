"""Diario de decisiones y operaciones + evaluador (v1).

Sirve para registrar cada señal, análisis, decisión (ejecutada o descartada),
operación con su resultado (divisa y euros) y cambio de configuración,
y para evaluar después las decisiones a distintos plazos frente al S&P 500.

- `schema.py`: tablas de SQLite y migraciones.
- `store.py`: lectura y escritura del diario.
- `evaluator.py`: qué pasó después de cada decisión.
- `report.py`: resúmenes de resultados.
"""
