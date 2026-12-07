"""Lista de acciones que vigila el agente."""

from pathlib import Path

DEFAULT_WATCHLIST = Path("config/watchlist.txt")


def load_watchlist(path: Path = DEFAULT_WATCHLIST) -> list[str]:
    """Lee los tickers del archivo: uno por línea, sin líneas vacías ni comentarios (#)."""
    tickers: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        ticker = line.split("#", 1)[0].strip().upper()
        if ticker and ticker not in tickers:
            tickers.append(ticker)
    if not tickers:
        raise ValueError(f"La lista de seguimiento {path} está vacía.")
    return tickers
