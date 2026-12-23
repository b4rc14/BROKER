"""Resultados de las empresas desde la SEC (EDGAR), con caché en disco.

La SEC identifica a cada empresa con un número (CIK), no con el ticker. La correspondencia sale de
https://github.com/jadchaar/sec-cik-mapper (licencia MIT), que guarda también versiones antiguas:
sin ellas faltarían las empresas que ya no cotizan y el backtest tendría sesgo de supervivencia.
"""

import gzip
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from broker.data.errors import DataSourceError
from broker.data.fundamentals import FACT_COLUMNS, parse_company_facts

logger = logging.getLogger(__name__)

# De la más reciente (febrero de 2025) a la más antigua (diciembre de 2021): manda la primera.
MAPPING_VERSIONS = (
    "7883b83389836f9bba9bdfe53031467235746334",
    "582e36cf6a54f4a5101a4b203a1ce7e13a10d595",
    "a7b0608a56d083270f99f7a080b1542304658e06",
    "e58c70f6d75f83bd0f2c347b7162a1b6b3d87df5",
)
MAPPING_URL = (
    "https://raw.githubusercontent.com/jadchaar/sec-cik-mapper/"
    "{version}/mappings/stocks/ticker_to_cik.json"
)
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
# Identifica al programa sin datos personales. La SEC recomienda añadir un correo de contacto.
USER_AGENT = "broker-research-client/0.1"
# La SEC permite 10 peticiones por segundo; se usan la mitad.
MIN_INTERVAL = 0.2


class SecFactsSource:
    """Datos XBRL de cada empresa. Se puede usar desde varios hilos."""

    def __init__(
        self, cache_dir: Path, *, max_age: timedelta | None = None, user_agent: str = USER_AGENT
    ) -> None:
        """`max_age`: antigüedad a partir de la cual se vuelve a descargar (None = nunca)."""
        self._cache_dir = cache_dir
        self._max_age = max_age
        self._user_agent = user_agent
        self._lock = threading.Lock()
        self._next_request = 0.0
        self._ciks: dict[str, str] | None = None

    def get_facts(self, ticker: str) -> pd.DataFrame:
        """Tabla con `FACT_COLUMNS`. Lanza `DataSourceError` si no hay datos."""
        cik = self._cik_table().get(ticker)
        if cik is None:
            raise DataSourceError(f"No se conoce el número de la SEC de '{ticker}'.")
        path = self._cache_dir / f"{cik}.csv"
        if not self._is_fresh(path):
            facts = parse_company_facts(self._download(FACTS_URL.format(cik=cik)))
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            # Primero a otro archivo: si se corta a medias, no queda una caché incompleta.
            temporary = path.with_suffix(f".{threading.get_ident()}.tmp")
            facts.to_csv(temporary, index=False)
            temporary.replace(path)
        frame = pd.read_csv(path)
        if frame.empty:
            raise DataSourceError(f"La SEC no tiene resultados de '{ticker}'.")
        for column in ("start", "end", "filed"):
            frame[column] = [date.fromisoformat(value) for value in frame[column]]
        return frame[list(FACT_COLUMNS)]

    def _is_fresh(self, path: Path) -> bool:
        if not path.exists():
            return False
        return self._max_age is None or (
            time.time() - path.stat().st_mtime < self._max_age.total_seconds()
        )

    def _cik_table(self) -> dict[str, str]:
        with self._lock:
            if self._ciks is None:
                table: dict[str, str] = {}
                for version in MAPPING_VERSIONS:
                    path = self._cache_dir / f"ciks-{version[:8]}.json"
                    if not path.exists():
                        self._cache_dir.mkdir(parents=True, exist_ok=True)
                        data = self._request(MAPPING_URL.format(version=version))
                        path.write_text(json.dumps(data), encoding="utf-8")
                    for ticker, cik in json.loads(path.read_text(encoding="utf-8")).items():
                        # Se usa como nombre de archivo y en una dirección: solo cifras.
                        if str(cik).isdigit():
                            table.setdefault(ticker.replace(".", "-"), str(cik).zfill(10))
                self._ciks = table
            return self._ciks

    def _download(self, url: str) -> Any:
        """Descarga de la SEC respetando su ritmo máximo entre todos los hilos."""
        with self._lock:
            wait = self._next_request - time.monotonic()
            self._next_request = max(time.monotonic(), self._next_request) + MIN_INTERVAL
        if wait > 0:
            time.sleep(wait)
        return self._request(url)

    def _request(self, url: str) -> Any:
        headers = {"User-Agent": self._user_agent, "Accept-Encoding": "gzip"}
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                body = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
            return json.loads(body)
        except (OSError, ValueError, urllib.error.URLError) as exc:
            raise DataSourceError(f"No se ha podido descargar {url}: {exc}") from exc
