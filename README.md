# Broker

> Agente bursátil **autónomo**: vigila el mercado 24/7, analiza oportunidades de compra y venta con su propia lógica, gestiona el riesgo, opera en simulado y registra cada decisión y su resultado. **Toda la inteligencia está implementada en el propio agente**: no depende de que yo intervenga en cada operación.

**Estado:** 🟢 En desarrollo · **v1 (corto plazo)** · **Inicio:** diciembre 2026 · **Plataforma:** ☁️ Servidor en la nube (24/7) + 📱 avisos al móvil + 🖥️ panel de control (v3)

> ⚠️ **Aviso**: proyecto personal y educativo. No es asesoramiento financiero. Invertir conlleva riesgo, incluida la pérdida total del capital. Uso exclusivamente propio: ofrecerlo a terceros (recomendaciones personalizadas o gestión del dinero de otros) es una actividad regulada (CNMV / MiFID II).

---

## 📌 Qué es y por qué

Un agente que **se encarga de todo él solo**:

| Fase | Qué hace el agente |
|---|---|
| **Vigilar** | Recoge precios, noticias y resultados de empresas de forma continua |
| **Detectar** | Aplica las reglas de cada estrategia y encuentra oportunidades de compra (lista de seguimiento) y de venta (activos en cartera) |
| **Analizar** | Valida cada oportunidad: noticias, contexto, simulación de resultados posibles, relación beneficio/riesgo |
| **Decidir** | Calcula cuánto invertir según el capital de la estrategia y el perfil de riesgo, y pasa el filtro del gestor de riesgo |
| **Ejecutar** | Opera con un **broker simulado** propio (desde la v3, también en la **cuenta demo de eToro**) |
| **Registrar** | Guarda cada decisión, la operación y su ganancia o pérdida en el diario |

**Yo no intervengo en las decisiones del día a día**: el agente decide y opera solo. Recibo avisos informativos ("he comprado X", "he cerrado Y con +4 %") y tengo un **botón de parada** de emergencia. Lo que sí decido yo es **cuánto capital va a cada estrategia** y sus parámetros; desde la v3, con un **panel de control** gráfico.

El objetivo del proyecto es un **reto técnico**: construir un agente autónomo de este tipo y medir con datos cómo funciona.

### Desarrollo por versiones
1. **v1 · Corto plazo**: el agente completo con una estrategia de corto plazo → se **lanza** en el servidor (broker simulado) y se prueba.
2. **v2 · Largo plazo**: se añade la estrategia de largo plazo sobre la misma base, con el **reparto variable del capital** entre las dos → se lanza y se prueba.
3. **v3 · Panel de control**: con toda la lógica funcionando y desplegada, una interfaz gráfica para cambiar estrategias y reparto, y ver inversiones y rentabilidad.

Cada versión se **lanza al terminarla** para comprobar que funciona en real (sin dinero real), detectar errores y mejorar su rendimiento antes de pasar a la siguiente (ver *Ciclo de lanzamiento*).

---

## 🏗️ Arquitectura

```
                     SERVIDOR EN LA NUBE (24/7)
┌──────────────────────────────────────────────────────────────┐
│ 1. Recolector de datos ── precios, noticias, resultados      │
│            │                                                 │
│ 2. Estrategias ────────── corto plazo (v1) · largo plazo (v2)│
│            │              oportunidades de compra y de venta │
│ 3. Motor de análisis ─── noticias + simulación + puntuación  │
│            │                                                 │
│ 4. Gestor de capital ─── reparto % entre estrategias (v2)    │
│            │             + tamaño de posición                │
│ 5. Gestor de riesgo ──── PASS / BLOCK (nadie se lo salta)    │
│            │                                                 │
│ 6. Conector broker ───── simulado (v1) · eToro demo (v3)     │
│            │                                                 │
│ 7. Diario ────────────── decisiones, operaciones, resultados │
│            │                                                 │
│ 8. API ───────────────── consulta y configuración (v3)       │
└──────┬─────────────────────────────────────┬─────────────────┘
       │ avisos + resumen diario             │ HTTPS + login
       ▼                                     ▼
 📱 Telegram ── 🛑 parada            🖥️ Panel de control (v3)
```

### Componentes
1. **Recolector de datos**: precios diarios e intradía, noticias, presentaciones oficiales y resultados de las empresas.
2. **Estrategias (motor de señales)**: cada estrategia es un módulo con una **interfaz común** (qué datos necesita, cómo detecta compras, cómo detecta ventas, sus parámetros). Así se pueden añadir estrategias nuevas y cambiarlas desde el panel sin tocar el resto. Cada una revisa **dos listas**: activos que no tengo (compra) y activos que tengo (venta).
3. **Motor de análisis**: puntúa cada oportunidad combinando:
   - noticias recientes y eventos próximos (p. ej. presentación de resultados);
   - **simulación de resultados** (Monte Carlo sobre el histórico del activo) y repetición de la misma regla en el pasado → probabilidad de llegar al objetivo antes que al stop;
   - relación beneficio/riesgo y liquidez.
   Solo las oportunidades que superan un umbral pasan al siguiente paso. La misma puntuación se recalcula para las posiciones abiertas (sirve para decidir qué vender en un cambio de reparto).
4. **Gestor de capital**:
   - **Reparto entre estrategias** (v2): reparte el capital según el porcentaje fijado y mueve el dinero de forma gradual cuando cambia (ver *Reparto del capital*).
   - **Tamaño de posición**: cuántas acciones comprar según el capital de la estrategia y la pérdida máxima por operación del perfil.
5. **Gestor de riesgo**: comprueba cada orden contra los límites (pérdida máxima por operación y diaria, número de operaciones, exposición total, concentración, sin apalancamiento salvo que el perfil lo permita). Devuelve **PASS o BLOCK con el motivo**. También las ventas por cambio de reparto pasan por él.
6. **Conector de broker**: interfaz común con implementaciones intercambiables. Primero un **broker simulado** propio, que registra las operaciones con los precios de mercado y aplica comisiones y deslizamiento estimados; en la v3, la **cuenta demo de eToro**.
7. **Diario**: registra cada señal, cada análisis, cada decisión (ejecutada o descartada), cada operación con su resultado y cada cambio de configuración.
8. **Notificador**: bot de Telegram informativo, con resumen diario y botón de parada.
9. **API** (v3): expone el diario, la cartera y la configuración al panel de control.
10. **Panel de control** (v3): ver *Panel de control*.

Todo es **código determinista y testeable**: con los mismos datos y la misma configuración, el agente toma siempre la misma decisión.

---

## 🧭 Estrategias: corto y largo plazo

Las dos estrategias comparten todo lo demás (análisis, gestor de capital, riesgo, broker y diario). Lo que cambia es **qué datos miran y qué reglas aplican**.

| | ⚡ Corto plazo (v1) | 🌳 Largo plazo (v2) |
|---|---|---|
| **Horizonte** | Días a pocas semanas | Meses a años |
| **Datos** | Precios diarios (intradía opcional), volumen, noticias | Resultados trimestrales y anuales (SEC), valoración, precios semanales y mensuales |
| **Señales de compra** | Rupturas de máximos, medias móviles, RSI, momentum, volumen | Crecimiento de ingresos y márgenes, valoración razonable (PER, rentabilidad sobre beneficios), tendencia de fondo |
| **Señales de venta** | Stop-loss ajustado, objetivo de beneficio, *trailing stop*, deterioro técnico | Tesis invalidada (empeoran los resultados), valoración excesiva, rebalanceo, stop amplio |
| **Revisión** | Varias veces al día en horario de mercado | Diaria o semanal, y tras cada presentación de resultados |

- Cada posición guarda **qué estrategia la abrió** y su tesis, para aplicarle las señales de venta adecuadas.
- Las dos se comparan siempre con comprar y mantener el **S&P 500**.

### Señales de venta (comunes)
- **Stop-loss** alcanzado (límite de pérdida).
- **Objetivo de beneficio** alcanzado, o **stop dinámico** (*trailing stop*) que protege lo ganado.
- **Deterioro**: técnico (cambio de tendencia, ruptura de soportes) o de resultados (largo plazo).
- **Tesis invalidada**: el motivo por el que se compró ya no se cumple.
- **Concentración excesiva**: un activo pesa demasiado en la cartera → rebalanceo.
- **Cambio de reparto**: la estrategia pierde porcentaje y hace falta liberar dinero (ver abajo).

---

## 💰 Reparto del capital entre estrategias (v2)

Al fijar un porcentaje, el agente reparte **el capital total que hay en ese momento** (efectivo + valor actual de las posiciones) entre las dos estrategias. Cada estrategia solo invierte dentro de su parte.

**Ejemplo**: con 10.000 € y un reparto 30/70 → 3.000 € para corto plazo y 7.000 € para largo plazo.

### Después del reparto, cada parte evoluciona sola
El porcentaje **solo se aplica en el momento en que se cambia**. Después, cada estrategia se queda con lo que gane o pierda: si corto plazo va bien y largo plazo pierde, el reparto real puede pasar a 36/64 y **el agente no lo corrige**. Solo se vuelve a repartir cuando se fija un porcentaje nuevo.

### Qué hace el agente al cambiar el reparto (de forma gradual)
**Ejemplo**: el capital total es 10.000 € y se cambia a 35/65 → el objetivo es 3.500 € / 6.500 €. Si en ese momento corto plazo tiene 3.000 €, hay que pasarle **500 €** desde largo plazo. Esa cantidad se fija en el momento del cambio.

1. **Efectivo libre primero**: si la estrategia que baja tiene efectivo sin invertir, se transfiere al momento.
2. **Transición gradual**: lo que falte se va liberando **poco a poco** durante un plazo de transición (configurable, p. ej. 2 semanas):
   - el dinero de las posiciones que se cierran solas por sus propias señales (objetivo, stop…) pasa a la otra estrategia hasta completar la cantidad;
   - mientras tanto, la estrategia que baja **no abre posiciones nuevas** con el dinero que tiene que ceder.
3. **Al acabar el plazo**, si todavía falta dinero, el agente vende lo que quede eligiendo **las posiciones más convenientes de vender**:
   - primero las de **peor puntuación actual** del análisis (las que menos potencial le ve ahora);
   - a igualdad, las que menos coste tengan (comisiones, ganancias que tributarían, ventas pequeñas que no compensan);
   - se permiten **ventas parciales** para no vender de más.
4. Cada venta pasa por el **gestor de riesgo** y queda en el diario con el motivo *"cambio de reparto"*, el reparto anterior y el nuevo.
5. La estrategia que recibe el dinero lo invierte cuando encuentra oportunidades que superan el análisis (no compra por compra).
6. Si el porcentaje vuelve a cambiar durante una transición, la transición anterior se cancela y se calcula una nueva a partir del capital de ese momento.

Mientras no exista el panel (v3), el reparto se configura en un archivo de configuración del agente.

---

## 📒 Diario de decisiones y operaciones

### Decisiones del agente
Cada oportunidad analizada queda registrada, **se ejecute o no**:

| Campo | Ejemplo |
|---|---|
| Oportunidad | #123, compra de X |
| Estrategia | Corto plazo |
| Decisión | ✅ Ejecutar / ❌ Descartar (con el motivo: análisis, riesgo…) |
| Puntuación del análisis | 7,4 / 10 |
| Razonamiento | Señal activada, simulación, noticias, beneficio/riesgo |
| Precio en ese momento | 142,30 $ |
| Objetivo y stop | 155 $ / 135 $ |

Un proceso automático evalúa después **todas** las decisiones (también las descartadas) a 1 día, 1 semana, 1 mes y 3 meses (y a 6 y 12 meses en largo plazo), para medir si el motor de análisis acierta y si descartar fue buena idea. Se compara siempre con haber comprado el índice (S&P 500).

### Operaciones y ganancia / pérdida

| Campo | Ejemplo |
|---|---|
| Activo | NVDA |
| Estrategia | Corto plazo |
| Tipo | Simulada / demo de eToro / real / descartada (simulada para compararla) |
| Fecha y precio de **entrada** | 2027-03-02 · 142,30 $ |
| **Cantidad** comprada | 7 acciones |
| Fecha y precio de **salida** | 2027-04-15 · 158,10 $ |
| **Cantidad** vendida | 7 acciones (o parcial) |
| Motivo de la venta | Objetivo alcanzado / stop / cambio de reparto… |
| Comisiones y otros costes | 1,20 $ |
| Tipo de cambio USD/EUR en entrada y salida | 1,08 / 1,10 |
| **Ganancia / pérdida** | +109,40 $ (+11,0 %) · en € |
| Tiempo en cartera | 44 días |

- **Ganancia o pérdida** = (precio de salida − precio de entrada) × cantidad − comisiones, en valor absoluto y en %, en la divisa del activo y **en euros**.
- **Ventas parciales** con criterio **FIFO** (el que se usa en la renta en España).
- **Posiciones abiertas**: ganancia o pérdida **no realizada** al precio actual.
- **Decisiones descartadas**: se simulan con un importe nominal fijo (p. ej. 1.000 €) para poder compararlas.
- **Resúmenes** por estrategia, activo, mes y año; operaciones ganadoras frente a perdedoras; rentabilidad media; comparación con el índice. El resumen anual sirve de base para la declaración de la renta.

### Cambios de configuración
Cada cambio de estrategia, de parámetros o de reparto queda registrado (cuándo, qué se cambió, valor anterior y nuevo, y en los repartos el capital de cada parte en ese momento), para poder relacionar cada resultado con la configuración que había.

---

## 🎚️ Perfiles de riesgo

| Límite | Conservador | Moderado | Agresivo |
|---|---|---|---|
| Tamaño máximo por operación | Bajo | Medio | Alto |
| Stop-loss obligatorio | Sí, ajustado | Sí | Sí, más amplio |
| Exposición total máxima | Baja | Media | Alta |
| Apalancamiento | No | No | Opcional, con límite |
| Pérdida máxima diaria / semanal | Baja | Media | Alta |
| Umbral mínimo de puntuación del análisis | Alto | Medio | Bajo |

- **Todos los perfiles** tienen topes duros y **botón de parada**. Si se alcanza la pérdida máxima diaria o semanal, el agente se detiene solo hasta el siguiente periodo.
- El perfil agresivo implica aceptar de forma explícita que se puede perder todo el capital invertido.

---

## 🖥️ Panel de control (v3)

Interfaz gráfica con **controles** para configurar el agente y ver su estado.

### Controles
- **Reparto del capital**: control para fijar el % de corto y largo plazo (siempre suman 100 %). Antes de aplicar, muestra cuánto dinero se mueve, cuánto hay en efectivo libre y cuánto habrá que liberar durante la transición.
- **Estrategia**: activar o pausar cada estrategia y ajustar sus parámetros (indicadores, umbrales, perfil de riesgo, plazo de transición del reparto).
- Pausar, reanudar y **botón de parada**.
- Los cambios se aplican a las **decisiones nuevas** (no reescriben el pasado) y quedan en el diario.
- Los **topes duros del gestor de riesgo no se pueden desactivar** desde el panel.

### Vista rápida
- **Inversiones actuales**: posiciones abiertas por estrategia, peso en la cartera y ganancia o pérdida no realizada.
- **Reparto**: capital actual de cada estrategia, último reparto fijado y, si hay una transición en curso, cuánto falta por mover.
- **Remuneración obtenida**: operaciones cerradas con su ganancia o pérdida, total acumulado en € y por estrategia, mes y año.
- **Comparación con el S&P 500** en una gráfica de evolución.
- **Últimas decisiones** del agente y su motivo (también las descartadas).
- **Estado del agente**: funcionando / pausado / parado, último ciclo, errores.

### Acceso
- Solo para uso propio: **login** y HTTPS.

---

## 🧩 Referencia

Parte del diseño se inspira en [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) (MIT), reescrito y adaptado a este proyecto:

| Módulo de referencia | Uso en Broker | Versión |
|---|---|---|
| `trader-scanner` (modo diario) | Escáner y reglas sobre cierres diarios (máximos de 20 días, media de 20, RSI, *bull flag*) | v1 |
| `trader-budget` | Cálculo del tamaño de posición según la pérdida máxima | v1 |
| `trader-risk` | Estructura PASS/BLOCK con motivo y huella de cada orden | v1 |
| `trader-exit` | Plan de stop y objetivo antes de entrar | v1 |
| `trader-timemachine` | Simulación Monte Carlo + repetición histórica de la regla | v1 |
| `trader-broker` | Registro de órdenes y ejecuciones como base del diario | v1 |
| `trader-news` | Noticias y presentaciones oficiales (SEC 8-K) | v1 |
| `trader-analyst` | Datos de resultados de las empresas (SEC) | v2 |

---

## 🚀 Ciclo de lanzamiento

Cada versión sigue el mismo ciclo antes de dar paso a la siguiente:

1. **Backtest**: la estrategia se prueba con datos históricos frente al S&P 500.
2. **Lanzamiento**: se despliega en el servidor operando sin dinero real (broker simulado y, desde la v3, cuenta demo de eToro), con su *tag* y *release* en GitHub.
3. **Periodo de prueba**: el agente funciona solo durante unas semanas; se vigilan errores, caídas y resultados.
4. **Correcciones y mejora**: se arreglan errores y se ajustan parámetros para mejorar el rendimiento (cada ajuste, en una versión menor: v1.1, v1.2…).
5. **Cierre**: cuando funciona de forma estable, se pasa a la siguiente versión. Las versiones anteriores **siguen funcionando** en el servidor.

Las actualizaciones se despliegan **sin perder el diario** (copias de seguridad antes de cada despliegue y migraciones de la base de datos).

---

## 🗺️ Hoja de ruta

### v1 · ⚡ Corto plazo — 🟡 En curso
| Hito | Contenido |
|---|---|
| v1.0-a | Recolector de datos + estrategia de corto plazo + **backtester**: ¿tiene valor frente al S&P 500? |
| v1.0-b | Motor de análisis + tamaño de posición + gestor de riesgo + **diario** con evaluación automática, en modo "solo registrar" |
| v1.0-c | **Broker simulado**: opera solo, vigilancia de compra y venta, avisos por Telegram y botón de parada |
| 🚀 Lanzamiento | Despliegue en la nube, periodo de prueba, correcciones y mejoras (v1.x) |

### v2 · 🌳 Largo plazo — ⬜ Pendiente
| Hito | Contenido |
|---|---|
| v2.0-a | Datos de resultados de empresas + estrategia de largo plazo + backtest frente al S&P 500 |
| v2.0-b | Señales de venta de largo plazo y rebalanceo dentro de la estrategia |
| v2.0-c | **Reparto variable del capital** entre las dos estrategias (porcentaje aplicado al capital del momento + transición gradual con ventas de las posiciones más convenientes) |
| 🚀 Lanzamiento | Despliegue junto a la v1, periodo de prueba, correcciones y mejoras (v2.x) |

### v3 · 🖥️ Panel de control — ⬜ Pendiente
| Hito | Contenido |
|---|---|
| v3.0-a | API del agente (consulta + configuración) con login |
| v3.0-b | Vista rápida: inversiones actuales, reparto y transiciones, remuneración obtenida, comparación con el índice, últimas decisiones |
| v3.0-c | Controles: reparto del capital, estrategias y parámetros, registrados en el diario |
| v3.0-d | Conector de la **cuenta demo de eToro**, intercambiable con el broker simulado |
| 🚀 Lanzamiento | Despliegue en el servidor, uso real y mejoras (v3.x) |

### Después
| Fase | Contenido | Dinero real | Estado |
|---|---|---|---|
| Extra | Servidor MCP de solo lectura para consultar el diario desde un chat | ❌ | ⚪ Opcional |
| v4 | Dinero real con una cantidad pequeña, solo si en la cuenta demo bate de forma sostenida al S&P 500 | ✅ | ⏸️ En standby |

---

## 🧰 Stack tecnológico

- **Lenguaje**: Python 3.12+, con `uv` para entorno y dependencias.
- **Datos y análisis**: pandas, numpy y una librería de indicadores técnicos.
- **Precios**: Yahoo Finance (`yfinance`), detrás de una interfaz común para poder cambiar de fuente.
- **Datos de resultados** (v2): SEC EDGAR (datos públicos de los informes trimestrales y anuales).
- **Backtesting y simulación**: por decidir (backtesting.py, vectorbt… o propio).
- **Broker**: simulado propio (v1); API pública de eToro, cuenta demo (v3).
- **Avisos**: bot de Telegram.
- **Base de datos**: SQLite para empezar y PostgreSQL más adelante.
- **Programación de tareas**: planificador dentro del agente (p. ej. APScheduler) o servicio del sistema (systemd).
- **API** (v3): FastAPI.
- **Panel** (v3): React + TypeScript.
- **MCP (opcional)**: SDK oficial de MCP para Python, solo lectura.
- **Calidad**: pytest, ruff (linter y formateador), mypy (tipos) y GitHub Actions (CI).

### Estructura del repo
```
Broker/
├── src/broker/
│   ├── data/          # Recolector de datos
│   ├── signals/       # Indicadores técnicos y fundamentales comunes
│   ├── strategies/    # Interfaz común de estrategia
│   │   ├── short_term/   # Corto plazo (v1)
│   │   └── long_term/    # Largo plazo (v2)
│   ├── analysis/      # Motor de análisis: noticias, simulación, puntuación
│   ├── capital/       # Reparto entre estrategias y transiciones (v2) + tamaño de posición
│   ├── risk/          # Gestor de riesgo y perfiles
│   ├── portfolio/     # Posiciones actuales y vigilancia de venta
│   ├── journal/       # Diario de decisiones, operaciones y cambios + evaluador
│   ├── brokers/       # Interfaz común + conectores (simulado, eToro)
│   ├── notifier/      # Bot de Telegram (informativo + botón de parada)
│   ├── scheduler/     # Ciclo de ejecución 24/7
│   ├── api/           # API para el panel de control (v3)
│   └── mcp_server/    # Servidor MCP opcional (solo lectura)
├── web/               # Panel de control (v3)
├── backtest/          # Scripts y resultados de backtesting
├── deploy/            # Configuración del servidor en la nube
├── tests/
└── docs/
```

---

## 🔐 Seguridad

- Claves de API **solo en variables de entorno** (`.env`, nunca en el repo).
- Claves del broker con los **permisos mínimos** y siempre en la cuenta demo hasta la v4.
- El gestor de riesgo es obligatorio para cualquier orden (también las ventas por cambio de reparto) y sus topes duros no se pueden desactivar desde fuera del código (tampoco desde el panel).
- Botón de parada y parada automática al alcanzar la pérdida máxima.
- Panel con login, solo HTTPS y acceso restringido.
- Todo lo que llega de fuera (noticias, datos) se trata como **no fiable**.
- Registro de todas las acciones y cambios de configuración en el diario.

---

## 🧾 Fiscalidad

En España, cada venta con ganancia o pérdida se declara en el IRPF, también las que haga el agente por un cambio de reparto. El diario guarda lo necesario (fechas, precios, comisiones y tipo de cambio) para generar un resumen anual de operaciones.
