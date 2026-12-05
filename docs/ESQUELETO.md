# Esqueleto del proyecto Broker

Este documento explica qué contiene el esqueleto inicial del repositorio, por qué está cada cosa y cómo se usa. **No hay ninguna funcionalidad del README implementada**: solo la base para empezar a programar la v1.

---

## 1. Herramientas: `uv`, `pyproject.toml` y layout `src/`

### `uv`
[`uv`](https://docs.astral.sh/uv/) es un gestor de proyectos Python (de Astral, los mismos de `ruff`). Sustituye a `pip`, `venv`, `pip-tools` y `pyenv` en una sola herramienta muy rápida:

- **Instala Python**: lee `.python-version` y descarga la 3.12 si no la tienes.
- **Crea el entorno virtual** `.venv/` (aislado del Python del sistema).
- **Resuelve e instala dependencias** a partir de `pyproject.toml` y las fija con su versión exacta en `uv.lock`.
- **Ejecuta comandos dentro del entorno** con `uv run …`, sin necesidad de activarlo.

Instalado en `C:\Users\User\.local\bin\uv.exe` (versión 0.13.13).

### `pyproject.toml`
Es el archivo estándar de un proyecto Python moderno (PEP 621). Reúne en un solo sitio:
- los **metadatos** del paquete (nombre, versión, Python mínimo);
- las **dependencias** de ejecución y el grupo `dev`;
- el **script** `broker`, que hace que el comando `broker` ejecute `broker.__main__:main`;
- el **backend de construcción** (`uv_build`);
- la **configuración** de `ruff`, `mypy` y `pytest` (secciones `[tool.*]`).

### `uv.lock`
Lo genera `uv` automáticamente. Guarda la versión exacta de cada dependencia, incluidas las indirectas, para que tu equipo, la CI y el servidor instalen exactamente lo mismo. **Se sube al repo y no se edita a mano.**

### Layout `src/`
El código vive en `src/broker/` y no en `broker/` directamente en la raíz. Así, los tests solo pueden importar el paquete **instalado** (no "por casualidad" desde la carpeta actual), y los errores de empaquetado salen pronto. `uv sync` instala el paquete en modo editable, de modo que tus cambios se ven al momento.

---

## 2. Dependencias instaladas

| Paquete | Grupo | Para qué sirve |
|---|---|---|
| `python-dotenv` | ejecución | Lee el archivo `.env` y carga sus variables en el entorno (`os.environ`). |
| `pytest` | dev | Ejecutor de tests: busca funciones `test_*` en `tests/` y las ejecuta. |
| `ruff` | dev | Linter (detecta errores y malas prácticas) **y** formateador (deja el código con un estilo uniforme). |
| `mypy` | dev | Comprobador de tipos estático: revisa las anotaciones de tipos sin ejecutar el código. |

Las demás (`colorama`, `pluggy`, `iniconfig`…) son dependencias indirectas de estas. Para añadir una dependencia cuando la necesites: `uv add <paquete>` (ejecución) o `uv add --dev <paquete>` (desarrollo).

---

## 3. Carpetas y archivos

### Raíz

| Archivo | Por qué está |
|---|---|
| `pyproject.toml` | Definición del proyecto y configuración de herramientas (ver arriba). |
| `uv.lock` | Versiones exactas de las dependencias. |
| `.python-version` | Le dice a `uv` (y a la CI) qué versión de Python usar: 3.12. |
| `.env.example` | Plantilla de las variables de entorno, **sin secretos**. Se copia a `.env`. |
| `.gitignore` | Evita subir el `.env`, el `.venv/`, la base de datos, las cachés y los archivos del sistema o del IDE. |
| `.editorconfig` | Estilo básico común para cualquier editor (UTF-8, saltos de línea LF, 4 espacios en Python). |
| `CHANGELOG.md` | Registro de cambios por versión. Cada versión se añade al publicar su *tag*. |
| `README.md` / `CLAUDE.md` | Ya existían; no se han tocado. |

### `.github/workflows/ci.yml`
La integración continua de GitHub Actions. En cada push y Pull Request instala con `uv sync --locked` y ejecuta `ruff check`, `ruff format --check`, `mypy src` y `pytest`. Si algo falla, el PR sale en rojo.

### `src/broker/`

| Archivo / carpeta | Qué es | Versión |
|---|---|---|
| `__init__.py` | Marca la carpeta como paquete y guarda `__version__`. | — |
| `__main__.py` | Punto de entrada (`python -m broker` o `broker`): carga la configuración, prepara los logs, escribe el mensaje de arranque y termina. | — |
| `config.py` | Lee `.env` y crea un objeto `Config` (`dataclass` congelada con tipos). Si faltan `BROKER_MODE` o `LOG_LEVEL`, o el modo no es `demo`, lanza `ConfigError` con un mensaje claro. | — |
| `logging_setup.py` | Configura `logging` con el formato `fecha \| nivel \| módulo \| mensaje` y el nivel de `LOG_LEVEL`. | — |
| `data/` | Recolector de datos | v1 |
| `signals/` | Indicadores comunes | v1 |
| `strategies/` | Interfaz común de estrategia | v1 |
| `strategies/short_term/` | Estrategia de corto plazo | v1 |
| `strategies/long_term/` | Estrategia de largo plazo | v2 |
| `analysis/` | Motor de análisis | v1 |
| `capital/` | Tamaño de posición (v1) y reparto entre estrategias (v2) | v1 / v2 |
| `risk/` | Gestor de riesgo y perfiles | v1 |
| `portfolio/` | Posiciones y vigilancia de venta | v1 |
| `journal/` | Diario y evaluador | v1 |
| `brokers/` | Interfaz común y conectores | v1 |
| `notifier/` | Bot de Telegram | v1 |
| `scheduler/` | Ciclo de ejecución 24/7 | v1 |
| `api/` | API del panel | v3 |
| `mcp_server/` | MCP de solo lectura | extra |

Cada módulo solo tiene un docstring y un `# TODO:` con lo que irá ahí.

### Otras carpetas

| Carpeta | Qué irá |
|---|---|
| `tests/` | Tests con pytest. Ahora solo hay `test_smoke.py`, que comprueba que el paquete se importa y tiene versión. |
| `data/` | Base de datos SQLite local. Los `.db` los ignora git; `.gitkeep` solo sirve para que la carpeta exista en el repo. |
| `backtest/` | Scripts y resultados de backtesting (v1). |
| `deploy/` | Configuración del servidor en la nube (final de la v1). |
| `web/` | Panel de control (v3). Por ahora solo un README. |
| `docs/` | Documentación (este archivo; más adelante resultados y gráficas). |

---

## 4. Comandos

Todos se ejecutan desde la raíz del repositorio. Si la terminal no encuentra `uv`, reiníciala (el instalador añadió `C:\Users\User\.local\bin` al PATH).

| Acción | Comando |
|---|---|
| Instalar o actualizar el entorno | `uv sync` |
| Crear tu `.env` (una vez) | `cp .env.example .env` (PowerShell: `Copy-Item .env.example .env`) |
| Arrancar el agente | `uv run python -m broker` o `uv run broker` |
| Tests | `uv run pytest` |
| Linter | `uv run ruff check .` |
| Linter con arreglos automáticos | `uv run ruff check . --fix` |
| Formatear el código | `uv run ruff format .` |
| Comprobar el formato (como la CI) | `uv run ruff format --check .` |
| Comprobar tipos | `uv run mypy src` |
| Añadir una dependencia | `uv add <paquete>` / `uv add --dev <paquete>` |

Salida esperada al arrancar:

```
2026-12-05 13:40:08 | INFO     | __main__ | Broker 0.1.0 arrancado en modo demo
```

---

## 5. Por dónde empezar la v1

Este es un orden posible, de lo más independiente a lo que lo une todo. Es una sugerencia, no la solución. Cada paso en su rama y su PR, y con tests.

1. **`data/`**: elige la fuente de datos históricos (paso 3 de "Próximos pasos" del README) y consigue cargar precios diarios. Sin datos no hay nada que probar.
2. **`signals/`**: los indicadores que pida tu estrategia de corto plazo. Son funciones puras, ideales para practicar tests.
3. **`strategies/`**: diseña primero la interfaz común y después la de `short_term/`. Piensa qué recibe y qué devuelve una estrategia antes de escribir reglas.
4. **`backtest/`**: prueba la estrategia frente a comprar y mantener el S&P 500 antes de seguir.
5. **`risk/`** y **`capital/`** (tamaño de posición): son el núcleo de la seguridad. Conviene escribir los tests antes que el código.
6. **`analysis/`**: la puntuación de oportunidades.
7. **`journal/`** y **`portfolio/`**: aquí aparece por primera vez la base de datos con tablas.
8. **`brokers/`**: el conector de la cuenta demo de eToro.
9. **`notifier/`** y **`scheduler/`**: los avisos y el ciclo 24/7 que lo une todo desde `__main__.py`.

Antes de empezar, revisa los módulos de referencia de day-trader-skill marcados para la v1 en el README.
