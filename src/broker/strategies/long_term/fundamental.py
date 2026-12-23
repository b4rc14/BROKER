"""Estrategia de largo plazo: empresas que crecen, a un precio razonable y en tendencia alcista.

No cumple la interfaz `Strategy`: en vez de buscar señales en los precios de cada día, revisa la
cartera entera cada cierto tiempo, a partir de los resultados publicados.
"""

from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass

import pandas as pd

from broker.data.fundamentals import Fundamentals


@dataclass(frozen=True)
class FundamentalParams:
    """Reglas fijadas ANTES de ver ningún resultado, con valores redondos y sin optimizar."""

    positions: int = 20
    # Añadido después del primer backtest para repartir el riesgo, no para ganar más.
    max_per_sector: int = 5
    review_days: int = 21  # se revisa una vez al mes
    trend_window: int = 200  # sesiones de la media que marca la tendencia de fondo
    max_buy_pe: float = 40.0  # PER máximo para comprar...
    max_hold_pe: float = 60.0  # ...y a partir del cual se vende, por valoración excesiva
    # Se vende si el margen cae por debajo de esta parte del que había hace un año.
    min_margin_ratio: float = 0.8
    # Red de seguridad ante un desplome. No está en el backtest, que solo vende en las revisiones.
    stop_loss: float = 0.35
    max_age_days: int = 200  # unos resultados más antiguos ya no dicen cómo va la empresa


@dataclass(frozen=True)
class Company:
    """Lo que se sabe de una empresa el día de la revisión."""

    fundamentals: Fundamentals
    market_value: float
    price: float
    trend: float  # media de `trend_window` sesiones (NaN si aún no hay suficientes)
    sector: str = ""  # vacío si no se conoce

    @property
    def earnings_yield(self) -> float:
        """Beneficio anual por cada dólar de valor en bolsa: el inverso del PER."""
        return self.fundamentals.net_income / self.market_value


# Un beneficio anual de más del 30 % del valor en bolsa casi siempre es un error de los datos
# (acciones declaradas en miles, varias clases de acciones…).
MAX_CREDIBLE_YIELD = 0.30


def buy_rejection(company: Company, params: FundamentalParams) -> str | None:
    """Primer motivo para no comprar, o None si cumple todas las condiciones."""
    data = company.fundamentals
    if data.net_income <= 0:
        return "no gana dinero"
    if data.revenue_growth <= 0:
        return "los ingresos no crecen"
    if data.net_margin < data.net_margin_year_ago:
        return "el margen empeora"
    if company.earnings_yield > MAX_CREDIBLE_YIELD:
        return "los datos no son creíbles"
    if company.earnings_yield < 1 / params.max_buy_pe:
        return f"PER superior a {params.max_buy_pe:g}"
    # Escrito así para que sin media (NaN) tampoco se compre.
    if not company.price > company.trend:
        return "por debajo de su tendencia"
    return None


def sell_reason(company: Company, params: FundamentalParams) -> str | None:
    """Motivo para vender una posición, o None para mantenerla.

    Es más tolerante que la compra para no entrar y salir por cambios pequeños. La tendencia no
    cuenta: una caída del precio sin peores resultados no invalida la tesis.
    """
    data = company.fundamentals
    if data.net_income <= 0:
        return "ha dejado de ganar dinero"
    if data.revenue_growth < 0:
        return "los ingresos caen"
    if data.net_margin < data.net_margin_year_ago * params.min_margin_ratio:
        return "el margen se ha deteriorado"
    if company.earnings_yield < 1 / params.max_hold_pe:
        return f"valoración excesiva (PER superior a {params.max_hold_pe:g})"
    return None


def scores(companies: Mapping[str, Company]) -> dict[str, float]:
    """Puntuación de 0 a 1: media del puesto en crecimiento de ingresos y en precio barato."""
    table = pd.DataFrame(
        {
            ticker: {
                "growth": company.fundamentals.revenue_growth,
                "yield": company.earnings_yield,
            }
            for ticker, company in sorted(companies.items())
        }
    ).T
    if table.empty:
        return {}
    # Se usa el puesto y no el valor: un crecimiento del 300 % por una compra no lo domina todo.
    score = table.rank(pct=True).mean(axis=1)
    return {str(ticker): float(value) for ticker, value in score.items()}


def rank(companies: Mapping[str, Company]) -> list[str]:
    """Ordena de mejor a peor puntuación; a igualdad, por orden alfabético."""
    points = scores(companies)
    return sorted(points, key=lambda ticker: (-points[ticker], ticker))


def levels(company: Company, params: FundamentalParams) -> tuple[float, float]:
    """Stop amplio y objetivo. El objetivo es el precio al que el PER sería excesivo."""
    return (
        company.price * (1 - params.stop_loss),
        company.price * company.earnings_yield * params.max_hold_pe,
    )


def explain(company: Company) -> list[str]:
    """Tesis de la compra, para el diario."""
    data = company.fundamentals
    return [
        f"Ingresos: {data.revenue_growth:+.1%} en un año.",
        f"Margen: {data.net_margin:.1%} (hace un año, {data.net_margin_year_ago:.1%}).",
        f"PER: {1 / company.earnings_yield:.1f}.",
        f"Precio: {company.price / company.trend - 1:+.1%} sobre su media de fondo.",
        f"Resultados hasta el {data.period_end}, presentados el {data.filed}.",
    ]


def choose_portfolio(
    companies: Mapping[str, Company], held: Collection[str], params: FundamentalParams
) -> list[str]:
    """Cartera tras una revisión: lo que sigue cumpliendo y, en los huecos, lo mejor de lo nuevo.

    `companies` solo incluye las que se pueden tener ese día y con resultados recientes. Una
    posición que no esté ahí se vende: ya no se puede comprobar su tesis.

    El límite por sector solo frena compras: no obliga a vender lo que sigue cumpliendo. Las
    empresas sin sector conocido no cuentan para él.
    """
    kept = [
        ticker
        for ticker in sorted(held)
        if ticker in companies and sell_reason(companies[ticker], params) is None
    ]
    candidates = {
        ticker: company
        for ticker, company in companies.items()
        if ticker not in kept and buy_rejection(company, params) is None
    }
    chosen = list(kept)
    sectors = Counter(companies[ticker].sector for ticker in kept)
    for ticker in rank(candidates):
        if len(chosen) >= params.positions:
            break
        sector = companies[ticker].sector
        if sector and sectors[sector] >= params.max_per_sector:
            continue
        sectors[sector] += 1
        chosen.append(ticker)
    return chosen
