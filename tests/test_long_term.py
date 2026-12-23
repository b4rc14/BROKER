"""Tests de los datos de resultados y de la estrategia de largo plazo."""

from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from broker.data.fundamentals import (
    Fundamentals,
    fundamentals_history,
    latest,
    parse_company_facts,
)
from broker.data.market_value import shares_today
from broker.data.sectors import DATA_VERSION, load_sectors
from broker.strategies.long_term.fundamental import (
    Company,
    FundamentalParams,
    buy_rejection,
    choose_portfolio,
    rank,
    sell_reason,
)

PARAMS = FundamentalParams()


def fact(start: str, end: str, filed: str, value: float) -> dict[str, Any]:
    return {"start": start, "end": end, "filed": filed, "val": value, "form": "10-Q"}


def company_facts(revenue: list[dict[str, Any]], concept: str = "Revenues") -> dict[str, Any]:
    """Respuesta de la SEC con ingresos, un beneficio del 10 % y 100 acciones."""
    income = [item | {"val": item["val"] / 10} for item in revenue]
    shares = [item | {"val": 100} for item in revenue]
    return {
        "facts": {
            "us-gaap": {
                concept: {"units": {"USD": revenue}},
                "NetIncomeLoss": {"units": {"USD": income}},
                "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": shares}},
            }
        }
    }


# Años fiscales 2022 y 2023 completos y el primer semestre de 2024 con el de 2023 al lado.
REPORTS = [
    fact("2022-01-01", "2022-12-31", "2023-02-10", 1000),
    fact("2023-01-01", "2023-12-31", "2024-02-10", 1200),
    fact("2022-01-01", "2022-06-30", "2022-08-01", 450),
    fact("2023-01-01", "2023-06-30", "2024-08-01", 500),
    fact("2024-01-01", "2024-06-30", "2024-08-01", 700),
    fact("2024-04-01", "2024-06-30", "2024-08-01", 380),  # solo el trimestre: no confunde
]


def test_trailing_twelve_months_from_accumulated_figures() -> None:
    history = fundamentals_history(parse_company_facts(company_facts(REPORTS)))
    annual, half_year = history[-2:]
    assert (annual.filed, annual.revenue, annual.revenue_year_ago) == (
        date(2024, 2, 10),
        1200,
        1000,
    )
    # 1200 del año completo + 700 de este semestre - 500 del mismo semestre del año pasado.
    assert half_year.revenue == 1400
    assert half_year.revenue_year_ago == 1000 + 500 - 450
    assert half_year.net_income == pytest.approx(140)


def test_results_are_not_known_before_they_are_filed() -> None:
    history = fundamentals_history(parse_company_facts(company_facts(REPORTS)))
    for day, revenue in (("2024-02-10", None), ("2024-02-11", 1200), ("2024-08-01", 1200)):
        found = latest(history, date.fromisoformat(day))
        assert (found.revenue if found else None) == revenue
    assert latest(history, date(2024, 8, 2)) == history[-1]


def test_corrected_figures_only_count_from_the_correction() -> None:
    fixed = [*REPORTS[:2], fact("2023-01-01", "2023-12-31", "2024-05-01", 1100)]
    history = fundamentals_history(parse_company_facts(company_facts(fixed)))
    assert [item.revenue for item in history] == [1200, 1100]


def test_company_that_changes_the_name_of_its_revenue() -> None:
    raw = company_facts(REPORTS[:1], "SalesRevenueNet")
    new = company_facts(REPORTS[1:2], "RevenueFromContractWithCustomerExcludingAssessedTax")
    for concept, content in new["facts"]["us-gaap"].items():
        units = raw["facts"]["us-gaap"].setdefault(concept, {"units": {}})["units"]
        for unit, items in content["units"].items():
            units[unit] = units.get(unit, []) + items
    (item,) = fundamentals_history(parse_company_facts(raw))
    assert (item.revenue, item.revenue_year_ago) == (1200, 1000)


def test_malformed_facts_are_ignored() -> None:
    raw = company_facts(REPORTS[:2])
    raw["facts"]["us-gaap"]["Revenues"]["units"]["USD"] += [
        {"end": "2024-01-01"},
        fact("x", "y", "z", 1),
    ]
    assert len(fundamentals_history(parse_company_facts(raw))) == 1
    assert fundamentals_history(parse_company_facts({})) == []


def test_shares_are_deduced_from_earnings_per_share() -> None:
    raw = company_facts(REPORTS[:2])
    concepts = raw["facts"]["us-gaap"]
    del concepts["WeightedAverageNumberOfDilutedSharesOutstanding"]
    assert fundamentals_history(parse_company_facts(raw)) == []
    eps = [item | {"val": 0.5} for item in REPORTS[:2]]
    concepts["EarningsPerShareDiluted"] = {"units": {"USD/shares": eps}}
    (item,) = fundamentals_history(parse_company_facts(raw))
    assert item.shares == 240  # 120 de beneficio entre 0,50 por acción


def test_shares_are_adjusted_only_by_later_splits() -> None:
    days = pd.DatetimeIndex(["2024-01-02", "2024-06-10", "2025-01-02"])
    splits = pd.Series([2.0, 10.0, 1.0], index=days)
    assert shares_today(100, date(2024, 2, 10), splits) == 1000


def company(
    *,
    revenue: float = 1100,
    income: float = 110,
    income_before: float = 100,
    value: float = 2200,
    price: float = 50,
) -> Company:
    """Empresa que cumple todo: crece un 10 %, mantiene el margen, PER 20 y tendencia alcista."""
    data = Fundamentals(
        filed=date(2024, 2, 10),
        period_end=date(2023, 12, 31),
        revenue=revenue,
        revenue_year_ago=1000,
        net_income=income,
        net_income_year_ago=income_before,
        shares=100,
        shares_filed=date(2024, 2, 10),
    )
    return Company(data, market_value=value, price=price, trend=45)


@pytest.mark.parametrize(
    ("item", "buy", "sell"),
    [
        (company(), None, None),
        (company(income=-5), "no gana dinero", "ha dejado de ganar dinero"),
        (company(revenue=900), "los ingresos no crecen", "los ingresos caen"),
        # El margen baja un poco: no se compra, pero lo que se tiene se mantiene.
        (company(income=100), "el margen empeora", None),
        (company(income=80), "el margen empeora", "el margen se ha deteriorado"),
        (company(value=5500), "PER superior a 40", None),
        (company(value=7000), "PER superior a 40", "valoración excesiva (PER superior a 60)"),
        (company(value=100), "los datos no son creíbles", None),
        # Que baje el precio sin peores resultados no invalida la tesis.
        (company(price=40), "por debajo de su tendencia", None),
        (replace(company(), trend=float("nan")), "por debajo de su tendencia", None),
    ],
)
def test_rules(item: Company, buy: str | None, sell: str | None) -> None:
    assert buy_rejection(item, PARAMS) == buy
    assert sell_reason(item, PARAMS) == sell


def test_portfolio_keeps_what_still_qualifies_and_fills_the_gaps() -> None:
    companies = {
        "KEEP": company(price=40),  # ya no se compraría, pero se mantiene
        "SELL": company(income=-5),
        "BEST": company(revenue=1500, income=150, value=1500),
        "GOOD": company(revenue=1200, income=120, value=2000),
        "WORST": company(value=4000),
    }
    assert rank({t: companies[t] for t in ("WORST", "GOOD", "BEST")}) == ["BEST", "GOOD", "WORST"]
    chosen = choose_portfolio(companies, ["SELL", "KEEP", "GONE"], replace(PARAMS, positions=3))
    assert chosen == ["KEEP", "BEST", "GOOD"]
    assert choose_portfolio({}, ["GONE"], PARAMS) == []


def test_old_results_are_not_used_as_new() -> None:
    history = fundamentals_history(parse_company_facts(company_facts(REPORTS)))
    assert date(2024, 8, 2) - history[-1].period_end < timedelta(days=PARAMS.max_age_days)


def test_sector_limit_only_stops_new_purchases() -> None:
    def in_sector(sector: str, revenue: float) -> Company:
        # Mismo margen y mismo PER: solo cambia el crecimiento.
        item = company(revenue=revenue, income=revenue / 10, value=revenue * 2)
        return replace(item, sector=sector)

    companies = {
        "OIL1": in_sector("Energy", 1600),
        "OIL2": in_sector("Energy", 1500),
        "OIL3": in_sector("Energy", 1400),
        "BANK": in_sector("Financials", 1300),
        "NEW1": in_sector("", 1200),
        "NEW2": in_sector("", 1100),
    }
    params = replace(PARAMS, positions=5, max_per_sector=1)
    assert choose_portfolio(companies, [], params) == ["OIL1", "BANK", "NEW1", "NEW2"]
    # Lo que ya se tiene se mantiene aunque supere el límite, y ocupa el sitio de otras.
    assert choose_portfolio(companies, ["OIL2", "OIL3"], params) == [
        *("OIL2", "OIL3", "BANK", "NEW1", "NEW2")
    ]


def test_sectors_use_yahoo_tickers(tmp_path: Path) -> None:
    text = "Symbol,Security,GICS Sector\nBRK.B,Berkshire,Financials\nNA,Prueba,Energy\n"
    (tmp_path / f"sectors-{DATA_VERSION[:8]}.csv").write_text(text, encoding="utf-8")
    assert load_sectors(tmp_path) == {"BRK-B": "Financials", "NA": "Energy"}
