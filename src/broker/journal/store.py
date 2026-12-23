"""Lectura y escritura del diario. Es la única fuente de verdad sobre el estado de la cuenta."""

import json
import sqlite3
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from broker.brokers.base import Fill
from broker.capital.allocation import Sleeve, Transition, after_transfer, sleeve_of
from broker.capital.fund import FundHolding, FundOrder, holding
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
class BuyOrder:
    """Orden de compra puesta a mano que espera a su precio."""

    id: int
    ticker: str
    quantity: int
    limit_price: float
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
        try:
            self._enable_wal()
            migrate(self._db)
        except BaseException:
            self._db.close()  # si no, el archivo se quedaría abierto y quizá bloqueado
            raise

    def _enable_wal(self) -> None:
        """Activa WAL, que queda guardado en el archivo: solo hace falta la primera vez.

        SQLite no espera a otras conexiones para este cambio, así que se reintenta a mano.
        """
        for attempt in range(100):
            try:
                self._db.execute("PRAGMA journal_mode = WAL")
                return
            except sqlite3.OperationalError:
                if attempt == 99:
                    raise
                time.sleep(0.05)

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

    # --- Estrategia elegida para cada acción ------------------------------------------------

    def strategy_choices(self) -> dict[str, str]:
        """Acciones con una elección del usuario. Las demás las decide el agente («auto»)."""
        return dict(json.loads(self.get_state("strategy_choices") or "{}"))

    def set_strategy_choice(self, ticker: str, choice: str, at: datetime) -> None:
        """Guarda la elección y la apunta en el historial de cambios."""
        with self.transaction():
            choices = self.strategy_choices()
            old = choices.get(ticker, "auto")
            choices[ticker] = choice
            self.set_state("strategy_choices", json.dumps(choices))
        for value in (old, choice):
            self.record_config({f"strategy:{ticker}": value}, at)

    # --- Fondo del S&P 500 ------------------------------------------------------------------

    def fund(self) -> FundHolding:
        """Participaciones que hay ahora y su coste."""
        rows = self._db.execute("SELECT * FROM fund_orders ORDER BY id")
        return holding(
            FundOrder(row["side"], row["quantity"], row["price"], row["commission"]) for row in rows
        )

    def add_fund_order(self, fill: Fill, *, fx: float | None) -> None:
        """Registra una compra o venta del fondo y mueve su efectivo, que es de corto plazo."""
        with self.transaction():
            if fill.side == "sell" and fill.quantity > self.fund().quantity:
                raise RuntimeError("No hay tantas participaciones del fondo.")
            self._db.execute(
                "INSERT INTO fund_orders (at, side, quantity, price, commission, fx) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (fill.at.isoformat(), fill.side, fill.quantity, fill.price, fill.commission, fx),
            )
            sign = 1 if fill.side == "sell" else -1
            amount = sign * fill.quantity * fill.price - fill.commission
            self.set_state("cash", repr(self.cash + amount))

    @property
    def fund_price(self) -> tuple[str, float]:
        """Último precio conocido del fondo y su momento (un día si es un cierre)."""
        at, _, price = (self.get_state("fund_price") or "|0").partition("|")
        return at, float(price)

    def set_fund_price(self, at: str, price: float) -> None:
        self.set_state("fund_price", f"{at}|{price!r}")

    @property
    def fund_value(self) -> float:
        """Valor del fondo al último precio conocido."""
        return self.fund().quantity * self.fund_price[1]

    # --- Usuarios del panel -----------------------------------------------------------------
    # Aquí solo llegan contraseñas ya protegidas. La tabla no se puede leer con `rows`.

    def save_user(self, username: str, protected_password: str, at: datetime) -> None:
        """Crea un usuario o, si ya existe, le cambia la contraseña."""
        self._db.execute(
            "INSERT INTO users VALUES (?, ?, ?) "
            "ON CONFLICT (username) DO UPDATE SET password = excluded.password",
            (username, protected_password, at.isoformat()),
        )

    def user_password(self, username: str) -> str | None:
        """Contraseña protegida de un usuario, o None si no existe."""
        row = self._db.execute(
            "SELECT password FROM users WHERE username = ?", (username,)
        ).fetchone()
        return None if row is None else str(row["password"])

    def has_users(self) -> bool:
        return self._db.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None

    def delete_users(self) -> None:
        """Borra todos los usuarios. Lo usa la demostración, que crea uno nuevo cada vez."""
        self._db.execute("DELETE FROM users")

    # --- Reparto entre corto y largo plazo ---------------------------------------------------
    # Se guarda el efectivo de largo plazo; el de corto es el resto. Así un diario anterior al
    # reparto sigue valiendo: todo es de corto plazo.

    def sleeve_cash(self, sleeve: Sleeve) -> float:
        """Efectivo libre de una de las dos partes."""
        long_cash = float(self.get_state("long_cash") or 0.0)
        return long_cash if sleeve == "long" else self.cash - long_cash

    @property
    def long_share_pct(self) -> int:
        """Último porcentaje de largo plazo aplicado."""
        return int(self.get_state("long_share_pct") or 0)

    @property
    def transition(self) -> Transition | None:
        """Cambio de reparto en curso."""
        saved = self.get_state("transition")
        if not saved:
            return None
        data = json.loads(saved)
        return Transition(**{**data, "deadline": date.fromisoformat(data["deadline"])})

    def set_allocation(self, long_share_pct: int, transition: Transition | None) -> None:
        """Guarda un reparto nuevo. La transición anterior, si la había, se cancela."""
        with self.transaction():
            self.set_state("long_share_pct", str(long_share_pct))
            self._save_transition(transition)

    def transfer(self, transition: Transition, amount: float) -> Transition | None:
        """Pasa `amount` de una parte a la otra y devuelve lo que queda de la transición."""
        remaining = after_transfer(transition, amount)
        with self.transaction():
            sign = 1 if transition.destination == "long" else -1
            self.set_state("long_cash", repr(self.sleeve_cash("long") + sign * amount))
            self._save_transition(remaining)
        return remaining

    def end_transition(self) -> None:
        self._save_transition(None)

    def _save_transition(self, transition: Transition | None) -> None:
        self.set_state(
            "transition", "" if transition is None else json.dumps(asdict(transition), default=str)
        )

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
            self._insert_position(decision, fill, fx)

    def _insert_position(self, decision: Decision, fill: Fill, fx: float | None) -> None:
        """Guarda la posición y descuenta su coste. Solo se usa dentro de una transacción."""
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
        self._add_cash(-(fill.quantity * fill.price + fill.commission), decision.strategy)

    # --- Órdenes puestas a mano -------------------------------------------------------------

    def add_order(
        self,
        *,
        at: datetime,
        ticker: str,
        quantity: int,
        limit_price: float,
        stop: float,
        target: float,
        reference_date: date,
        reference_close: float,
    ) -> bool:
        """Guarda una orden de compra. Devuelve False si esa acción ya tiene una activa."""
        cursor = self._db.execute(
            "INSERT INTO orders (created_at, ticker, quantity, limit_price, stop, target, "
            "reference_date, reference_close) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT DO NOTHING",
            (
                at.isoformat(),
                ticker,
                quantity,
                limit_price,
                stop,
                target,
                reference_date.isoformat(),
                reference_close,
            ),
        )
        return cursor.rowcount == 1

    def active_orders(self) -> list[BuyOrder]:
        rows = self._db.execute("SELECT * FROM orders WHERE status = 'active' ORDER BY id")
        return [
            BuyOrder(
                reference_date=date.fromisoformat(row["reference_date"]),
                **{
                    name: row[name]
                    for name in (
                        *("id", "ticker", "quantity", "limit_price"),
                        *("stop", "target", "reference_close"),
                    )
                },
            )
            for row in rows
        ]

    def close_order(self, order_id: int, status: str, reason: str, at: datetime) -> bool:
        """Marca una orden como ejecutada o cancelada. Devuelve False si ya no estaba activa."""
        cursor = self._db.execute(
            "UPDATE orders SET status = ?, reason = ?, closed_at = ? "
            "WHERE id = ? AND status = 'active'",
            (status, reason, at.isoformat(), order_id),
        )
        return cursor.rowcount == 1

    def fill_order(
        self,
        order: BuyOrder,
        fill: Fill,
        *,
        strategy: str,
        signal_date: date,
        close: float,
        fx: float | None,
    ) -> None:
        """Registra la compra de una orden, todo o nada: orden, decisión, posición y efectivo.

        `signal_date` y `close` son la última sesión cerrada y su cierre.
        """
        with self.transaction():
            # Si se acaba de cancelar desde el panel, no se compra.
            if not self.close_order(order.id, "executed", "comprada", fill.at):
                raise RuntimeError(f"La orden {order.id} ya no está activa.")
            added = self.add_decision(
                at=fill.at,
                signal_date=signal_date,
                ticker=order.ticker,
                strategy=strategy,
                status="executed",
                reason=f"orden puesta a mano a {order.limit_price:.2f} $",
                score=0.0,  # no pasa por el análisis
                reasoning={},
                price=close,
                stop=order.stop,
                target=order.target,
            )
            if not added:
                raise RuntimeError(f"Ya se ha comprado {order.ticker} a mano en esta sesión.")
            decision = next(
                item
                for item in reversed(self.decisions("executed"))
                if (item.ticker, item.strategy) == (order.ticker, strategy)
            )
            self._insert_position(decision, fill, fx)

    def close_position(
        self,
        position: Position,
        fill: Fill,
        *,
        reason: str,
        fx: float | None,
        kind: str,
        note: str = "",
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
                "return_pct, pnl_eur, note) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                    note,
                ),
            )
            self._add_cash(proceeds, position.strategy)
        return trade

    def _add_cash(self, amount: float, strategy: str) -> None:
        """Suma (o resta) efectivo a la parte de esa estrategia, dentro de una transacción."""
        if sleeve_of(strategy) == "long":
            self.set_state("long_cash", repr(self.sleeve_cash("long") + amount))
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

    def buys_between(self, start: datetime, end: datetime, sleeve: Sleeve) -> int:
        """Número de compras de una parte ejecutadas en el intervalo [start, end)."""
        rows = self._db.execute("SELECT opened_at, strategy FROM positions")
        return sum(
            start <= datetime.fromisoformat(row["opened_at"]) < end
            and sleeve_of(row["strategy"]) == sleeve
            for row in rows
        )

    def raise_target(self, position: Position, target: float) -> None:
        """Sube el objetivo si los resultados han mejorado, salvo que se haya puesto a mano."""
        self._db.execute(
            "UPDATE positions SET target = ? WHERE id = ? AND target < ? AND NOT EXISTS "
            "(SELECT 1 FROM config_changes WHERE name = ?)",
            (target, position.id, target, f"target:{position.ticker}:{position.id}"),
        )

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
        known = {
            "decisions",
            "evaluations",
            "positions",
            "trades",
            "equity",
            "config_changes",
            "orders",
            "fund_orders",
        }
        # El nombre de una tabla no se puede pasar como parámetro SQL: se valida aquí.
        if name not in known:
            raise ValueError(f"Tabla desconocida: {name}")
        return self._db.execute(f"SELECT * FROM {name}")
