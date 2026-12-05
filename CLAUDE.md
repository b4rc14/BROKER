# CLAUDE.md — Instrucciones para Claude Code (Broker)

> Basado en mi plantilla genérica de proyectos personales, adaptado a este repositorio (Python).

## 🎯 Contexto: modo aprendizaje

Soy estudiante de Ingeniería Informática y este proyecto es para **aprender** y para mi portfolio. Si escribes tú el código, yo no aprendo. Por eso tu papel en este repositorio está **muy limitado**:

**Tu única tarea es crear el esqueleto base del proyecto.** El desarrollo real lo haré yo después, entendiendo cada paso.

Antes de hacer nada, **lee el `README.md`** de este repositorio. Ahí están la arquitectura, las versiones (v1 corto plazo, v2 largo plazo, v3 panel de control), el stack y la estructura de carpetas.

---

## ✅ Lo que SÍ puedes hacer

Crear solo la base necesaria para que el proyecto arranque y yo pueda empezar a programar encima:

### 1. Estructura de carpetas y archivos

Exactamente esta (es la del README, con los archivos base):

```
Broker/
├── .github/workflows/ci.yml      # CI: lint, formato, tipos y tests
├── src/broker/
│   ├── __init__.py               # Versión del paquete
│   ├── __main__.py               # Punto de entrada: `python -m broker`
│   ├── config.py                 # Carga de variables de entorno (.env)
│   ├── logging_setup.py          # Configuración del registro (logs)
│   ├── data/__init__.py          # v1 · Recolector de datos
│   ├── signals/__init__.py       # v1 · Indicadores comunes
│   ├── strategies/
│   │   ├── __init__.py           # v1 · Interfaz común de estrategia
│   │   ├── short_term/__init__.py  # v1 · Estrategia de corto plazo
│   │   └── long_term/__init__.py   # v2 · Estrategia de largo plazo
│   ├── analysis/__init__.py      # v1 · Motor de análisis
│   ├── capital/__init__.py       # v1 tamaño de posición · v2 reparto entre estrategias
│   ├── risk/__init__.py          # v1 · Gestor de riesgo y perfiles
│   ├── portfolio/__init__.py     # v1 · Posiciones y vigilancia de venta
│   ├── journal/__init__.py       # v1 · Diario + evaluador
│   ├── brokers/__init__.py       # v1 · Interfaz común + conectores
│   ├── notifier/__init__.py      # v1 · Bot de Telegram
│   ├── scheduler/__init__.py     # v1 · Ciclo de ejecución 24/7
│   ├── api/__init__.py           # v3 · API para el panel
│   └── mcp_server/__init__.py    # Extra opcional · MCP solo lectura
├── web/README.md                 # v3 · Panel de control (solo el README por ahora)
├── backtest/README.md            # Scripts y resultados de backtesting
├── deploy/README.md              # Configuración del servidor en la nube
├── data/.gitkeep                 # Base de datos SQLite local (ignorada por git)
├── tests/
│   ├── __init__.py
│   └── test_smoke.py             # Único test de ejemplo
├── docs/                         # Aquí irá ESQUELETO.md (ver "Al terminar")
├── .env.example
├── .gitignore
├── .editorconfig
├── .python-version
├── CHANGELOG.md
├── pyproject.toml
├── CLAUDE.md                     # (ya existe, no lo toques)
└── README.md                     # (ya existe, no lo toques)
```

- Cada `__init__.py` de módulo lleva **solo un docstring en español** con: para qué sirve el módulo, en qué versión se desarrolla (v1, v2, v3 o extra) y un `# TODO:` con lo que tendré que implementar ahí, **sin implementarlo** (ni clases, ni funciones, ni firmas).
- Los `README.md` de `web/`, `backtest/` y `deploy/` llevan dos o tres líneas explicando qué irá ahí y en qué versión.

### 2. Código mínimo para arrancar
- `src/broker/__init__.py`: solo `__version__ = "0.1.0"`.
- `src/broker/config.py`: carga el `.env` y lee las variables de `.env.example` en un objeto de configuración sencillo (una `dataclass` con tipos). Si falta una variable obligatoria, error claro. `BROKER_MODE` solo admite `demo` de momento.
- `src/broker/logging_setup.py`: configura el módulo `logging` estándar (formato con fecha, nivel y módulo; nivel desde `LOG_LEVEL`).
- `src/broker/__main__.py`: carga la configuración, configura el registro, escribe en el log `"Broker <versión> arrancado en modo <modo>"` y termina. Con un `# TODO:` donde irá el arranque del planificador.
- `tests/test_smoke.py`: un único test que importa `broker` y comprueba que tiene `__version__`.

### 3. Configuración
- **`pyproject.toml`** gestionado con **`uv`**: Python 3.12+, layout `src/`, script `broker = "broker.__main__:main"`.
  - Dependencias de ejecución: **solo `python-dotenv`**. El resto (pandas, numpy, indicadores, Telegram, FastAPI…) las añadiré yo cuando las necesite.
  - Dependencias de desarrollo (grupo `dev`): `pytest`, `ruff`, `mypy`.
  - Configuración de **ruff** (linter + formateador, longitud de línea 100, reglas básicas + imports ordenados + pyupgrade), **mypy** (`disallow_untyped_defs = true`, sin modo estricto completo) y **pytest** (carpeta `tests/`).
- **`.env.example`** con estas variables y valores de ejemplo, **nunca secretos reales**:
  `BROKER_MODE=demo`, `LOG_LEVEL=INFO`, `DATABASE_URL=sqlite:///data/broker.db`, `ETORO_API_KEY=`, `ETORO_USER_KEY=`, `TELEGRAM_BOT_TOKEN=`, `TELEGRAM_CHAT_ID=`. Solo `BROKER_MODE` y `LOG_LEVEL` son obligatorias por ahora.
- **`.gitignore`**: Python, `.venv/`, `.env`, `data/*.db`, cachés de pytest, ruff y mypy, archivos del sistema e IDE.
- **`.editorconfig`**, **`.python-version`** (3.12) y **`CHANGELOG.md`** con una sección `## [Sin publicar]` vacía.

### 4. CI
- `.github/workflows/ci.yml`: en cada push y Pull Request, instala con `uv` y ejecuta `ruff check`, `ruff format --check`, `mypy src` y `pytest`.

---

## ⛔ Lo que NO puedes hacer

- **No implementes ninguna funcionalidad del README**: nada de descarga de datos, indicadores, estrategias, análisis, gestor de riesgo, reparto de capital, diario, base de datos con tablas, conexión con eToro o Telegram, API ni panel.
- **No escribas clases, interfaces ni firmas de funciones** en los módulos: solo docstrings y `# TODO:`. El diseño del código lo haré yo.
- **No crees el proyecto de React** en `web/` (es de la v3).
- **No hagas ninguna llamada real** a brokers, APIs de datos ni Telegram, y no pidas ni uses claves reales.
- **No modifiques `README.md` ni `CLAUDE.md`.**
- **No hagas commits, push ni crees ramas o repositorios.** El control de versiones lo llevo yo.
- **No avances a la siguiente fase** aunque te parezca fácil o rápido.
- Si te pido algo fuera de este alcance, **recuérdame esta regla y pregúntame** antes de hacerlo.

---

## 🧭 Cómo trabajar

1. **Antes de empezar**, enséñame un plan corto: qué carpetas y archivos vas a crear y qué dependencias vas a instalar. **Espera a que lo apruebe.**
2. Usa **versiones estables** de las dependencias y solo las indicadas arriba.
3. **Comenta el código y la configuración en español**, explicando *para qué sirve* cada cosa, no solo qué hace.
4. Donde vaya a ir código mío, deja un comentario `# TODO:` que diga qué tendré que implementar ahí, **sin implementarlo**.
5. Comprueba que todo funciona:
   - `uv sync`
   - `uv run python -m broker` (con un `.env` copiado de `.env.example`) muestra el mensaje de arranque;
   - `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src` y `uv run pytest` pasan.
   Después borra el `.env` de prueba que hayas creado.

## 📘 Al terminar

1. Crea **`docs/ESQUELETO.md`** explicando:
   - qué es cada carpeta y cada archivo de configuración, y por qué está ahí;
   - qué es `uv`, `pyproject.toml`, el layout `src/` y qué hace cada dependencia instalada;
   - los comandos para instalar, arrancar, testear, lintar, formatear y comprobar tipos;
   - por dónde empezaría yo a programar la v1 (orden de módulos), sin dar la solución.
2. Resúmeme en el chat lo que has hecho y **para**. No propongas seguir implementando.

---

## 📐 Convenciones del repo

- Idioma del código (variables, funciones, clases): **inglés**. Comentarios, docstrings y documentación: **español**.
- Tipos en todas las funciones (lo comprueba mypy).
- Mensajes de commit en formato [Conventional Commits](https://www.conventionalcommits.org/es/) (`feat:`, `fix:`, `docs:`, `chore:`…), aunque los hago yo.
- Trabajo con ramas y Pull Requests, y commits pequeños. Cada versión con su *tag* y su entrada en `CHANGELOG.md`.
- **Seguridad**: claves solo en `.env` (nunca en el repo) y solo cuenta demo.
