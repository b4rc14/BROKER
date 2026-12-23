"""Datos de cada pantalla del panel, calculados a partir del diario."""

import json
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd

from broker.capital.allocation import (
    SLEEVES,
    Sleeve,
    SleeveValue,
    available_transfer,
    plan_transition,
    sleeve_of,
)
from broker.capital.fund import buying_account
from broker.capital.sizing import CASH_BUFFER_RATE, position_size
from broker.capital.sleeves import sleeve_account
from broker.journal.store import Journal
from broker.portfolio.exits import lowest_stop
from broker.risk.manager import AccountSnapshot
from broker.risk.profiles import RiskProfile, long_term_profile
from broker.scheduler.market_calendar import (
    NEW_YORK,
    is_session,
    session_close,
    session_open,
    sessions_held,
)

Row = dict[str, Any]

# El agente da señales de vida cada 10 s, pero un ciclo de cierre puede tardar un par de minutos.
ALIVE_MARGIN = timedelta(minutes=5)
MAX_DECISIONS = 500
MAX_PRICES = 252  # sesiones de un año


def positions(journal: Journal, now: datetime) -> list[Row]:
    """Posiciones abiertas con su ganancia o pérdida no realizada."""
    fx = journal.get_state("eurusd")
    decisions = {row["id"]: row for row in journal.rows("decisions")}
    result: list[Row] = []
    for row in journal.rows("positions"):
        if row["quantity"] == 0:
            continue
        price, price_at, is_close = _current_price(row)
        value = row["quantity"] * price
        cost = row["quantity"] * row["entry_price"] + row["entry_commission"]
        decision = decisions[row["decision_id"]]
        result.append(
            {
                "id": row["id"],
                "ticker": row["ticker"],
                "strategy": row["strategy"],
                "opened_at": row["opened_at"],
                "sessions": sessions_held(_new_york_day(row["opened_at"]), _today(now)),
                "quantity": row["quantity"],
                "entry_price": row["entry_price"],
                "price": price,
                "price_at": price_at,
                "price_is_close": is_close,
                "stop": row["stop"],
                "target": row["target"],
                "value": value,
                "pnl": value - cost,
                "pnl_pct": (value / cost - 1) * 100,
                "pnl_eur": value / float(fx) - cost / row["entry_fx"]
                if fx and row["entry_fx"]
                else None,
                "score": decision["score"],
                "details": json.loads(decision["reasoning"]).get("details", []),
            }
        )
    total = journal.cash + journal.fund_value + sum(row["value"] for row in result)
    for row in result:
        row["weight_pct"] = row["value"] / total * 100
    return result


def overview(journal: Journal, now: datetime) -> Row:
    """Cifras principales y estado del agente."""
    open_positions = positions(journal, now)
    trades = journal.rows("trades")
    invested = sum(row["value"] for row in open_positions)
    equity = journal.cash + invested + journal.fund_value
    heartbeat = journal.get_state("heartbeat")
    error = journal.get_state("last_error")
    error_at, _, error_text = (error or "").partition("|")
    history = equity_curve(journal)
    today = _today(now)
    return {
        "now": now.isoformat(),
        "agent": {
            "alive": heartbeat is not None
            and now - datetime.fromisoformat(heartbeat) < ALIVE_MARGIN,
            "stopped": journal.stopped,
            "heartbeat": heartbeat,
            "last_closing": history[-1]["day"] if history else None,
            "last_error": {"at": error_at, "text": error_text} if error else None,
            "market_open": is_session(today) and session_open(today) <= now < session_close(today),
        },
        "equity": equity,
        "initial_capital": journal.initial_capital,
        "return_pct": (equity / journal.initial_capital - 1) * 100,
        # Mismo periodo para los dos: desde el primer cierre hasta el último.
        "benchmark_return_pct": (history[-1]["benchmark"] / history[0]["benchmark"] - 1) * 100
        if history
        else None,
        "cash": journal.cash,
        "invested": invested,
        "fund": fund(journal),
        "positions": len(open_positions),
        "unrealized": sum(row["pnl"] for row in open_positions),
        "realized": sum(row["pnl"] for row in trades),
        "realized_eur": sum(row["pnl_eur"] or 0.0 for row in trades),
        "trades": len(trades),
        "wins": sum(row["pnl"] > 0 for row in trades),
    }


def fund(journal: Journal) -> Row:
    """Dinero que está en el fondo del S&P 500 y lo que ha ganado o perdido."""
    held = journal.fund()
    at, price = journal.fund_price
    value = held.quantity * price
    rows = sorted(journal.rows("fund_orders"), key=lambda row: int(row["id"]), reverse=True)
    return {
        "quantity": held.quantity,
        "price": price,
        "price_at": at or None,
        "value": value,
        "unrealized": value - held.cost,
        "realized": held.realized,
        "orders": rows[:20],
    }


def allocation(journal: Journal, now: datetime) -> Row:
    """Capital de cada parte y, si hay un cambio de reparto en curso, lo que falta por mover."""
    values = _sleeve_values(journal, now)
    total = sum(value.total for value in values.values())
    transition = journal.transition
    return {
        "long_share_pct": journal.long_share_pct,
        "sleeves": [
            {
                "name": sleeve,
                "total": values[sleeve].total,
                "cash": values[sleeve].cash,
                "invested": values[sleeve].invested,
                "share_pct": values[sleeve].total / total * 100 if total > 0 else 0.0,
            }
            for sleeve in SLEEVES
        ],
        "transition": None
        if transition is None
        else {
            "source": transition.source,
            "remaining": transition.remaining,
            "deadline": transition.deadline.isoformat(),
        },
    }


def allocation_preview(journal: Journal, now: datetime, long_share_pct: int) -> Row:
    """Cuánto dinero movería un reparto nuevo: el que ya está libre y el que habría que liberar."""
    values = _sleeve_values(journal, now)
    # Sin cambio de porcentaje el agente no hace nada, aunque las partes se hayan desviado.
    plan = (
        None
        if long_share_pct == journal.long_share_pct
        else plan_transition(values, long_share_pct / 100, _today(now))
    )
    if plan is None:
        return {"source": None, "amount": 0.0, "free_now": 0.0, "to_release": 0.0}
    # El fondo se puede vender en cualquier sesión: cuenta como dinero libre.
    fund_money = journal.fund_value if plan.source == "short" else 0.0
    free = available_transfer(plan, values[plan.source].cash + fund_money)
    return {
        "source": plan.source,
        "amount": plan.remaining,
        "free_now": free,
        "to_release": plan.remaining - free,
    }


def _sleeve_values(journal: Journal, now: datetime) -> dict[Sleeve, SleeveValue]:
    invested: dict[Sleeve, float] = {"short": journal.fund_value, "long": 0.0}
    for row in positions(journal, now):
        invested[sleeve_of(row["strategy"])] += row["value"]
    return {
        sleeve: SleeveValue(journal.sleeve_cash(sleeve), invested[sleeve]) for sleeve in SLEEVES
    }


def equity_curve(journal: Journal) -> list[Row]:
    """Valor de la cuenta en cada cierre y lo que valdría el mismo dinero en el S&P 500."""
    rows = sorted(journal.rows("equity"), key=lambda row: str(row["day"]))
    if not rows:
        return []
    # Los dos empiezan en el mismo punto para poder compararlos en una sola escala.
    start = rows[0]["cash"] + rows[0]["invested"]
    shares = start / rows[0]["benchmark_close"]
    return [
        {
            "day": row["day"],
            "account": row["cash"] + row["invested"],
            "benchmark": row["benchmark_close"] * shares,
        }
        for row in rows
    ]


def trades(journal: Journal) -> Row:
    """Operaciones cerradas, de la más reciente a la más antigua, y sus resúmenes."""
    rows = sorted(journal.rows("trades"), key=lambda row: str(row["exit_at"]), reverse=True)
    for row in rows:
        row["days"] = (_new_york_day(row["exit_at"]) - _new_york_day(row["entry_at"])).days
    return {
        "trades": rows,
        "by_month": _summarize(rows, lambda row: _new_york_day(row["exit_at"]).isoformat()[:7]),
        "by_year": _summarize(rows, lambda row: _new_york_day(row["exit_at"]).isoformat()[:4]),
        "by_strategy": _summarize(rows, lambda row: str(row["strategy"])),
        "by_ticker": _summarize(rows, lambda row: str(row["ticker"])),
    }


def decisions(journal: Journal, ticker: str | None = None) -> list[Row]:
    """Últimas decisiones, también las descartadas, con lo que pasó después."""
    evaluations: dict[int, list[Row]] = defaultdict(list)
    for row in journal.rows("evaluations"):
        evaluations[row["decision_id"]].append(
            {
                "horizon_days": row["horizon_days"],
                "return_pct": row["return_pct"],
                "benchmark_return_pct": row["benchmark_return_pct"],
            }
        )
    rows = sorted(
        (row for row in journal.rows("decisions") if ticker in (None, row["ticker"])),
        key=lambda row: (str(row["signal_date"]), float(row["score"])),
        reverse=True,
    )[:MAX_DECISIONS]
    for row in rows:
        reasoning = json.loads(row.pop("reasoning"))
        row["components"] = reasoning.get("components", {})
        row["details"] = reasoning.get("details", [])
        row["evaluations"] = sorted(evaluations[row["id"]], key=lambda item: item["horizon_days"])
    return rows


def known_tickers(journal: Journal, watchlist: list[str]) -> list[str]:
    """Acciones con ficha: las que sigue el agente y las que han pasado por el diario."""
    return sorted({*watchlist, *(str(row["ticker"]) for row in journal.rows("decisions"))})


def lowest_stop_for(position: Row, profile: RiskProfile) -> float:
    """Stop más bajo permitido para una posición de `positions`."""
    if sleeve_of(position["strategy"]) == "long":
        profile = long_term_profile(profile)
    return lowest_stop(
        entry_price=position["entry_price"],
        quantity=position["quantity"],
        stop=position["stop"],
        equity=position["value"] / position["weight_pct"] * 100,
        profile=profile,
    )


def account_snapshot(journal: Journal, now: datetime, commission_rate: float) -> AccountSnapshot:
    """Foto de la parte de corto plazo, para comprobar una orden que se ejecutará más adelante.

    No cuentan los límites de hoy (compras hechas, pérdidas, botón de parada): cuando llegue el
    momento de comprar pueden ser distintos, y el agente los comprueba entonces.
    """
    rows = positions(journal, now)
    account = AccountSnapshot(
        cash=journal.cash,
        position_values={row["ticker"]: row["value"] for row in rows},
        position_quantities={row["ticker"]: row["quantity"] for row in rows},
        fund=journal.fund_value,
    )
    strategies = {row["ticker"]: row["strategy"] for row in rows}
    part = sleeve_account(account, strategies, "short", cash=journal.sleeve_cash("short"))
    return buying_account(part, 1.0, commission_rate + CASH_BUFFER_RATE)


def orders(journal: Journal) -> list[Row]:
    """Órdenes puestas a mano: primero las activas y después las últimas cerradas."""
    rows = sorted(journal.rows("orders"), key=lambda row: int(row["id"]), reverse=True)
    return sorted(rows, key=lambda row: row["status"] != "active")[:30]


def suggested_order(
    price: float, account: AccountSnapshot, profile: RiskProfile, commission_rate: float
) -> Row:
    """Valores con los que se abre el formulario. Son un punto de partida, no un consejo."""
    limit = round(price * 0.97, 2)
    stop = round(limit * 0.95, 2)
    most = position_size(
        account=account,
        price=limit,
        stop=stop,
        profile=profile,
        commission_rate=commission_rate,
    )
    return {
        "quantity": max(1, most),
        "limit_price": limit,
        "stop": stop,
        "target": round(limit * 1.10, 2),
    }


def stock(
    journal: Journal,
    ticker: str,
    saved_prices: pd.DataFrame | None,
    profile: RiskProfile,
    now: datetime,
) -> Row:
    """Ficha de una acción: sus precios y todo lo que el agente ha hecho con ella."""
    position = next((row for row in positions(journal, now) if row["ticker"] == ticker), None)
    prices: list[Row] = []
    if saved_prices is not None:
        # `dropna` descarta una fila a medias si el agente está escribiendo el archivo ahora.
        for index, bar in saved_prices.dropna().tail(MAX_PRICES).iterrows():
            prices.append(
                {"day": str(index)[:10]}
                | {field: float(bar[field]) for field in ("open", "high", "low", "close")}
            )
    if position is not None:
        # El histórico solo tiene días cerrados: se añade el último precio que vio el agente.
        moment = position["price_at"]
        day = moment if position["price_is_close"] else _new_york_day(moment).isoformat()
        if not prices or day > prices[-1]["day"]:
            fields = ("open", "high", "low", "close")
            prices.append({"day": day} | dict.fromkeys(fields, position["price"]))
    return {
        "ticker": ticker,
        "prices": prices,
        "position": position,
        "lowest_stop": lowest_stop_for(position, profile) if position else None,
        "trades": [row for row in trades(journal)["trades"] if row["ticker"] == ticker],
        "decisions": decisions(journal, ticker),
    }


def config_changes(journal: Journal) -> list[Row]:
    """Cambios de configuración, sin contar los valores iniciales."""
    rows = [row for row in journal.rows("config_changes") if row["old_value"] is not None]
    return sorted(rows, key=lambda row: int(row["id"]), reverse=True)[:100]


def _summarize(rows: list[Row], key: Callable[[Row], str]) -> list[Row]:
    """Agrupa las operaciones y suma su resultado."""
    groups: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        groups[key(row)].append(row)
    return [
        {
            "key": name,
            "trades": len(group),
            "wins": sum(row["pnl"] > 0 for row in group),
            "pnl": sum(row["pnl"] for row in group),
            "pnl_eur": sum(row["pnl_eur"] or 0.0 for row in group),
        }
        for name, group in sorted(groups.items())
    ]


def _current_price(row: Row) -> tuple[float, str, bool]:
    """Precio más reciente, su fecha y si es un cierre: cotización de la sesión o último cierre."""
    if row["last_price"] is not None:
        if _new_york_day(row["last_price_at"]).isoformat() > row["reference_date"]:
            return row["last_price"], row["last_price_at"], False
    return row["reference_close"], row["reference_date"], True


def _today(now: datetime) -> date:
    return now.astimezone(NEW_YORK).date()


def _new_york_day(moment: str) -> date:
    return datetime.fromisoformat(moment).astimezone(NEW_YORK).date()
