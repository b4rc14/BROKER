"""Líderes mundiales: las empresas grandes de muchos países que más están subiendo.

- Solo cuentan las que más dinero mueven cada día: 100 del S&P 500 y 50 extranjeras.
- Una vez al mes se compran como mucho dos: las que más han subido en un año y siguen en tendencia
  alcista, hasta llenar 24 huecos y con topes por sector y por país.
- Se vende cuando se gana un 50 % o, si no llega, a los dos años.
- El dinero que no está en acciones va a un fondo del S&P 500.
"""

from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass

import pandas as pd

HOME = "EE. UU."


@dataclass(frozen=True)
class LeadersParams:
    """Reglas elegidas con 2005-2014 y fijadas antes de mirar los demás años (docs/LIDERES.md)."""

    positions: int = 24
    buys_per_review: int = 2
    max_per_sector: int = 5
    max_home: int = 16  # empresas de EE. UU.
    max_per_country: int = 2  # de cada uno de los demás países
    most_traded_home: int = 100
    most_traded_abroad: int = 50
    money_window: int = 126  # medio año, para que un día suelto no cambie la lista
    review_days: int = 21  # se compra una vez al mes
    trend_window: int = 200
    year: int = 252
    # El último mes no cuenta: lo que más ha subido en un mes suele corregir al siguiente.
    skip: int = 21
    target: float | None = 0.50
    max_days: int = 504


@dataclass(frozen=True)
class Profile:
    """Dónde encaja una empresa en los topes de la cartera."""

    country: str
    sector: str  # vacío si no se conoce: entonces no cuenta para el tope


def most_traded(
    money: pd.DataFrame,
    members: pd.DataFrame,
    profiles: Mapping[str, Profile],
    params: LeadersParams,
) -> pd.DataFrame:
    """Qué empresas están cada día entre las que más dinero mueven, dentro y fuera de EE. UU.

    `money` son los dólares negociados y `members` si ese día se podía comprar: las demás no
    ocupan sitio en la lista. Se compara por separado porque las extranjeras se negocian sobre todo
    en su país y en Nueva York mueven mucho menos.
    """
    usual = money.rolling(params.money_window, min_periods=params.money_window - 26).median()
    usual = usual.where(members)
    home = [ticker for ticker in money if profiles[str(ticker)].country == HOME]
    abroad = usual.drop(columns=home).rank(axis=1, ascending=False) <= params.most_traded_abroad
    inside = usual[home].rank(axis=1, ascending=False) <= params.most_traded_home
    return pd.concat([inside, abroad], axis=1)[list(money.columns)]


def leader_scores(closes: pd.DataFrame, params: LeadersParams) -> pd.DataFrame:
    """Subida del último año al cierre de cada día. Vacía si la empresa no se puede comprar."""
    trend = closes.rolling(params.trend_window, min_periods=params.trend_window - 10).mean()
    gain = closes.shift(params.skip) / closes.shift(params.year) - 1
    return gain.where((closes > trend) & (gain > 0))


def choose_leaders(
    ranking: Collection[str],
    held: Collection[str],
    profiles: Mapping[str, Profile],
    params: LeadersParams,
) -> list[str]:
    """Empresas que se compran en esta revisión, de mejor a peor, sin pasarse de los topes.

    `ranking` son las candidatas ya ordenadas y `held` lo que se va a mantener en cartera.
    """
    sectors = Counter(profiles[ticker].sector for ticker in held)
    countries = Counter(profiles[ticker].country for ticker in held)
    room = min(params.buys_per_review, params.positions - len(held))
    chosen: list[str] = []
    for ticker in ranking:
        if len(chosen) >= room:
            break
        profile = profiles[ticker]
        limit = params.max_home if profile.country == HOME else params.max_per_country
        if countries[profile.country] >= limit:
            continue
        if profile.sector and sectors[profile.sector] >= params.max_per_sector:
            continue
        chosen.append(ticker)
        countries[profile.country] += 1
        sectors[profile.sector] += 1
    return chosen
