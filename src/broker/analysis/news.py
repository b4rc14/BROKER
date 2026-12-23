"""Evaluación de noticias y eventos próximos con reglas fijas."""

import re
from dataclasses import dataclass
from datetime import date, timedelta

from broker.data.events import CompanyEvents

NEWS_WINDOW_DAYS = 7
# Con resultados tan cerca, el precio puede saltar por encima del stop de un día para otro.
EARNINGS_BLACKOUT_DAYS = 3
POINTS_PER_ALERT = 2.5

# Palabras que suelen acompañar a malas noticias. Es un filtro sencillo a propósito: siempre
# da el mismo resultado y el texto (contenido externo, no fiable) nunca se interpreta.
ALERT_WORDS = re.compile(
    r"\b(bankruptcy|fraud|lawsuits?|sued|sues|probe|investigation|subpoena|recalls?|restatement|"
    r"downgraded?|downgrades|plunges?|plummets?|layoffs|data breach|guidance cut|cuts guidance|"
    r"profit warning|delisting|resigns)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NewsAssessment:
    """Puntuación de las noticias (0 a 10), veto si lo hay y explicación."""

    score: float
    veto: str | None
    detail: str


def assess_news(events: CompanyEvents | None, today: date) -> NewsAssessment:
    """Valora los eventos. Sin datos la puntuación es neutra (5): ni ayuda ni penaliza."""
    if events is None:
        return NewsAssessment(5.0, None, "noticias no disponibles")

    veto = None
    if events.next_earnings is not None:
        days_left = (events.next_earnings - today).days
        if 0 <= days_left <= EARNINGS_BLACKOUT_DAYS:
            veto = f"presenta resultados el {events.next_earnings}"

    oldest = today - timedelta(days=NEWS_WINDOW_DAYS)
    recent = [item for item in events.headlines if item.published >= oldest]
    alerts = [item for item in recent if ALERT_WORDS.search(item.title)]
    detail = f"{len(recent)} noticias recientes, {len(alerts)} con palabras de alerta"
    if alerts:
        detail += f" (p. ej. «{alerts[0].title}»)"
    return NewsAssessment(max(0.0, 10.0 - POINTS_PER_ALERT * len(alerts)), veto, detail)
