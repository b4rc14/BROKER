"""Planificador: ciclo de ejecución 24/7 (v1).

Sirve para orquestar el ciclo del agente (vigilar → detectar → analizar →
decidir → ejecutar → registrar) a los intervalos que necesite cada estrategia.

- `market_calendar.py`: cuándo abre y cierra la bolsa de Nueva York.
- `agent.py`: qué hace el agente durante la sesión y tras el cierre.
- `runner.py`: el bucle que decide cuándo toca cada cosa.
"""
