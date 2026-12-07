"""Indicadores técnicos sobre series de precios diarios."""

import pandas as pd


def sma(series: pd.Series, window: int) -> pd.Series:
    """Media móvil simple de los últimos `window` días."""
    _check_window(window)
    return series.rolling(window=window, min_periods=window).mean()


def rolling_high(series: pd.Series, window: int) -> pd.Series:
    """Máximo de los `window` días anteriores, sin contar el día actual."""
    _check_window(window)
    return series.shift(1).rolling(window=window, min_periods=window).max()


def rsi(close: pd.Series, window: int = 14) -> pd.Series:
    """Índice de fuerza relativa (RSI) de Wilder, entre 0 y 100."""
    _check_window(window)
    change = close.diff()
    gain = change.clip(lower=0)
    loss = -change.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / window, min_periods=window, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / window, min_periods=window, adjust=False).mean()

    result = 100 - 100 / (1 + avg_gain / avg_loss)
    # Sin pérdidas en el periodo el RSI es 100; sin movimiento, 50.
    result = result.mask(avg_loss == 0, 100.0)
    return result.mask((avg_gain == 0) & (avg_loss == 0), 50.0)


def atr(prices: pd.DataFrame, window: int = 14) -> pd.Series:
    """Rango verdadero medio (ATR) de Wilder: cuánto se mueve el precio en un día normal."""
    _check_window(window)
    previous_close = prices["close"].shift(1)
    true_range = pd.concat(
        [
            prices["high"] - prices["low"],
            (prices["high"] - previous_close).abs(),
            (prices["low"] - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return true_range.ewm(alpha=1 / window, min_periods=window, adjust=False).mean()


def relative_volume(volume: pd.Series, window: int = 20) -> pd.Series:
    """Volumen del día dividido entre la media de los `window` días anteriores."""
    average = sma(volume.shift(1), window)
    return volume / average


def _check_window(window: int) -> None:
    if window < 1:
        raise ValueError(f"La ventana tiene que ser de al menos 1 día (recibido: {window}).")
