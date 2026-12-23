"""Resúmenes del diario en texto."""

import pandas as pd

from broker.journal.store import Journal
from broker.portfolio.orders import MANUAL

# Importe con el que se simulan todas las decisiones para poder compararlas.
NOMINAL_AMOUNT = 1_000.0


def trades_report(journal: Journal) -> str:
    """Resultado de las operaciones cerradas: total, por estrategia, activo, mes y año."""
    trades = journal.table("trades")
    if trades.empty:
        return "Todavía no hay operaciones cerradas."
    exit_at = trades["exit_at"].astype(str)
    trades["month"], trades["year"] = exit_at.str[:7], exit_at.str[:4]
    sections = [f"Operaciones cerradas: {len(trades)} · total {trades['pnl'].sum():+.2f} $"]
    names = {"strategy": "estrategia", "ticker": "activo", "month": "mes", "year": "año"}
    for column, label in names.items():
        table = trades.groupby(column).agg(
            operaciones=("pnl", "size"),
            ganadoras_pct=("pnl", lambda pnl: (pnl > 0).mean() * 100),
            media_pct=("return_pct", "mean"),
            total_usd=("pnl", "sum"),
            total_eur=("pnl_eur", "sum"),
        )
        table.index.name = label
        sections.append(table.round(2).to_string())
    missing = int(trades["pnl_eur"].isna().sum())
    if missing:
        sections.append(f"Aviso: {missing} operaciones sin tipo de cambio no suman en euros.")
    return "\n\n".join(sections)


def decisions_report(journal: Journal) -> str:
    """Compara lo que pasó tras las decisiones ejecutadas y las descartadas."""
    evaluations = journal.table("evaluations")
    if evaluations.empty:
        return "Todavía no hay decisiones evaluadas."
    # Las compras puestas a mano no cuentan: aquí se mide si el agente decide bien.
    decisions = journal.table("decisions")
    decisions = decisions.loc[decisions["strategy"] != MANUAL, ["id", "status"]]
    merged = evaluations.merge(decisions, left_on="decision_id", right_on="id")
    if merged.empty:
        return "Todavía no hay decisiones evaluadas."
    merged["excess"] = merged["return_pct"] - merged["benchmark_return_pct"]
    merged["nominal"] = merged["return_pct"] / 100 * NOMINAL_AMOUNT
    table = merged.groupby(["horizon_days", "status"]).agg(
        decisiones=("excess", "size"),
        media_pct=("return_pct", "mean"),
        sp500_pct=("benchmark_return_pct", "mean"),
        exceso_pct=("excess", "mean"),
        por_1000_usd=("nominal", "mean"),
    )
    return "Qué pasó después de cada decisión:\n\n" + table.round(2).to_string()


def equity_report(journal: Journal) -> str:
    """Rentabilidad de la cuenta frente al S&P 500 desde el primer cierre registrado."""
    equity: pd.DataFrame = journal.table("equity").sort_values("day")
    if equity.empty:
        return "Todavía no hay cierres registrados."
    total = float(equity["cash"].iloc[-1] + equity["invested"].iloc[-1])
    account = (total / journal.initial_capital - 1) * 100
    index = float(equity["benchmark_close"].iloc[-1] / equity["benchmark_close"].iloc[0] - 1) * 100
    return (
        f"Cuenta: {total:.2f} $ ({account:+.2f} %) · S&P 500: {index:+.2f} % "
        f"(desde {equity['day'].iloc[0]})"
    )
