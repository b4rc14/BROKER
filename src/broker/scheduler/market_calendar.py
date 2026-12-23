"""Calendario de la bolsa de Nueva York (NYSE): sesiones, festivos y cierres anticipados.

Los festivos se calculan con reglas, así que no hay que actualizar una lista cada año. No
incluye cierres excepcionales (p. ej. un funeral de Estado): esos días no llegan
cotizaciones nuevas y el agente no opera.
"""

from datetime import date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")
OPEN_TIME = time(9, 30)
CLOSE_TIME = time(16, 0)
EARLY_CLOSE_TIME = time(13, 0)

MONDAY, THURSDAY, SATURDAY, SUNDAY = 0, 3, 5, 6


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """El n-ésimo día de la semana del mes (p. ej. el tercer lunes de enero)."""
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _easter(year: int) -> date:
    """Domingo de Pascua (algoritmo gregoriano anónimo), para situar el Viernes Santo."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def _observed(day: date) -> date:
    """Un festivo en sábado se celebra el viernes, y en domingo, el lunes."""
    if day.weekday() == SATURDAY:
        return day - timedelta(days=1)
    if day.weekday() == SUNDAY:
        return day + timedelta(days=1)
    return day


@lru_cache
def holidays(year: int) -> frozenset[date]:
    """Días del año en que la bolsa no abre (además de los fines de semana)."""
    last_may = date(year, 5, 31)
    days = {
        _nth_weekday(year, 1, MONDAY, 3),  # Martin Luther King
        _nth_weekday(year, 2, MONDAY, 3),  # Presidents' Day
        _easter(year) - timedelta(days=2),  # Viernes Santo
        last_may - timedelta(days=last_may.weekday()),  # Memorial Day: último lunes de mayo
        _observed(date(year, 6, 19)),  # Juneteenth
        _observed(date(year, 7, 4)),  # Independencia
        _nth_weekday(year, 9, MONDAY, 1),  # Labor Day
        _nth_weekday(year, 11, THURSDAY, 4),  # Acción de Gracias
        _observed(date(year, 12, 25)),  # Navidad
    }
    # Excepción de la NYSE: si Año Nuevo cae en sábado, el viernes anterior sí se abre.
    new_year = date(year, 1, 1)
    if new_year.weekday() != SATURDAY:
        days.add(_observed(new_year))
    return frozenset(days)


def is_session(day: date) -> bool:
    """Indica si la bolsa abre ese día."""
    return day.weekday() < SATURDAY and day not in holidays(day.year)


def session_open(day: date) -> datetime:
    """Hora de apertura de una sesión."""
    return datetime.combine(day, OPEN_TIME, NEW_YORK)


def session_close(day: date) -> datetime:
    """Hora de cierre. Cierran antes el 3 de julio, el 24 de diciembre y el Black Friday."""
    black_friday = _nth_weekday(day.year, 11, THURSDAY, 4) + timedelta(days=1)
    early = day == black_friday or (day.month, day.day) in ((7, 3), (12, 24))
    return datetime.combine(day, EARLY_CLOSE_TIME if early else CLOSE_TIME, NEW_YORK)


def previous_session(day: date) -> date:
    """Última sesión anterior a `day`."""
    day -= timedelta(days=1)
    while not is_session(day):
        day -= timedelta(days=1)
    return day


def sessions_held(first: date, last: date) -> int:
    """Sesiones entre dos fechas, contando ambas (el día de la compra es el primero)."""
    days = (first + timedelta(days=n) for n in range((last - first).days + 1))
    return sum(is_session(day) for day in days)
