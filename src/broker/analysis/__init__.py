"""Motor de análisis (v1).

Sirve para validar y puntuar cada oportunidad que detectan las estrategias,
combinando noticias y eventos próximos, simulación de resultados (Monte Carlo
y repetición histórica de la regla) y relación beneficio/riesgo y liquidez.
Solo las oportunidades que superan un umbral pasan al gestor de capital.

- `simulation.py`: Monte Carlo y repetición de la regla en el pasado.
- `news.py`: evaluación de titulares y de la próxima presentación de resultados.
- `engine.py`: une todo en una puntuación de 0 a 10 con su razonamiento.
"""
