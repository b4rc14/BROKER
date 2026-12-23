"""Composición histórica del S&P 500: qué empresas estaban en el índice cada día.

Sirve para que el backtest no haga trampa. Si se prueba una estrategia solo con las empresas
grandes de hoy, se eligen de antemano las que han subido (sesgo de supervivencia).

Datos de https://github.com/fja05680/sp500 (licencia MIT).
"""

import urllib.request
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from broker.data.errors import DataSourceError

# Versión exacta de los datos: así el mismo backtest da siempre el mismo resultado.
DATA_VERSION = "f4ded53582bf937f7c002fb0f27640603f8c841e"
BASE_URL = f"https://raw.githubusercontent.com/fja05680/sp500/{DATA_VERSION}"
INTERVALS_FILE = "S%26P%20500%20Ticker%20Intervals.csv"
CHANGES_FILE = "inputs/sp500_changes.csv"


@dataclass(frozen=True)
class IndexHistory:
    """Periodos en que cada empresa estuvo en el índice.

    `intervals` tiene las columnas `ticker` (el actual, con formato de Yahoo), `start` y `end`
    (primer día fuera del índice; vacío si sigue dentro).
    """

    intervals: pd.DataFrame

    def between(self, start: pd.Timestamp, end: pd.Timestamp) -> list[str]:
        """Tickers que han estado en el índice en algún momento entre las dos fechas."""
        table = self.intervals
        inside = (table["start"] <= end) & (table["end"].isna() | (table["end"] > start))
        return sorted(table.loc[inside, "ticker"].unique())

    def membership(self, ticker: str, dates: pd.DatetimeIndex) -> pd.Series:
        """Para cada fecha, si `ticker` estaba en el índice."""
        member = pd.Series(False, index=dates)
        periods = self.intervals[self.intervals["ticker"] == ticker]
        # Sin fecha de salida, sigue dentro: se pone una fecha que no llega nunca.
        ends = periods["end"].fillna(pd.Timestamp("2200-01-01"))
        for start, end in zip(periods["start"], ends, strict=True):
            member |= (dates >= start) & (dates < end)
        return member


def parse_index_history(intervals: pd.DataFrame, changes: pd.DataFrame) -> IndexHistory:
    """Une los periodos de una misma empresa aunque haya cambiado de ticker (FB → META).

    Yahoo guarda todo el histórico bajo el ticker actual, así que hay que buscarlo por él.
    """
    renamed = changes[(changes["action"] == "remove") & (changes["reason"] == "rename")]
    # Claves: (ticker, fecha). La fecha importa porque un ticker se puede reutilizar.
    renames: dict[tuple[str, pd.Timestamp], str] = {
        (ticker, day): new
        for ticker, day, new in zip(
            renamed["ticker"], renamed["date"], renamed["related"], strict=True
        )
    }
    periods = list(
        zip(intervals["ticker"], intervals["start_date"], intervals["end_date"], strict=True)
    )
    # Los periodos sin fecha de salida no se incluyen: ahí termina la cadena de cambios.
    ends: dict[tuple[str, pd.Timestamp], pd.Timestamp] = {
        (ticker, start): end for ticker, start, end in periods if pd.notna(end)
    }

    def current_ticker(ticker: str, end: pd.Timestamp | None) -> str:
        # Una empresa puede haber cambiado varias veces: se sigue la cadena hasta el final.
        while end is not None and (new := renames.get((ticker, end))) is not None:
            ticker, end = new, ends.get((new, end))
        return ticker.replace(".", "-")  # Yahoo escribe BRK-B en vez de BRK.B

    return IndexHistory(
        pd.DataFrame(
            {
                "ticker": [current_ticker(ticker, end) for ticker, _, end in periods],
                "start": intervals["start_date"],
                "end": intervals["end_date"],
            }
        )
    )


def load_index_history(folder: Path) -> IndexHistory:
    """Lee la composición histórica, descargándola a `folder` la primera vez."""
    # `keep_default_na=False`: si no, pandas leería el ticker «NA» como un dato vacío.
    intervals = pd.read_csv(_download(INTERVALS_FILE, folder), keep_default_na=False)
    changes = pd.read_csv(_download(CHANGES_FILE, folder), keep_default_na=False)
    for frame, columns in ((intervals, ("start_date", "end_date")), (changes, ("date",))):
        for column in columns:
            frame[column] = pd.to_datetime(frame[column].replace("", None))
    return parse_index_history(intervals, changes)


def _download(name: str, folder: Path) -> Path:
    """Descarga un archivo si no está ya en disco."""
    path = folder / DATA_VERSION[:8] / name.rsplit("/", 1)[-1].replace("%20", "_")
    download_once(f"{BASE_URL}/{name}", path)
    return path


def download_once(url: str, path: Path) -> None:
    """Descarga `url` en `path` si no está ya en disco."""
    if path.exists():
        return
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            content = response.read()
    except OSError as exc:
        raise DataSourceError(f"No se puede descargar {url}: {exc}") from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
