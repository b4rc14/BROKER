"""Lectura y escritura del diario. Es la única fuente de verdad sobre el estado de la cuenta."""

import json
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from broker.brokers.base import Fill
from broker.journal.schema import migrate

_SQLITE_PREFIX = "sqlite:///"


@dataclass(frozen=True)
class Decision:
    """Oportunidad analizada y lo que se decidió."""

    id: int
    signal_date: date
    ticker: str
    strategy: str
    status: str
    reason: str
    score: float
    price: float
    stop: float
    target: float


@dataclass(frozen=True)
class Position:
    """Posición abierta."""

    id: int
    ticker: str
    strategy: str
    opened_at: datetime
    entry_price: float
    quantity: int
    entry_commission: float
    entry_fx: float | None
    stop: float
    target: float
    reference_date: date
    reference_close: float


@dataclass(frozen=True)
class Trade:
    """Resultado de una venta."""

    ticker: str
    quantity: int
    pnl: float
    return_pct: float
    pnl_eur: float | None
    reason: str


def database_path(url: str) -> Path:
    """Convierte `sqlite:///data/broker.db` en una ruta."""
    if not url.startswith(_SQLITE_PREFIX) or url == _SQLITE_PREFIX:
        raise ValueError("DATABASE_URL tiene que empezar por 'sqlite:///' e incluir un archivo.")
    return Path(url.removeprefix(_SQLITE_PREFIX))


class Journal:
    """Diario en SQLite. Usa `:memory:` como ruta en los tests."""

    def __init__(self, path: Path | str) -> None:
        if isinstance(path, Path):
            path.parent.mkdir(parents=True, exist_ok=True)
        # `isolation_level=None`: las transacciones se abren a mano en `transaction`.
        self._db = sqlite3.connect(path, isolation_level=None, timeout=10)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        # WAL permite consultar el diario (`broker status`) mientras el agente escribe.
        self._db.execute("PRAGMA journal_mode = WAL")
        migrate(self._db)

    def close(self) -> None:
        self._db.close()

    def backup(self, folder: Path, now: datetime) -> Path:
        """Copia el diario a `folder`. Es seguro aunque el agente esté escribiendo."""
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"broker-{now:%Y%m%d-%H%M%S}.db"
        copy = sqlite3.connect(path)
        try:
            self._db.backup(copy)
        finally:
            copy.close()
        return path

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Agrupa varias escrituras: o se guardan todas o ninguna, aunque se corte la luz."""
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")

    # --- Estado -----------------------------------------------------------------------------

    def get_state(self, key: str) -> str | None:
        row = self._db.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return None if row is None else str(row["value"])

    def set_state(self, key: str, value: str) -> None:
        self._db.execute(
            "INSERT INTO state VALUES (?, ?) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    @property
    def cash(self) -> float:
        value = self.get_state("cash")
        if value is None:
            raise RuntimeError("La cuenta no está iniciada: falta llamar a `start_account`.")
        return float(value)

    def start_account(self, initial_capital: float) -> None:
        """Ingresa el capital inicial la primera vez; después no hace nada."""
        if self.get_state("cash") is None:
            with self.transaction():
                self.set_state("cash", repr(initial_capital))
                self.set_state("initial_capital", repr(initial_capital))

    @property
    def initial_capital(self) -> float:
        return float(self.get_state("initial_capital") or 0.0)

    @property
    def stopped(self) -> bool:
        """Indica si el botón de parada está activado."""
        return self.get_state("stopped") == "1"

    @stopped.setter
    def stopped(self, value: bool) -> None:
        self.set_state("stopped", "1" if value else "0")

    def record_config(self, settings: Mapping[str, object], at: datetime) -> list[str]:
        """Apunta los ajustes que han cambiado desde el último arranque y devuelve sus nombres."""
        changed: list[str] = []
        with self.transaction():
            for name, value in settings.items():
                row = self._db.execute(
                    "SELECT new_value FROM config_changes WHERE name = ? ORDER BY id DESC LIMIT 1",
                    (name,),
                ).fetchone()
                old = None if row is None else row["new_value"]
                if old != str(value):
                    self._db.execute(
                        "INSERT INTO config_changes (changed_at, name, old_value, new_value) "
                        "VALUES (?, ?, ?, ?)",
                        (at.isoformat(), name, old, str(value)),
                    )
                    changed.append(name)
        return changed

    # --- Decisiones -------------------------------------------------------------------------

    def add_decision(
        self,
        *,
        at: datetime,
        signal_date: date,
        ticker: str,
        strategy: str,
        status: str,
        reason: str,
        score: float,
        reasoning: Mapping[str, object],
        price: float,
        stop: float,
        target: float,
    ) -> bool:
        """Guarda una decisión. Devuelve False si esa señal ya estaba registrada."""
        cursor = self._db.execute(
            "INSERT INTO decisions (created_at, signal_date, ticker, strategy, status, reason, "
            "score, reasoning, price, stop, target) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (ticker, strategy, signal_date) DO NOTHING",
            (
                at.isoformat(),
                signal_date.isoformat(),
                ticker,
                strategy,
                status,
                reason,
                score,
                json.dumps(reasoning, ensure_ascii=False),
                price,
                stop,
                target,
            ),
        )
        return cursor.rowcount == 1

    def decisions(self, status: str | None = None) -> list[Decision]:
        """Decisiones, de la más antigua a la más reciente y, el mismo día, por puntuación."""
        rows = self._db.execute(
            "SELECT * FROM decisions WHERE ? IS NULL OR status = ? "
            "ORDER BY signal_date, score DESC, ticker",
            (status, status),
        )
        return [
            Decision(
                id=row["id"],
                signal_date=date.fromisoformat(row["signal_date"]),
                **{
                    name: row[name]
                    for name in (
                        *("ticker", "strategy", "status", "reason"),
                        *("score", "price", "stop", "target"),
                    )
                },
            )
            for row in rows
        ]

    def cancel_decision(self, decision_id: int, reason: str) -> None:
        """Cancela una compra pendiente que al final no se ha hecho."""
        self._db.execute(
            "UPDATE decisions SET status = 'cancelled', reason = ? "
            "WHERE id = ? AND status = 'pending'",
            (reason, decision_id),
        )

    # --- Posiciones y operaciones -----------------------------------------------------------

    def open_position(self, decision: Decision, fill: Fill, *, fx: float | None) -> None:
        """Registra una compra: descuenta el efectivo y cierra la decisión pendiente."""
        with self.transaction():
            # Comprobación final contra compras dobles si el proceso se reinicia a medias.
            updated = self._db.execute(
                "UPDATE decisions SET status = 'executed' WHERE id = ? AND status = 'pending'",
                (decision.id,),
            )
            if updated.rowcount != 1:
                raise RuntimeError(f"La decisión {decision.id} ya no está pendiente.")
            self._db.execute(
                "INSERT INTO positions (decision_id, ticker, strategy, opened_at, entry_price, "
                "quantity, entry_commission, entry_fx, stop, target, reference_date, "
                "reference_close) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    decision.id,
                    decision.ticker,
                    decision.strategy,
                    fill.at.isoformat(),
                    fill.price,
                    fill.quantity,
                    fill.commission,
                    fx,
                    decision.stop,
                    decision.target,
                    # El cierre de la señal es el último conocido (el de hoy aún no existe).
                    decision.signal_date.isoformat(),
                    decision.price,
                ),
            )
            self._add_cash(-(fill.quantity * fill.price + fill.commission))

    def close_position(
        self, position: Position, fill: Fill, *, reason: str, fx: float | None, kind: str
    ) -> Trade:
        """Registra una venta total o parcial y devuelve su ganancia o pérdida."""
        if not 0 < fill.quantity <= position.quantity:
            raise ValueError("No se pueden vender más acciones de las que hay.")
        # En una venta parcial, a esta operación le toca su parte de la comisión de compra.
        entry_commission = position.entry_commission * fill.quantity / position.quantity
        cost = fill.quantity * position.entry_price + entry_commission
        proceeds = fill.quantity * fill.price - fill.commission
        # Cada importe se pasa a euros con el cambio de su día, como pide Hacienda.
        pnl_eur = proceeds / fx - cost / position.entry_fx if fx and position.entry_fx else None
        trade = Trade(
            ticker=position.ticker,
            quantity=fill.quantity,
            pnl=proceeds - cost,
            return_pct=(proceeds / cost - 1) * 100,
            pnl_eur=pnl_eur,
            reason=reason,
        )
        with self.transaction():
            updated = self._db.execute(
                "UPDATE positions SET quantity = quantity - ?, entry_commission = "
                "entry_commission - ? WHERE id = ? AND quantity = ?",
                (fill.quantity, entry_commission, position.id, position.quantity),
            )
            if updated.rowcount != 1:
                raise RuntimeError(f"La posición {position.id} ha cambiado mientras se vendía.")
            self._db.execute(
                "INSERT INTO trades (position_id, ticker, strategy, kind, entry_at, entry_price, "
                "exit_at, exit_price, quantity, reason, commissions, entry_fx, exit_fx, pnl, "
                "return_pct, pnl_eur) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    position.id,
                    position.ticker,
                    position.strategy,
                    kind,
                    position.opened_at.isoformat(),
                    position.entry_price,
                    fill.at.isoformat(),
                    fill.price,
                    fill.quantity,
                    reason,
                    entry_commission + fill.commission,
                    position.entry_fx,
                    fx,
                    trade.pnl,
                    trade.return_pct,
                    pnl_eur,
                ),
            )
            self._add_cash(proceeds)
        return trade

    def _add_cash(self, amount: float) -> None:
        """Suma (o resta) efectivo. Solo se usa dentro de una transacción."""
        self.set_state("cash", repr(self.cash + amount))

    def open_positions(self) -> list[Position]:
        rows = self._db.execute("SELECT * FROM positions WHERE quantity > 0 ORDER BY id")
        return [
            Position(
                opened_at=datetime.fromisoformat(row["opened_at"]),
                reference_date=date.fromisoformat(row["reference_date"]),
                **{
                    name: row[name]
                    for name in (
                        *("id", "ticker", "strategy", "entry_price", "quantity"),
                        *("entry_commission", "entry_fx", "stop", "target", "reference_close"),
                    )
                },
            )
            for row in rows
        ]

    def buys_between(self, start: datetime, end: datetime) -> int:
        """Número de compras ejecutadas en el intervalo [start, end)."""
        opened = (row["opened_at"] for row in self._db.execute("SELECT opened_at FROM positions"))
        return sum(start <= datetime.fromisoformat(value) < end for value in opened)

    def set_reference(self, position_id: int, day: date, close: float) -> None:
        """Guarda el último cierre conocido, para poder detectar un split después."""
        self._db.execute(
            "UPDATE positions SET reference_date = ?, reference_close = ? WHERE id = ?",
            (day.isoformat(), close, position_id),
        )

    def set_last_price(self, position_id: int, price: float, at: datetime) -> None:
        """Guarda la última cotización vista, para que el panel la muestre."""
        self._db.execute(
            "UPDATE positions SET last_price = ?, last_price_at = ? WHERE id = ?",
            (price, at.isoformat(), position_id),
        )

    def set_levels(self, position: Position, *, stop: float, target: float, at: datetime) -> bool:
        """Cambia el stop y el objetivo a mano y lo apunta en el historial de cambios.

        Devuelve False, sin tocar nada, si la posición ha cambiado desde que se leyó (el agente
        la ha vendido o ajustado por un split): los precios pedidos ya no tendrían sentido.
        """
        updated = self._db.execute(
            "UPDATE positions SET stop = ?, target = ? "
            "WHERE id = ? AND quantity = ? AND stop = ? AND target = ?",
            (stop, target, position.id, position.quantity, position.stop, position.target),
        )
        if updated.rowcount != 1:
            return False
        for levels in ((position.stop, position.target), (stop, target)):
            self.record_config(
                {
                    f"{name}:{position.ticker}:{position.id}": f"{value:.2f}"
                    for name, value in zip(("stop", "target"), levels, strict=True)
                },
                at,
            )
        return True

    def apply_split(self, position: Position, factor: float) -> None:
        """Ajusta una posición tras un split. `factor` = precio nuevo / precio antiguo.

        En un split 2x1 (factor 0,5) hay el doble de acciones a mitad de precio. El precio de
        entrada se recalcula a partir del coste total, que es lo que no cambia.
        """
        quantity = max(1, round(position.quantity / factor))
        entry_price = position.quantity * position.entry_price / quantity
        with self.transaction():
            self._db.execute(
                "UPDATE positions SET quantity = ?, entry_price = ?, stop = stop * ?, "
                "target = target * ?, reference_close = reference_close * ?, last_price = NULL, "
                "last_price_at = NULL WHERE id = ?",
                (quantity, entry_price, factor, factor, factor, position.id),
            )

    # --- Capital y evaluaciones -------------------------------------------------------------

    def record_equity(
        self, day: date, *, cash: float, invested: float, benchmark_close: float
    ) -> None:
        """Guarda el valor de la cuenta al cierre (si se repite el ciclo, lo sustituye)."""
        self._db.execute(
            "INSERT OR REPLACE INTO equity VALUES (?, ?, ?, ?)",
            (day.isoformat(), cash, invested, benchmark_close),
        )

    def equity_before(self, day: date) -> float | None:
        """Último valor de la cuenta registrado antes de `day`."""
        row = self._db.execute(
            "SELECT cash + invested AS total FROM equity WHERE day < ? ORDER BY day DESC LIMIT 1",
            (day.isoformat(),),
        ).fetchone()
        return None if row is None else float(row["total"])

    def evaluated_horizons(self) -> set[tuple[int, int]]:
        """Parejas (decisión, plazo) ya evaluadas."""
        rows = self._db.execute("SELECT decision_id, horizon_days FROM evaluations")
        return {(row["decision_id"], row["horizon_days"]) for row in rows}

    def add_evaluation(
        self, decision_id: int, horizon_days: int, day: date, return_pct: float, benchmark: float
    ) -> None:
        self._db.execute(
            "INSERT OR IGNORE INTO evaluations VALUES (?, ?, ?, ?, ?)",
            (decision_id, horizon_days, day.isoformat(), return_pct, benchmark),
        )

    def table(self, name: str) -> pd.DataFrame:
        """Tabla completa como DataFrame, para los informes."""
        cursor = self._select_all(name)
        columns = [column[0] for column in cursor.description]
        return pd.DataFrame([tuple(row) for row in cursor], columns=columns)

    def rows(self, name: str) -> list[dict[str, Any]]:
        """Tabla completa como lista de diccionarios, para la API (los vacíos son None)."""
        return [dict(row) for row in self._select_all(name)]

    def _select_all(self, name: str) -> sqlite3.Cursor:
        known = {"decisions", "evaluations", "positions", "trades", "equity", "config_changes"}
        # El nombre de una tabla no se puede pasar como parámetro SQL: se valida aquí.
        if name not in known:
            raise ValueError(f"Tabla desconocida: {name}")
        return self._db.execute(f"SELECT * FROM {name}")
