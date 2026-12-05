# Broker

> Agente bursátil **autónomo**: vigila el mercado 24/7, analiza oportunidades de compra y venta con su propia lógica, gestiona el riesgo, opera en simulado y registra cada decisión y su resultado. **Toda la inteligencia está implementada en el propio agente**: no depende de Claude ni de que yo intervenga en cada operación.

> [!IMPORTANT]
> # 📌 REFERENCIA: DAY-TRADER-SKILL
> Estudiar y **adaptar** (no instalar ni copiar tal cual) las ideas y módulos útiles de [github.com/Jakeschincariol/day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) (licencia MIT). Ver la sección *Base de referencia*.
>
> - [ ] Leídos y entendidos los módulos que se van a reutilizar
> - [ ] Aviso de copyright del autor añadido si se reutiliza algún fragmento literal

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
| **Ejecutar** | Opera en la **cuenta demo** del broker |
| **Registrar** | Guarda cada decisión, la operación y su ganancia o pérdida en el diario |

**Yo no intervengo en las decisiones del día a día**: el agente decide y opera solo. Recibo avisos informativos ("he comprado X", "he cerrado Y con +4 %") y tengo un **botón de parada** de emergencia. Lo que sí decido yo es **cuánto capital va a cada estrategia** y sus parámetros; desde la v3, con un **panel de control** gráfico.

El objetivo del proyecto es un **reto técnico**: comprobar si soy capaz de construir un agente autónomo de este tipo y medir con datos cómo funciona.

### Desarrollo por versiones
1. **v1 · Corto plazo**: el agente completo con una estrategia de corto plazo → se **lanza** en el servidor (cuenta demo) y se prueba.
2. **v2 · Largo plazo**: se añade la estrategia de largo plazo sobre la misma base, con el **reparto variable del capital** entre las dos → se lanza y se prueba.
3. **v3 · Panel de control**: con toda la lógica funcionando y desplegada, una interfaz gráfica para cambiar estrategias y reparto, y ver inversiones y rentabilidad.

Cada versión se **lanza al terminarla** para comprobar que funciona en real (en demo), detectar errores y mejorar su rendimiento antes de pasar a la siguiente (ver *Ciclo de lanzamiento*).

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
│ 6. Conector broker ───── eToro demo (Alpaca como alternativa)│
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
3. **Motor de análisis**: sustituye al "analista humano o IA". Puntúa cada oportunidad combinando:
   - noticias recientes y eventos próximos (p. ej. presentación de resultados);
   - **simulación de resultados** (Monte Carlo sobre el histórico del activo) y repetición de la misma regla en el pasado → probabilidad de llegar al objetivo antes que al stop;
   - relación beneficio/riesgo y liquidez.
   Solo las oportunidades que superan un umbral pasan al siguiente paso. La misma puntuación se recalcula para las posiciones abiertas (sirve para decidir qué vender en un cambio de reparto).
4. **Gestor de capital**:
   - **Reparto entre estrategias** (v2): reparte el capital según el porcentaje que yo fijo y mueve el dinero de forma gradual cuando lo cambio (ver *Reparto del capital*).
   - **Tamaño de posición**: cuántas acciones comprar según el capital de la estrategia y la pérdida máxima por operación del perfil.
5. **Gestor de riesgo**: comprueba cada orden contra los límites (pérdida máxima por operación y diaria, número de operaciones, exposición total, concentración, sin apalancamiento salvo que el perfil lo permita). Devuelve **PASS o BLOCK con el motivo**. También las ventas por cambio de reparto pasan por él.
6. **Conector de broker**: interfaz común con implementaciones intercambiables. Primero la **cuenta demo de eToro**.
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
| **Referencia** | `trader-scanner`, `trader-exit`, `trader-timemachine` | `trader-analyst`, `trader-news` |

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

Cuando fijo un porcentaje, el agente reparte **el capital total que hay en ese momento** (efectivo + valor actual de las posiciones) entre las dos estrategias. Cada estrategia solo invierte dentro de su parte.

**Ejemplo**: con 10.000 € y un reparto 30/70 → 3.000 € para corto plazo y 7.000 € para largo plazo.

### Después del reparto, cada parte evoluciona sola
El porcentaje **solo se aplica en el momento en que lo cambio**. Después, cada estrategia se queda con lo que gane o pierda: si corto plazo va bien y largo plazo pierde, el reparto real puede pasar a 36/64 y **el agente no lo corrige**. Solo se vuelve a repartir cuando yo fijo un porcentaje nuevo.

### Qué hace el agente al cambiar el reparto (de forma gradual)
**Ejemplo**: el capital total es 10.000 € y cambio a 35/65 → el objetivo es 3.500 € / 6.500 €. Si en ese momento corto plazo tiene 3.000 €, hay que pasarle **500 €** desde largo plazo. Esa cantidad se fija en el momento del cambio.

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
6. Si cambio el porcentaje otra vez durante una transición, la transición anterior se cancela y se calcula una nueva a partir del capital de ese momento.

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
| Tipo | Demo / real / simulada (decisión descartada) |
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

Interfaz gráfica con **controles** (no chat). Se desarrolla **cuando toda la lógica (v1 y v2) funcione y esté desplegada** en el servidor.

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

### Acceso y stack
- Solo para mí: **login** y HTTPS.
- Stack por decidir: probablemente web con **React + TypeScript** (lo mismo que APPersonal) y una **API en Python (FastAPI)** dentro del agente.

---

## 🤖 ¿Y Claude?

**El agente no necesita a Claude para funcionar.** Toda la lógica está en el código.

De forma **opcional** (y sin coste extra, por suscripción), un servidor MCP de **solo lectura** permitiría consultarle cosas al agente desde un chat: "¿cómo va la cartera este mes?", "¿por qué descartaste la #123?". Es un extra que se plantea después de la v3, no parte del funcionamiento.

---

## 🧩 Base de referencia: day-trader-skill

[day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) (MIT) es un paquete de skills con scripts en Python que ya resuelve buena parte de la cadena. Se usa como **referencia para entender y reescribir**, adaptándolo a este proyecto:

| Módulo de referencia | Uso en Broker | Versión |
|---|---|---|
| `trader-scanner` (modo diario) | ✅ Idea del escáner y reglas sobre cierres diarios (máximos de 20 días, media de 20, RSI, *bull flag*) | v1 |
| `trader-budget` | ✅ Cálculo del tamaño de posición según la pérdida máxima | v1 |
| `trader-risk` | 🟡 Estructura PASS/BLOCK con motivo y huella de cada orden; quitar reglas solo intradía | v1 |
| `trader-exit` | 🟡 Plan de stop y objetivo antes de entrar; adaptar el tipo de stop | v1 |
| `trader-timemachine` | 🟡 Simulación Monte Carlo + repetición histórica de la regla; rehacer sobre datos diarios de años | v1 |
| `trader-broker` | 🟡 Registro de órdenes y ejecuciones como base del diario; conector propio para eToro | v1 |
| `trader-news` | ✅ Noticias y presentaciones oficiales (SEC 8-K) | v1 |
| `trader-analyst` | ✅ Datos de resultados de las empresas (SEC) | v2 |
| `trader-entry` (ruptura de apertura) | ⚪ Solo si se opera intradía | — |

Lo que **no trae** y es aportación propia: autonomía completa, estrategias intercambiables (corto y largo plazo), reparto variable del capital entre estrategias con transición gradual, conector de eToro, motor de análisis con puntuación, diario de decisiones con evaluación automática, ganancia/pérdida con FIFO y euros, perfiles de riesgo, despliegue 24/7 y panel de control.

---

## 🚀 Ciclo de lanzamiento

Cada versión sigue el mismo ciclo antes de dar paso a la siguiente:

1. **Backtest**: la estrategia se prueba con datos históricos frente al S&P 500.
2. **Lanzamiento**: se despliega en el servidor operando en la **cuenta demo**, con su *tag* y *release* en GitHub.
3. **Periodo de prueba**: el agente funciona solo durante unas semanas; se vigilan errores, caídas y resultados.
4. **Correcciones y mejora**: se arreglan errores y se ajustan parámetros para mejorar el rendimiento (cada ajuste, en una versión menor: v1.1, v1.2…).
5. **Cierre**: cuando funciona de forma estable, se pasa a la siguiente versión. Las versiones anteriores **siguen funcionando** en el servidor.

Las actualizaciones se despliegan **sin perder el diario** (copias de seguridad antes de cada despliegue y migraciones de la base de datos).

---

## ☁️ Despliegue 24/7 (independiente de casa y del portátil)

El agente es ligero (Python, poca memoria), así que basta una máquina virtual pequeña en la nube.

| Opción | Coste | Condiciones | Encaje |
|---|---|---|---|
| **Azure for Students** | Gratis | Correo de la universidad, **sin tarjeta**; 100 $ de crédito + servicios gratis 12 meses; **renovable cada año mientras sea estudiante** | ⭐ Primera opción |
| **Oracle Cloud Always Free** | Gratis para siempre | Requiere tarjeta para verificar; recursos ARM reducidos en 2026 y a veces sin capacidad disponible | Plan B a largo plazo |
| **DigitalOcean (GitHub Student Pack)** | Gratis 1 año | 200 $ de crédito; requiere tarjeta o PayPal | Alternativa |
| **AWS Free Tier** | Gratis 6 meses | Hasta 200 $ de crédito; solo cuentas nuevas. AWS Educate es formación, no créditos | Temporal |
| **Servidor de casa** | Luz | Depende del suministro y la conexión de casa | Respaldo |

> ⏸️ **En standby**: la cuenta en la nube se solicita **al acercarse el final de la v1**, que es cuando se lanza por primera vez, no antes, para no gastar crédito ni tiempo de validez.

Buenas prácticas del servidor: acceso solo por SSH con clave, cortafuegos cerrado (solo el puerto HTTPS del panel a partir de la v3), claves del broker en variables de entorno, actualizaciones automáticas, **alertas de gasto** en la cuenta de la nube y copias de seguridad del diario.

---

## 🗺️ Hoja de ruta

### v1 · ⚡ Corto plazo — ⬜ Pendiente
| Hito | Contenido |
|---|---|
| v1.0-a | Recolector de datos + estrategia de corto plazo + **backtester**: ¿tiene valor frente al S&P 500? |
| v1.0-b | Motor de análisis + tamaño de posición + gestor de riesgo + **diario** con evaluación automática, en modo "solo registrar" |
| v1.0-c | Conexión a la **cuenta demo de eToro**: opera solo, vigilancia de compra y venta, avisos por Telegram y botón de parada |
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
| 🚀 Lanzamiento | Despliegue en el servidor, uso real y mejoras (v3.x) |

### Después
| Fase | Contenido | Dinero real | Estado |
|---|---|---|---|
| Extra | Servidor MCP opcional de solo lectura | ❌ | ⚪ Opcional |
| v4 | Dinero real con una cantidad pequeña | ✅ | ⏸️ En standby |

> ⚠️ Solo tendría sentido plantear la v4 si en demo el agente bate durante bastante tiempo a "comprar el índice y no tocar nada". Si no lo bate, el proyecto sigue siendo válido: demostrarlo con datos también es un resultado.

---

## 🧰 Stack tecnológico

- **Lenguaje**: Python 3.12+, con `uv` para entorno y dependencias.
- **Datos y análisis**: pandas, numpy y una librería de indicadores técnicos.
- **Datos de resultados** (v2): SEC EDGAR (datos públicos de los informes trimestrales y anuales).
- **Backtesting y simulación**: por decidir (backtesting.py, vectorbt… o propio, inspirado en la "máquina del tiempo" de la referencia).
- **Broker**: API pública de eToro (cuenta demo); Alpaca como alternativa para simulación.
- **Avisos**: bot de Telegram.
- **Base de datos**: SQLite para empezar y PostgreSQL más adelante.
- **Programación de tareas**: planificador dentro del agente (p. ej. APScheduler) o servicio del sistema (systemd).
- **API** (v3): FastAPI.
- **Panel** (v3): por decidir; probablemente React + TypeScript.
- **MCP (opcional)**: SDK oficial de MCP para Python, solo lectura.
- **Calidad**: pytest, ruff (linter y formateador) y mypy (tipos).
- **Despliegue**: máquina virtual en la nube (Azure for Students como primera opción).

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
│   ├── brokers/       # Interfaz común + conectores (eToro, Alpaca…)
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
- Claves del broker con los **permisos mínimos** y empezando por la cuenta demo.
- El gestor de riesgo es obligatorio para cualquier orden (también las ventas por cambio de reparto) y sus topes duros no se pueden desactivar desde fuera del código (tampoco desde el panel).
- Botón de parada y parada automática al alcanzar la pérdida máxima.
- Panel con login, solo HTTPS y acceso únicamente para mí.
- Todo lo que llega de fuera (noticias, datos) se trata como **no fiable**.
- Registro de todas las acciones y cambios de configuración en el diario.

---

## 🧾 Fiscalidad (recordatorio)

En España, cada venta con ganancia o pérdida se declara en el IRPF, también las que haga el agente por un cambio de reparto. El diario guarda lo necesario (fechas, precios, comisiones y tipo de cambio) para generar un resumen anual de operaciones.

---

## ✅ Buenas prácticas del repo (de cara al portfolio)

- Commits pequeños con mensajes claros, ramas y Pull Requests aunque trabaje solo.
- Cada versión con su **tag**, su **release** en GitHub y sus cambios en un `CHANGELOG.md`.
- Tests (especialmente del gestor de riesgo, el gestor de capital, el análisis, las estrategias y el backtester) y un workflow de **GitHub Actions** (CI).
- Resultados de backtesting y del diario documentados con gráficas en `docs/`.
- Repo fijado (*pinned*) en el perfil de GitHub y enlazado desde el README del perfil.

---

## 🚀 Próximos pasos (v1)

1. Crear el esqueleto del repo con Claude Code (ver `CLAUDE.md`).
2. Leer los módulos de referencia de day-trader-skill marcados para la v1.
3. Elegir la fuente de datos históricos y la librería de backtesting.
4. Implementar la primera estrategia de corto plazo y backtestearla contra comprar y mantener el S&P 500.

---

## 📝 Registro de decisiones

- **2026-12-01** — Definida la idea inicial (agente con Claude como analista vía MCP y confirmación humana). Stack Python. Broker: eToro (demo primero). Sustituye a la domótica como siguiente proyecto.
- **2026-12-01** — **Alcance: desarrollo personal y reto técnico.** Uso exclusivamente propio. La puesta en práctica con dinero real queda en standby por tiempo indefinido.
- **2026-12-01** — Añadidos: vigilancia de compra y venta y diario con ganancia o pérdida por operación (FIFO, divisa y euros).
- **2026-12-03** — Revisada [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill): código limpio y seguro; se usa como **referencia para adaptar**, no se instala tal cual.
- **2026-12-04** — **Cambio de enfoque: agente 100 % autónomo.** Toda la lógica (detección, análisis, decisión, ejecución en demo y registro) está implementada en el agente. Ni Claude ni yo intervenimos en el funcionamiento; Claude queda como consulta opcional de solo lectura. Horizonte de inversión abierto. Despliegue 24/7 en la nube (Azure for Students como primera opción).
- **2026-12-04** — La solicitud de la nube (Azure for Students) queda en standby hasta que el agente esté avanzado.
- **2026-12-05** — **Empieza el desarrollo. Nueva hoja de ruta por versiones:** v1 estrategia de **corto plazo**, v2 estrategia de **largo plazo**, v3 **interfaz gráfica** para cambiar estrategias y ver inversiones y remuneración. Cada versión se lanza en el servidor (demo) al terminarla para probarla, corregir errores y mejorar su rendimiento. Las estrategias pasan a ser módulos intercambiables. La nube se solicita al acercarse el final de la v1. Dinero real pasa a v4 (standby).
- **2026-12-05** — La interfaz de la v3 es un **panel de controles** (no chat). **Reparto del capital variable**: el capital total se divide por porcentaje entre corto y largo plazo, modificable en cualquier momento; al cambiarlo, el agente usa primero el efectivo libre y, si no basta, vende por su cuenta las posiciones más convenientes de la estrategia que baja para pasar el dinero a la otra.
- **2026-12-05** — El porcentaje se aplica **solo al capital del momento del cambio**: después cada estrategia se queda con lo que gane o pierda y el agente no corrige los desvíos. El cambio de reparto es **gradual**: efectivo libre al momento, después el dinero de los cierres naturales durante un plazo de transición y, al final, venta forzada solo de lo que falte.
