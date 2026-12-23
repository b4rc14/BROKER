# Cómo funciona el agente (v1)

Guía para entender el código. El README explica **qué** hace el proyecto; aquí se explica **cómo** está hecho y por qué.

## El ciclo de un día

El agente repite dos ciclos (`scheduler/agent.py`). El bucle de `scheduler/runner.py` decide cuándo toca cada uno.

| Cuándo | Qué hace |
|---|---|
| **30 min después del cierre** (`closing_cycle`) | Descarga los cierres → busca señales → puntúa cada una → comprobación previa de riesgo → guarda la decisión → evalúa decisiones antiguas → envía el resumen |
| **Cada 5 min con la bolsa abierta** (`session_cycle`) | Vigila stop, objetivo y plazo de cada posición → en la primera hora, hace las compras pendientes |
| **Cada 10 s** | Lee los comandos de Telegram |

Son los mismos momentos que usa el backtest: señal al cierre y compra en la apertura siguiente. Si el agente comprara en otro momento, el backtest no diría nada sobre él.

## Corto y largo plazo

El capital tiene dos partes y cada una compra solo con su dinero. Por defecto, **largo plazo tiene el 0 %**, porque en el backtest no demostró ninguna ventaja.

**Cambiar el reparto** (`capital/allocation.py` hace los cálculos y `scheduler/agent.py` los ejecuta):

1. Se calcula cuánto hay que mover con el capital de ese momento. Esa cantidad ya no cambia.
2. El efectivo libre pasa enseguida. Durante el plazo (14 días por defecto) pasa también el dinero de lo que se vaya vendiendo, y la parte que cede no compra nada.
3. Al acabar el plazo se vende lo que falte, empezando por lo que peor puntúa hoy, con ventas parciales si hace falta. Quedan en el diario como «cambio de reparto».
4. Después, cada parte se queda con lo que gane o pierda. Otro porcentaje a mitad de camino cancela la transición y calcula una nueva.

**Revisión de largo plazo** (cada 21 sesiones, tras el cierre): mira las empresas del S&P 500, decide las ventas y compras del día siguiente y tarda unos minutos, porque descarga los datos de unas 500 empresas. Si una descarga falla, esa posición se mantiene; si fallan muchas, la revisión se repite al día siguiente.

- **Stop al 35 %**: es una red de seguridad que **no está en el backtest**.
- **Objetivo**: el precio al que el PER llegaría a 60. Sube si mejoran los resultados, salvo que lo hayas puesto tú.
- **Límites**: 20 posiciones del 5 % de su parte y 5 empresas por sector como máximo. El límite por sector solo frena compras y no cuenta lo que haya en corto plazo. Los sectores salen de [datasets/s-and-p-500-companies](https://github.com/datasets/s-and-p-500-companies), basado en Wikipedia (CC BY-SA 4.0). La exposición y las pérdidas que frenan las compras son las del perfil elegido.
- Una acción no puede estar en las dos partes a la vez. Las órdenes a mano usan el dinero de corto plazo.

## Qué estrategia compra cada acción

En la pantalla Estrategias o en la ficha de la acción se elige una de estas opciones:

- **Decide el agente** (por defecto): mira todas. Si ruptura y momentum dan señal el mismo día, usa la de mejor puntuación. Largo plazo compra con su propio dinero y solo lo que no vaya a comprar corto plazo.
- **Una estrategia concreta**: solo se compra cuando se cumplan sus reglas.
- **No comprar**: el agente la ignora. Las órdenes a mano siguen funcionando.

La elección afecta a las compras nuevas; lo que ya está en cartera sigue con la estrategia que lo compró. Ojo: la puntuación con la que decide el agente **no ha demostrado predecir nada** (ver más abajo), así que es un criterio de desempate, no una ventaja.

Los textos de la pantalla están en `strategies/catalog.py` y usan los parámetros reales. Los resultados de los backtests están copiados a mano: si se repiten, hay que actualizarlos.

## Fondo del S&P 500

El dinero de corto plazo que no está en acciones se invierte en SPY, un fondo cotizado que copia el S&P 500. Se configura en Ajustes:

- **Para las estrategias, como máximo** (30 %): el tamaño de cada compra y los límites de riesgo se calculan sobre esta parte. Las órdenes a mano no tienen este tope.
- **Siempre en efectivo** (10 %): si baja, se vende fondo para reponerlo.

Cómo funciona:

- Se ajusta una vez al día, cuando ya no quedan compras pendientes. Las diferencias de menos de un 2 % del dinero de corto plazo no se tocan, por las comisiones.
- Si una compra necesita dinero, se vende el fondo justo antes. Si no se puede (por ejemplo, no hay precio), la compra espera al siguiente ciclo mientras dure la hora de compra.
- Todas las órdenes pasan por el gestor de riesgo. El botón de parada y los frenos por pérdidas impiden comprar fondo, pero no venderlo. No tiene stop.
- Un cambio de reparto hacia largo plazo vende el fondo primero.
- Se guarda aparte (`fund_orders`), así que no cuenta en el número de posiciones ni en el porcentaje de acierto. Al vender se descuenta primero lo más antiguo, como pide Hacienda.

Límites que conviene conocer:

- **El efectivo de largo plazo no va al fondo.**
- **Solo se compran acciones y participaciones enteras.** Con 10.000 $, el 30 % deja unos 300 $ por compra: las acciones más caras quedan descartadas con «no hay hueco en la cartera para una sola acción».
- No se cobran dividendos, así que el fondo simulado rinde algo menos que el real (alrededor de un 1 % al año).
- En Europa, un particular normalmente no puede comprar SPY. Con dinero real habría que usar un fondo equivalente europeo (UCITS).

## Camino de una compra

```
strategies/  →  analysis/  →  capital/  →  risk/  →  brokers/  →  journal/
  señal        puntuación     cantidad   PASS/BLOCK   ejecución    registro
```

1. **`strategies/`**: marca la señal, el stop y el objetivo.
2. **`analysis/`**: puntúa de 0 a 10 y explica por qué. Descarta la compra si hay resultados de la empresa en 3 días o menos, si falta liquidez o si no se llega al mínimo del perfil.
3. **`capital/sizing.py`**: calcula las acciones. Manda el menor de tres límites: riesgo, peso en la cartera y efectivo.
4. **`risk/manager.py`**: comprueba todos los límites y devuelve un veredicto con la **huella** de la orden.
5. **`brokers/simulated.py`**: solo ejecuta si el veredicto es PASS y la huella coincide. Nadie puede cambiar la orden después de aprobarla.
6. **`journal/store.py`**: guarda la compra y descuenta el efectivo en una sola transacción.

## Decisiones de diseño

- **El estado está en la base de datos, no en memoria.** Si el servidor se reinicia, el agente sigue donde estaba. Repetir un ciclo no duplica nada.
- **Cada pieza externa tiene una interfaz** (`PriceSource`, `QuoteSource`, `EventSource`, `Broker`, `Notifier`). Los tests usan versiones falsas y no necesitan internet.
- **Determinista.** La simulación Monte Carlo usa una semilla calculada con el activo y la fecha: con los mismos datos sale la misma decisión.
- **Ante la duda, no compra.** Sin cotización reciente, sin cierre del día o con un posible split, espera.
- **El botón de parada frena las compras, no las ventas.** Así los stops siguen limitando pérdidas.
- **Splits.** Los precios de Yahoo se reajustan hacia atrás. La caché lo detecta y se renueva, y la posición se ajusta para que un split 2x1 no parezca una caída del 50 %.

## Órdenes

| Orden | Para qué |
|---|---|
| `uv run broker start` | Arranca el agente y el panel juntos (Ctrl+C cierra los dos) |
| `uv run broker` | Arranca solo el agente 24/7. No deja tener dos a la vez con la misma cuenta |
| `uv run broker once` | Una sola pasada con lo que toque ahora |
| `uv run broker status` | Estado de la cuenta |
| `uv run broker report` | Resultados de operaciones y decisiones |
| `uv run broker stop` / `resume` | Botón de parada |
| `uv run broker user` | Crea un usuario del panel o le cambia la contraseña |
| `uv run broker backup` | Copia del diario |
| `uv run python -m broker.scanner` | Señales de hoy, sin guardar nada |
| `uv run python backtest/run_breakout.py` | Backtest de la estrategia |
| `uv run python backtest/run_historical.py` | Backtest sin sesgo (añade `momentum` para probar esa estrategia), con las empresas que había en el S&P 500 en cada momento |
| `uv run python backtest/run_momentum.py` | Backtest de la rotación por momentum (experimento) |
| `uv run python backtest/run_long_term.py` | Backtest de la estrategia de largo plazo |
| `uv run python backtest/run_cash_fund.py` | Dinero parado en efectivo, en el S&P 500 o en renta fija (añade `momentum` para esa estrategia) |
| `uv run python backtest/run_failure_study.py` | En qué condiciones ganan y pierden las señales (añade `momentum` para esa estrategia) |
| `uv run python backtest/run_analysis.py` | ¿Acierta la puntuación? (ejecutar antes el backtest) |

La configuración está en `.env` (ver `.env.example`). `INITIAL_CAPITAL` solo se usa la primera vez.

### Panel de control

```bash
cd web && npm ci && npm run build && cd ..   # solo la primera vez o si cambia web/
uv run broker demo                           # panel con datos de demostración, sin .env
uv run broker panel                          # panel con tu cuenta simulada
```

Se abre en http://127.0.0.1:8000. Para entrar hace falta un usuario: en la demostración se crea uno al azar y sale en la terminal; para el panel real, créalo con `uv run broker user`. Si ya tenías `PANEL_PASSWORD` en `.env`, entra con el usuario `admin` y esa contraseña. El agente (`uv run broker`) y el panel son dos procesos: cada uno va en su terminal.

- **El panel no opera ni descarga precios.** Muestra lo que el agente guarda en el diario, así que los precios se actualizan cada 5 minutos con la bolsa abierta y el agente encendido.
- **Ficha de cada acción.** Al pulsar el nombre de una acción se ve su gráfico de hasta un año, en línea o en velas, con las compras y las ventas. Solo las acciones en cartera se actualizan durante la sesión; las demás cambian con cada cierre. El histórico está ajustado por dividendos y puede variar un poco respecto al precio al que se operó.
- **Stop y objetivo a mano.** En la ficha de una acción en cartera se pueden arrastrar en el gráfico o escribir. El stop se puede subir siempre, pero no bajar más de lo que permite el perfil de riesgo. El precio de entrada no se cambia porque es lo que se pagó. Los cambios quedan en el historial de Ajustes.
- **Órdenes de compra a mano.** En la ficha de una acción que no esté en cartera se puede pedir «compra 3 si baja a 650 $», con su stop y su objetivo. El agente la mira cada 5 minutos con la bolsa abierta y espera hasta que se cumpla o se cancele. Pasa por el gestor de riesgo al crearla y otra vez al comprar; con las compras paradas o sin hueco, sigue esperando. Se cancela sola si hay un split o si el precio cae de golpe por debajo del stop. No tiene plazo máximo de venta y se guarda como estrategia «Orden tuya», aparte de los resultados del agente.
- **Los ajustes guardados en el panel mandan sobre los del `.env`.** El agente los aplica en su siguiente pasada (10 segundos) y quedan en el historial.
- **La demostración** hace pasar al agente real por los últimos meses con precios reales, en `data/demo.db`. No incluye noticias. Con `--reset` se vuelve a crear.
- **Reparto del capital.** En Ajustes se elige qué parte va a cada estrategia y se ve cuánto dinero se moverá. En Cartera está el capital de cada parte.

- **Seguridad del login.** Cómo se protegen las contraseñas, la duración de la sesión y el bloqueo por intentos están en un solo archivo, `src/broker/api/security.py`. Los usuarios se guardan en la base de datos, nunca con la contraseña a la vista.

Cómo está hecho: `src/broker/api/` (FastAPI) y `web/` (React + TypeScript, sin librerías de gráficas).

### Telegram

1. Crea un bot con [@BotFather](https://t.me/BotFather) y copia el token en `TELEGRAM_BOT_TOKEN`.
2. Escribe algo al bot y abre `https://api.telegram.org/bot<TOKEN>/getUpdates`: tu `TELEGRAM_CHAT_ID` es el número de `chat.id`.
3. Comandos: `/parar`, `/reanudar` y `/estado`.

## Qué dicen los datos (23 de diciembre de 2026)

| 2015 – 2026, 50 acciones | Estrategia de ruptura | S&P 500 (SPY) |
|---|---|---|
| Rentabilidad anual | 6,0 % | 13,0 % |
| Peor caída | −18,8 % | −33,7 % |
| Operaciones (ganadoras) | 1.667 (48 %) | — |

- **La estrategia no bate al índice.** Cae menos, pero gana menos de la mitad.
- **Ese 6 % está inflado**: la lista son las 50 mayores empresas de *hoy*, es decir, las que ya sabemos que subieron (sesgo de supervivencia). Ver el apartado siguiente.
- **La puntuación del análisis no predice el resultado**: en 1.521 señales pasadas, su correlación con la ganancia es −0,03. Los pesos no se han ajustado para mejorarla, porque optimizar con los mismos datos con los que se mide da resultados falsos.

### Sin sesgo de supervivencia

`run_historical.py` repite el backtest comprando solo empresas que estaban en el S&P 500 ese día (composición de [fja05680/sp500](https://github.com/fja05680/sp500), licencia MIT). Como hay más señales que huecos en la cartera, se prueban 10 órdenes de compra al azar.

| 2015 – 2026 | Rentabilidad anual | Peor caída | Último año |
|---|---|---|---|
| S&P 500 (SPY) | 13,0 % | −33,7 % | 7,6 % |
| Todas las empresas a partes iguales | 11,7 % | −40,1 % | 13,0 % |
| **Estrategia de ruptura (media)** | **2,4 %** | −28,8 % | 5,7 % |
| Peor / mejor de las 10 pruebas | 0,7 % / 5,1 % | −33,6 % / −24,1 % | −8,1 % / 20,2 % |

- **La estrategia no tiene ventaja**: ninguna de las 10 pruebas se acerca al índice a largo plazo.
- **Un solo año no demuestra nada**: con las mismas reglas, el último año va del −8 % al +20 % solo por el orden de compra.
- **Queda algo de sesgo**: Yahoo no tiene precios de 119 de las 746 empresas. Se cubre el 77 % del índice en 2015 y más del 90 % desde 2021.

También se probó, ajustando solo con datos hasta diciembre de 2025, a quitar el objetivo, mantener 40 sesiones y priorizar las acciones más fuertes. Mejoraba mucho el pasado (17–19 % anual con las 50 de hoy), pero en el último año, reservado como examen, perdió un 3,7 %. Se descartó.

### Experimento: rotación por momentum

Cada mes, las 20 empresas del S&P 500 que más han subido en 12 meses (sin contar el último), a partes iguales. Las reglas se subieron al repositorio **antes** de ejecutar la prueba. El agente no usa esta estrategia.

| 2015 – 2026 | Rentabilidad anual | Peor caída | Sharpe | Último año |
|---|---|---|---|---|
| S&P 500 (SPY) | **13,0 %** | **−33,7 %** | **0,78** | 7,6 % |
| Todas las empresas a partes iguales | 11,7 % | −40,1 % | 0,70 | 13,0 % |
| 20 empresas al azar (media de 20 pruebas) | 7,2 % | −41,9 % | 0,46 | 7,5 % |
| **Momentum (media de 7 días de revisión)** | 11,3 % | −45,7 % | 0,51 | 19,7 % |

- **Hay algo de señal**: gana unos 4 puntos al año a elegir al azar con los mismos costes.
- **No basta para batir al índice**: gana menos y con más riesgo (el Sharpe mide la rentabilidad por unidad de riesgo).
- **Depende de la época**: 6,7 % anual en la primera mitad y 16,1 % en la segunda.
- **El último año no es una prueba**: va del 9 % al 30 % según el día del mes en que se revisa.
- La variante de 6 meses dio un 15,3 % anual, pero también con peor Sharpe (0,67) que el índice. Elegirla ahora, después de ver los resultados, sería ajustar al pasado.

### Momentum por acción (lo que usa el agente)

El agente no puede copiar el experimento anterior, que cambia toda la cartera cada mes. Usa una versión que mira cada acción por separado: compra el primer día del mes si ha subido un 20 % o más en 12 meses y está sobre su media de 200 sesiones; stop a 3 ATR, objetivo a 6 y 42 sesiones como máximo. Las reglas se subieron al repositorio antes de probarlas.

| 2015 – 2026 | Rentabilidad anual | Peor caída | Último año |
|---|---|---|---|
| S&P 500 (SPY) | 13,0 % | −33,7 % | 7,6 % |
| **Momentum por acción (media de 10 pruebas)** | **2,8 %** | −25,9 % | −0,8 % |
| Peor / mejor de las 10 pruebas | 0,8 % / 5,4 % | −38,6 % / −17,5 % | −13,3 % / 10,4 % |

**No tiene ventaja.** Rinde casi lo mismo que la de ruptura.

### Estudio de los fallos de corto plazo

¿Qué distingue a las señales que ganan de las que pierden? Se miran **todas** las señales de 2015 a 2022, sin límite de huecos en la cartera. Los datos de 2023 en adelante no se usan: quedan para comprobar una sola vez la regla que saliera de aquí. El criterio se subió al repositorio antes de ejecutarlo.

| Por operación, con comisiones | Ruptura | Momentum |
|---|---|---|
| Operaciones | 11.596 | 8.182 |
| Acierto | 45,2 % | 44,6 % |
| Acierto necesario para no perder | 46,6 % | 42,3 % |
| Ganancia media | −0,13 % | 0,36 % |
| **S&P 500 en los mismos días** (sin comisiones) | **0,35 %** | **0,90 %** |

Se comparó el tercio alto con el bajo de nueve condiciones: tendencia y volatilidad del mercado, número de señales del día, volumen relativo, RSI, ATR, distancia a la media de 200, subida en 12 meses y salto en la apertura. **Ninguna de las 18 comparaciones pasa el criterio** (|t| ≥ 3 y mismo signo en 2015-2018 y 2019-2022). La mayor se queda en |t| = 1,7, y casi todas cambian de signo entre las dos mitades.

- **El resultado depende sobre todo del mercado**: los años malos de las dos estrategias son los años malos o planos de la bolsa.
- **El problema no son solo las comisiones**: cuestan alrededor de un 0,3 % por operación y, aun sin ellas, las dos quedan por debajo del índice.
- **Límite del estudio**: solo puede ver diferencias grandes. En las condiciones de mercado, una mejora de menos de un punto y medio por operación pasaría desapercibida. Tampoco mira combinaciones de condiciones.
- El filtro habitual (no comprar con el S&P 500 bajo su media de 200) no se ha probado como tal; aquí solo se ha comparado por tercios la distancia a esa media.

### Invertir el dinero parado

El agente usa la variante con tope del 30 % que está al final de este apartado. En la prueba se deja un 10 % en efectivo y el resto del dinero que no está en acciones va a un fondo. Si una compra lo necesita, se vende la parte justa. Se probó también pasar a renta fija, o no comprar acciones, cuando el S&P 500 cierra el mes bajo su media de 200 sesiones. Reglas y criterio, en `backtest/run_cash_fund.py`, subidos antes de ejecutarlo.

Rentabilidad anual y peor caída (media de 6 órdenes de compra al azar, con comisiones):

| | Ruptura 2015-22 | Ruptura 2023-26 | Momentum 2015-22 | Momentum 2023-26 |
|---|---|---|---|---|
| Efectivo parado | −0,7 % / −31 % | 7,7 % / −19 % | 1,7 % / −21 % | 3,0 % / −16 % |
| **Fondo S&P 500 siempre** | 0,2 % / −35 % | 8,9 % / −20 % | 4,0 % / −30 % | 7,9 % / −19 % |
| S&P 500, y letras en mercado bajista | −0,9 % / −32 % | 7,2 % / −20 % | 1,4 % / −25 % | 3,7 % / −20 % |
| S&P 500, y bonos a 7-10 años en bajista | −0,8 % / −32 % | 6,9 % / −20 % | 1,9 % / −26 % | 3,8 % / −21 % |
| Efectivo, sin comprar en bajista | −1,2 % / −33 % | 1,4 % / −18 % | 0,2 % / −22 % | 2,4 % / −14 % |
| Solo el fondo S&P 500, sin acciones | 9,2 % / −31 % | 17,5 % / −17 % | 9,2 % / −31 % | 17,5 % / −17 % |
| Solo el fondo, con letras en bajista | 3,8 % / −21 % | 9,6 % / −11 % | 3,8 % / −21 % | 9,6 % / −11 % |
| S&P 500 (SPY) | 10,1 % / −34 % | 19,3 % / −19 % | 10,1 % / −34 % | 19,3 % / −19 % |

La decisión se tomó con 2015-2022; 2023-2026 se miró una sola vez, después.

- **Fondo S&P 500**: cumple el criterio con momentum. Con ruptura no, porque empeora la primera mitad de 2015-2022, aunque gana más en los dos periodos completos. A cambio, las caídas son algo mayores.
- **Renta fija en mercado bajista**: no cumple. Con el fondo solo, las caídas son claramente menores, pero cuesta más de la mitad de la rentabilidad: la señal llega tarde, se vende después de la caída y se vuelve a comprar después de la subida.
- **No comprar acciones en mercado bajista**: no cumple.
- **Lo que más pesa son las acciones elegidas**: ocupan entre el 59 % y el 82 % del dinero, así que el fondo solo actúa sobre el resto. Cuanto más dinero mueven las estrategias de corto plazo, más se aleja el resultado del índice.

**Con un tope para las estrategias.** Las estrategias trabajan solo con el 30 % del dinero (hasta 10 posiciones de un 3 %) y el resto va al S&P 500. El 30 % se eligió antes de ver el resultado (`--share 30`):

| | Ruptura 2015-22 | Ruptura 2023-26 | Momentum 2015-22 | Momentum 2023-26 |
|---|---|---|---|---|
| **Tope del 30 %, resto al S&P 500** | 6,6 % / −31 % | 14,7 % / −15 % | 7,8 % / −30 % | 15,2 % / −17 % |
| Lo mismo con 100.000 $ en vez de 10.000 $ | 6,2 % / −31 % | 14,5 % / −15 % | 7,5 % / −30 % | 14,2 % / −17 % |

Mejora mucho y sigue por debajo del índice. **No es que las estrategias acierten más**: es que mueven menos dinero. Estos periodos ya se habían mirado, así que no sirven para buscar el mejor porcentaje.

No se ha simulado el tiempo que tarda en estar disponible el dinero de una venta, ni los impuestos de vender el fondo con ganancias.

### Estrategia de largo plazo (v2)

Cada 21 sesiones se revisan las empresas del S&P 500 con sus resultados presentados a la SEC y se mantienen hasta 20:

- **Compra** si los ingresos crecen, el margen no empeora, el PER es 40 o menos y el precio está por encima de su media de 200 sesiones. Entre las que cumplen, elige las que combinan más crecimiento y mejor precio.
- **Vende** si los ingresos caen, deja de ganar dinero, el margen se hunde o el PER pasa de 60. Que baje el precio no basta.

Solo se usan resultados **ya presentados** en cada fecha. Las reglas se subieron al repositorio antes de ejecutar la prueba.

| 2015 – 2026 | Rentabilidad anual | Peor caída | Sharpe | Último año |
|---|---|---|---|---|
| S&P 500 (SPY) | **13,0 %** | **−33,7 %** | **0,78** | 7,6 % |
| Todas las empresas a partes iguales | 11,8 % | −39,8 % | 0,71 | 13,2 % |
| 20 empresas al azar (media de 20 pruebas) | 12,0 % | −38,7 % | 0,71 | 14,0 % |
| **Largo plazo (media de 7 días de revisión)** | 11,9 % | −40,3 % | 0,67 | 12,5 % |

- **No tiene ventaja**: rinde lo mismo que elegir al azar y menos que el índice, con más caída.
- **Depende de la época**: 8,1 % anual en la primera mitad y 15,8 % en la segunda.
- Las cinco variantes probadas van del 8,8 % al 13,3 % anual. Solo la de 10 posiciones iguala al índice, y con peor Sharpe (0,70). Elegirla ahora sería ajustar al pasado.
- **Faltan datos**: se cubre el 66 % del índice en 2015 y más del 90 % desde 2023. Faltan sobre todo empresas que ya no cotizan. Las comparaciones con las mismas empresas (partes iguales y al azar) son más justas que la del índice.
- El azar da aquí más que en la prueba de momentum porque mantiene las empresas elegidas en vez de cambiarlas todas cada mes, y porque parte de otro grupo de empresas.

**Límite por sector.** Al ver que hoy compraría 6 petroleras de 20 empresas, se añadió un máximo de 5 por sector. La regla se subió al repositorio antes de probarla. La tabla de arriba es la de la primera prueba, sin límite.

| 2015 – 2026, media de 7 días de revisión | Rentabilidad anual | Peor caída | Sharpe |
|---|---|---|---|
| Sin límite | 11,9 % | −40,3 % | 0,67 |
| **Máximo 5 por sector** (lo que usa el agente) | 11,5 % | −40,3 % | 0,65 |

- **No ha reducido la peor caída**, y la diferencia de rentabilidad es tan pequeña que puede ser azar. Se mantiene por prudencia: evita depender de un solo sector, no mejora el resultado.
- El sector solo se conoce para las empresas que siguen hoy en el índice. En los primeros años de la prueba, el límite no afecta a una de cada tres.
- Con el límite, la variante de 10 posiciones da un 14,9 % anual, más que el índice, pero con un solo día de revisión y peor Sharpe (0,76). No se adopta por lo mismo que antes.

Todos los resultados son antes de impuestos, que penalizan más a las estrategias que venden a menudo.

## Limitaciones conocidas

- **Noticias**: solo titulares de Yahoo y una lista de palabras de alerta. Faltan las presentaciones oficiales (SEC 8-K).
- **Ventas**: stop, objetivo y plazo máximo. Faltan el *trailing stop* y el deterioro técnico; habría que probarlos antes en el backtest.
- **Vigilancia cada 5 minutos**: entre dos miradas, el precio puede atravesar el stop y la venta se hace al precio que haya.
- **Ventas parciales**: solo en los cambios de reparto; el resto de ventas cierran la posición entera.
- **Largo plazo con poco dinero**: se compran acciones enteras, así que las que cuesten más del 5 % de su parte se descartan.
- **Lista del S&P 500 fija**: sale de una versión concreta de los datos. Para incluir los cambios del índice hay que actualizar `DATA_VERSION` en `data/universe.py`.
- **Revisión mensual**: no se adelanta cuando una empresa presenta resultados.
- **Cuenta en dólares**: los euros se calculan al vender con el cambio de cada día.
