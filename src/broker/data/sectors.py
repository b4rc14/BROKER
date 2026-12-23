"""Sector de cada empresa del S&P 500, para no concentrar la cartera en uno solo.

Datos de https://github.com/datasets/s-and-p-500-companies, que salen del artículo de Wikipedia
«List of S&P 500 companies» (licencia CC BY-SA 4.0). Por eso se descargan y no se copian aquí.
"""

from pathlib import Path

import pandas as pd

from broker.data.universe import download_once

# Versión exacta, para que el mismo backtest dé siempre el mismo resultado.
DATA_VERSION = "286a5b556d260bf5a23755c213080803f8184633"
URL = (
    "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/"
    f"{DATA_VERSION}/data/constituents.csv"
)


def load_sectors(folder: Path) -> dict[str, str]:
    """Sector de cada ticker. Solo están las empresas que siguen en el índice."""
    path = folder / f"sectors-{DATA_VERSION[:8]}.csv"
    download_once(URL, path)
    # `keep_default_na=False`: si no, pandas leería el ticker «NA» como un dato vacío.
    table = pd.read_csv(path, keep_default_na=False)
    tickers = table["Symbol"].str.replace(".", "-", regex=False)  # formato de Yahoo
    return dict(zip(tickers, table["GICS Sector"], strict=True))
