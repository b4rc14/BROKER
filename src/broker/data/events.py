"""Noticias y próximos eventos de una empresa."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol

import yfinance as yf

from broker.data.errors import DataSourceError

logger = logging.getLogger(__name__)

# Los titulares vienen de fuera: se recortan para no guardar textos enormes.
MAX_TITLE_LENGTH = 200


@dataclass(frozen=True)
class Headline:
    """Titular de una noticia."""

    title: str
    published: date


@dataclass(frozen=True)
class CompanyEvents:
    """Noticias recientes y próxima presentación de resultados (None si no se conoce)."""

    headlines: tuple[Headline, ...] = ()
    next_earnings: date | None = None


class EventSource(Protocol):
    """Cualquier fuente de noticias y eventos."""

    def get_events(self, ticker: str, today: date) -> CompanyEvents:
        """Devuelve los eventos de `ticker`. Lanza `DataSourceError` si no se pueden obtener."""
        ...


def parse_headlines(raw: list[Any]) -> tuple[Headline, ...]:
    """Extrae los titulares de la respuesta de Yahoo, ignorando los que vengan mal formados."""
    headlines: list[Headline] = []
    for item in raw:
        try:
            content = item["content"]
            published = datetime.fromisoformat(content["pubDate"]).date()
            title = " ".join(str(content["title"]).split())[:MAX_TITLE_LENGTH]
        except (KeyError, TypeError, ValueError):
            continue
        headlines.append(Headline(title, published))
    return tuple(headlines)


def parse_next_earnings(calendar: Mapping[str, Any], today: date) -> date | None:
    """Primera fecha de resultados que no ha pasado todavía."""
    dates = calendar.get("Earnings Date") or []
    upcoming = [day for day in dates if isinstance(day, date) and day >= today]
    return min(upcoming, default=None)


class YahooEventSource:
    """Noticias y fechas de resultados de Yahoo Finance. Cumple `EventSource`."""

    def get_events(self, ticker: str, today: date) -> CompanyEvents:
        """Descarga los titulares y la próxima fecha de resultados."""
        try:
            asset = yf.Ticker(ticker)
            return CompanyEvents(
                headlines=parse_headlines(asset.news or []),
                next_earnings=parse_next_earnings(asset.calendar or {}, today),
            )
        except Exception as exc:  # yfinance puede lanzar errores de muchos tipos
            raise DataSourceError(f"No hay eventos de '{ticker}': {exc}") from exc
