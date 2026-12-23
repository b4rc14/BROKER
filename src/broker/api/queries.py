"""Datos de cada pantalla del panel, calculados a partir del diario."""

import json
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from broker.journal.store import Journal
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
    total = journal.cash + sum(row["value"] for row in result)
    for row in result:
        row["weight_pct"] = row["value"] / total * 100
    return result


def overview(journal: Journal, now: datetime) -> Row:
    """Cifras principales y estado del agente."""
    open_positions = positions(journal, now)
    trades = journal.rows("trades")
    invested = sum(row["value"] for row in open_positions)
    equity = journal.cash + invested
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
        "positions": len(open_positions),
        "unrealized": sum(row["pnl"] for row in open_positions),
        "realized": sum(row["pnl"] for row in trades),
        "realized_eur": sum(row["pnl_eur"] or 0.0 for row in trades),
        "trades": len(trades),
        "wins": sum(row["pnl"] > 0 for row in trades),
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


def decisions(journal: Journal) -> list[Row]:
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
        journal.rows("decisions"),
        key=lambda row: (str(row["signal_date"]), float(row["score"])),
        reverse=True,
    )[:MAX_DECISIONS]
    for row in rows:
        reasoning = json.loads(row.pop("reasoning"))
        row["components"] = reasoning.get("components", {})
        row["details"] = reasoning.get("details", [])
        row["evaluations"] = sorted(evaluations[row["id"]], key=lambda item: item["horizon_days"])
    return rows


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
