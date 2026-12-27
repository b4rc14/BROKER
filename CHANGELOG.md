# Changelog

Todos los cambios relevantes de este proyecto se documentan en este archivo.

El formato se basa en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/)
y el proyecto sigue [Versionado Semántico](https://semver.org/lang/es/).

## [Sin publicar]

### Añadido

- Estrategia de líderes mundiales, con empresas de 30 países, y su backtest (el agente no la usa).
- Acierto con las compras que siguen abiertas en el backtest de carteras con huecos.
- Escáner diario de señales de compra.
- Tamaño de posición, perfiles de riesgo y comprobaciones PASS/BLOCK.
- Motor de análisis: Monte Carlo, repetición histórica, liquidez, noticias y próximos resultados.
- Broker simulado con comisiones y deslizamiento.
- Diario en SQLite con evaluación automática de las decisiones e informes.
- Avisos y botón de parada por Telegram.
- Agente autónomo 24/7 con calendario de la NYSE y órdenes de terminal.
- Backtest con la composición histórica del S&P 500, sin sesgo de supervivencia.
- Backtest experimental de rotación por momentum.
- Estrategia de largo plazo con resultados de la SEC, su backtest y revisión mensual en el agente.
- Máximo de 5 empresas por sector en largo plazo.
- Reparto del capital entre corto y largo plazo desde el panel, con transición gradual.
- Fondo del S&P 500 para el dinero que no está en acciones, con un tope para las estrategias.
- Backtest de invertir el dinero parado en el S&P 500 o en renta fija.
- Estudio de los fallos de las estrategias de corto plazo.
- Estrategia de momentum por acción.
- Elección de la estrategia de cada acción, por el agente o por el usuario.
- Pantalla que explica cada estrategia.
- Inicio de sesión del panel con usuarios guardados en la base de datos.
- Panel de control web con login: resumen, cartera, operaciones, decisiones y ajustes.
- Ficha de cada acción con gráfico de precios, operaciones y decisiones.
- Stop y objetivo de cada posición modificables desde su ficha.
- Órdenes de compra a un precio elegido a mano.
- Modo de demostración del panel con precios reales.
- Configuración de despliegue con systemd y copias de seguridad.

### Corregido

- La caché de precios mezclaba escalas distintas tras un split o un dividendo.
- Yahoo puede devolver la última sesión sin precios: se reconstruye con datos por horas.
- Dos procesos a la vez podían dañar un archivo de precios guardado.
- El script del backtest fallaba en Windows al redirigir su salida.
- La caché de cierres sin ajustar daba por completos archivos a los que les faltaban años.
