"""Resultados de las empresas tal y como se conocían en cada fecha.

Parte de los datos XBRL de la SEC (cada cifra de cada informe, con su fecha de presentación) y
calcula ingresos y beneficio de los últimos doce meses (TTM). Usar la fecha de presentación es lo
que evita hacer trampa en el backtest: los resultados de un trimestre se publican semanas después
de que termine.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, NamedTuple

import pandas as pd

# Nombres con los que se declara cada dato, por orden de preferencia. Cambian según la empresa y
# la época: en 2018 una norma contable nueva cambió el de los ingresos.
REVENUE = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
    "RevenuesNetOfInterestExpense",
    "RegulatedAndUnregulatedOperatingRevenue",  # eléctricas
    "FoodAndBeverageRevenue",  # restaurantes
    "SalesRevenueGoodsNet",
)
NET_INCOME = ("NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss")
SHARES = ("WeightedAverageNumberOfDilutedSharesOutstanding",)
# Beneficio por acción: sirve para deducir las acciones de las empresas que no dan el total.
EPS = ("EarningsPerShareDiluted",)
CONCEPTS: tuple[str, ...] = (*REVENUE, *NET_INCOME, *SHARES, *EPS)
UNITS = {SHARES[0]: "shares", EPS[0]: "USD/shares"}  # el resto, en dólares
FACT_COLUMNS = ("concept", "start", "end", "filed", "value")

# Los trimestres fiscales no siempre acaban el mismo día (p. ej. «último sábado de junio»).
TOLERANCE = timedelta(days=12)
YEAR = timedelta(days=365)
# Con un beneficio por acción de pocos céntimos, el redondeo daría un número de acciones absurdo.
MIN_EPS = 0.10
# Diferencia máxima entre el periodo de los resultados y el del número de acciones.
MAX_SHARES_LAG = timedelta(days=200)

# Valor de cada periodo (inicio, fin), según el último informe conocido.
Periods = dict[tuple[date, date], float]
# Número de acciones: fin del periodo, fecha del informe y cantidad.
SharesReport = tuple[date, date, float]


class Fact(NamedTuple):
    """Una cifra de un informe. Mismos campos que `FACT_COLUMNS`."""

    concept: str
    start: date
    end: date
    filed: date
    value: float


@dataclass(frozen=True)
class Fundamentals:
    """Resultados de los últimos doce meses y los del año anterior, conocidos desde `filed`."""

    filed: date
    period_end: date
    revenue: float
    revenue_year_ago: float
    net_income: float
    net_income_year_ago: float
    shares: float  # acciones diluidas, según el informe presentado en `shares_filed`
    shares_filed: date

    @property
    def revenue_growth(self) -> float:
        return self.revenue / self.revenue_year_ago - 1

    @property
    def net_margin(self) -> float:
        return self.net_income / self.revenue

    @property
    def net_margin_year_ago(self) -> float:
        return self.net_income_year_ago / self.revenue_year_ago


def parse_company_facts(raw: Mapping[str, Any]) -> pd.DataFrame:
    """Extrae de la respuesta de la SEC solo los datos de `CONCEPTS` (`FACT_COLUMNS`)."""
    facts = raw.get("facts", {}).get("us-gaap", {})
    rows: list[tuple[str, date, date, date, float]] = []
    for concept in CONCEPTS:
        unit = UNITS.get(concept, "USD")
        for item in facts.get(concept, {}).get("units", {}).get(unit, []):
            try:
                start, end, filed = (
                    date.fromisoformat(item[key]) for key in ("start", "end", "filed")
                )
                rows.append((concept, start, end, filed, float(item["val"])))
            except (KeyError, TypeError, ValueError):
                continue  # datos externos: lo que venga mal formado se ignora
    return pd.DataFrame(rows, columns=list(FACT_COLUMNS))


def fundamentals_history(facts: pd.DataFrame) -> list[Fundamentals]:
    """Una foto por cada fecha en que se presentó algún informe, de la más antigua a la última."""
    records = facts[list(FACT_COLUMNS)].itertuples(index=False, name=None)
    rows = sorted((Fact(*record) for record in records), key=lambda row: row.filed)
    known: dict[str, Periods] = {concept: {} for concept in CONCEPTS}
    shares: SharesReport | None = None
    history: list[Fundamentals] = []
    index = 0
    while index < len(rows):
        filed = rows[index].filed
        # Un informe nuevo puede corregir cifras antiguas: vale siempre la última conocida.
        report: dict[str, Periods] = {concept: {} for concept in CONCEPTS}
        while index < len(rows) and rows[index].filed == filed:
            row = rows[index]
            report[row.concept][(row.start, row.end)] = row.value
            index += 1
        for concept, periods in report.items():
            known[concept].update(periods)
        found = _shares(report, filed)
        if found is not None and (shares is None or found[0] >= shares[0]):
            shares = found
        snapshot = _snapshot(known, shares, filed)
        if snapshot is not None:
            history.append(snapshot)
    return history


def latest(history: Iterable[Fundamentals], day: date) -> Fundamentals | None:
    """Lo que se sabía al cierre de `day`. El mismo día de la presentación aún no cuenta."""
    found = None
    for item in history:
        if item.filed >= day:
            break
        found = item
    return found


def _shares(report: Mapping[str, Periods], filed: date) -> SharesReport | None:
    """Acciones del periodo más reciente de un informe, declaradas o deducidas."""
    counts = {period: value for period, value in report[SHARES[0]].items() if value > 0}
    if not counts:
        # Acciones = beneficio total / beneficio por acción.
        income = report[NET_INCOME[0]]
        counts = {
            period: income[period] / eps
            for period, eps in report[EPS[0]].items()
            if abs(eps) >= MIN_EPS and income.get(period, 0.0) / eps > 0
        }
    if not counts:
        return None
    period = max(counts, key=lambda item: (item[1], item[0]))
    return period[1], filed, counts[period]


def _snapshot(
    known: Mapping[str, Periods], shares: SharesReport | None, filed: date
) -> Fundamentals | None:
    if shares is None:
        return None
    income = _pair([known[concept] for concept in NET_INCOME])
    if income is None:
        return None
    end, net_income, net_income_year_ago = income
    if abs(end - shares[0]) > MAX_SHARES_LAG:
        return None
    revenue = _pair([known[concept] for concept in REVENUE], end)
    if revenue is None or revenue[1] <= 0 or revenue[2] <= 0:
        return None
    return Fundamentals(
        filed=filed,
        period_end=end,
        revenue=revenue[1],
        revenue_year_ago=revenue[2],
        net_income=net_income,
        net_income_year_ago=net_income_year_ago,
        shares=shares[2],
        shares_filed=shares[1],
    )


def _pair(options: list[Periods], end: date | None = None) -> tuple[date, float, float] | None:
    """Últimos doce meses y los doce anteriores, los dos con el mismo criterio contable.

    Busca el concepto con el dato más reciente. Si ninguno tiene los dos periodos (el año en que
    una empresa cambia de concepto), los combina.
    """
    merged: Periods = {}
    for periods in reversed(options):
        merged.update(periods)
    if end is None:
        end = max((period[1] for period in merged), default=None)
    if end is None:
        return None
    for periods in [*options, merged]:
        now = trailing_year(periods, end)
        before = trailing_year(periods, end - YEAR)
        if now is not None and before is not None:
            return end, now, before
    return None


def trailing_year(periods: Periods, end: date) -> float | None:
    """Suma de los doce meses que acaban en `end`, o None si falta algún dato.

    Los informes trimestrales dan el acumulado del año fiscal, así que:
    doce meses = último año completo + acumulado de este año - acumulado del año pasado.
    """
    ending = {
        period[1] - period[0]: value
        for period, value in periods.items()
        if abs(period[1] - end) <= TOLERANCE
    }
    for length, value in ending.items():
        if abs(length - YEAR) <= TOLERANCE:
            return value
    # Primero el acumulado más largo: es el que empieza con el año fiscal.
    for length in sorted((item for item in ending if item < YEAR), reverse=True):
        full_year = _find(periods, end - length, YEAR)
        previous = _find(periods, end - YEAR, length)
        if full_year is not None and previous is not None:
            return full_year + ending[length] - previous
    return None


def _find(periods: Periods, end: date, length: timedelta) -> float | None:
    """Valor del periodo que acaba en `end` y dura `length`, con margen de unos días."""
    for (start, finish), value in periods.items():
        if abs(finish - end) <= TOLERANCE and abs((finish - start) - length) <= TOLERANCE:
            return value
    return None
