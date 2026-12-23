"""Tablas del diario (SQLite) y sus migraciones."""

import sqlite3

# Cada elemento lleva la base de datos de una versión a la siguiente. Para cambiar las tablas
# se AÑADE un elemento al final; los anteriores no se tocan, porque ya se han aplicado en el
# servidor y así se actualiza sin perder el diario.
MIGRATIONS: tuple[str, ...] = (
    """
    -- Una fila por oportunidad analizada, se ejecute o no.
    CREATE TABLE decisions (
        id INTEGER PRIMARY KEY,
        created_at TEXT NOT NULL,
        signal_date TEXT NOT NULL,
        ticker TEXT NOT NULL,
        strategy TEXT NOT NULL,
        status TEXT NOT NULL
            CHECK (status IN ('pending', 'executed', 'discarded', 'cancelled', 'recorded')),
        reason TEXT NOT NULL,
        score REAL NOT NULL,
        reasoning TEXT NOT NULL,          -- JSON con los componentes y su explicación
        price REAL NOT NULL,
        stop REAL NOT NULL,
        target REAL NOT NULL,
        UNIQUE (ticker, strategy, signal_date)  -- repetir un ciclo no duplica decisiones
    );

    -- Qué pasó después de cada decisión, a cada plazo.
    CREATE TABLE evaluations (
        decision_id INTEGER NOT NULL REFERENCES decisions (id),
        horizon_days INTEGER NOT NULL,
        evaluated_on TEXT NOT NULL,
        return_pct REAL NOT NULL,
        benchmark_return_pct REAL NOT NULL,
        PRIMARY KEY (decision_id, horizon_days)
    );

    -- Una fila por compra. `quantity` son las acciones que quedan (0 = cerrada).
    CREATE TABLE positions (
        id INTEGER PRIMARY KEY,
        decision_id INTEGER NOT NULL REFERENCES decisions (id),
        ticker TEXT NOT NULL,
        strategy TEXT NOT NULL,
        opened_at TEXT NOT NULL,
        entry_price REAL NOT NULL,
        quantity INTEGER NOT NULL CHECK (quantity >= 0),
        entry_commission REAL NOT NULL,   -- la parte que corresponde a `quantity`
        entry_fx REAL,                    -- dólares por euro al comprar
        stop REAL NOT NULL,
        target REAL NOT NULL,
        reference_date TEXT NOT NULL,     -- cierre conocido, para detectar splits
        reference_close REAL NOT NULL
    );

    -- Una fila por venta (total o parcial).
    CREATE TABLE trades (
        id INTEGER PRIMARY KEY,
        position_id INTEGER NOT NULL REFERENCES positions (id),
        ticker TEXT NOT NULL,
        strategy TEXT NOT NULL,
        kind TEXT NOT NULL,               -- broker que la ejecutó (p. ej. simulated)
        entry_at TEXT NOT NULL,
        entry_price REAL NOT NULL,
        exit_at TEXT NOT NULL,
        exit_price REAL NOT NULL,
        quantity INTEGER NOT NULL,
        reason TEXT NOT NULL,
        commissions REAL NOT NULL,
        entry_fx REAL,
        exit_fx REAL,
        pnl REAL NOT NULL,
        return_pct REAL NOT NULL,
        pnl_eur REAL                      -- vacío si no se conocía el tipo de cambio
    );

    -- Valor de la cuenta al cierre de cada sesión.
    CREATE TABLE equity (
        day TEXT PRIMARY KEY,
        cash REAL NOT NULL,
        invested REAL NOT NULL,
        benchmark_close REAL NOT NULL
    );

    CREATE TABLE config_changes (
        id INTEGER PRIMARY KEY,
        changed_at TEXT NOT NULL,
        name TEXT NOT NULL,
        old_value TEXT,                   -- vacío la primera vez que se registra
        new_value TEXT NOT NULL
    );

    -- Estado que tiene que sobrevivir a un reinicio (efectivo, botón de parada…).
    CREATE TABLE state (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    """,
    """
    -- Última cotización vista durante la sesión, para que el panel valore la cartera.
    ALTER TABLE positions ADD COLUMN last_price REAL;
    ALTER TABLE positions ADD COLUMN last_price_at TEXT;
    """,
    """
    -- Órdenes de compra puestas a mano: esperan a que el precio baje hasta `limit_price`.
    CREATE TABLE orders (
        id INTEGER PRIMARY KEY,
        created_at TEXT NOT NULL,
        ticker TEXT NOT NULL,
        quantity INTEGER NOT NULL CHECK (quantity > 0),
        limit_price REAL NOT NULL,
        stop REAL NOT NULL,
        target REAL NOT NULL,
        reference_date TEXT NOT NULL,     -- cierre conocido, para detectar splits
        reference_close REAL NOT NULL,
        status TEXT NOT NULL DEFAULT 'active'
            CHECK (status IN ('active', 'executed', 'cancelled')),
        reason TEXT NOT NULL DEFAULT '',
        closed_at TEXT
    );
    -- Una sola orden activa por acción.
    CREATE UNIQUE INDEX one_active_order ON orders (ticker) WHERE status = 'active';
    """,
    """
    -- Explicación de la venta: tesis invalidada, reparto anterior y nuevo…
    ALTER TABLE trades ADD COLUMN note TEXT NOT NULL DEFAULT '';
    """,
    """
    -- Usuarios del panel. `password` es lo que devuelve `protect` en api/security.py.
    CREATE TABLE users (
        username TEXT PRIMARY KEY COLLATE NOCASE,  -- «Ana» y «ana» son la misma persona
        password TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """,
    # 6: compras y ventas del fondo donde está el dinero que no se usa.
    """
    CREATE TABLE fund_orders (
        id INTEGER PRIMARY KEY,
        at TEXT NOT NULL,
        side TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
        quantity INTEGER NOT NULL CHECK (quantity > 0),
        price REAL NOT NULL,
        commission REAL NOT NULL,
        fx REAL                           -- dólares por euro ese día
    );
    """,
)


def migrate(connection: sqlite3.Connection) -> None:
    """Aplica las migraciones que falten. SQLite guarda la versión en `user_version`.

    El agente y el panel pueden abrir la base de datos a la vez tras actualizar el programa: el
    primero bloquea la escritura y migra, y los demás esperan y ven que ya está hecho.
    """
    if _version(connection) == len(MIGRATIONS):
        return
    connection.execute("BEGIN IMMEDIATE")
    try:
        # Se mira otra vez, ya con el bloqueo: otro proceso ha podido migrar mientras tanto.
        version = _version(connection)
        if version > len(MIGRATIONS):
            raise RuntimeError("La base de datos es de una versión más nueva del programa.")
        # Todo en una transacción: si algo falla, la base de datos queda como estaba.
        for script in MIGRATIONS[version:]:
            for statement in _statements(script):
                connection.execute(statement)
        connection.execute(f"PRAGMA user_version = {len(MIGRATIONS)}")
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    connection.execute("COMMIT")


def _version(connection: sqlite3.Connection) -> int:
    return int(connection.execute("PRAGMA user_version").fetchone()[0])


def _statements(script: str) -> list[str]:
    """Separa las sentencias de un script. `executescript` no sirve: cierra la transacción."""
    result: list[str] = []
    current = ""
    for line in script.splitlines(keepends=True):
        current += line
        if sqlite3.complete_statement(current):
            result.append(current)
            current = ""
    return result
