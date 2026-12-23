"""Explicación de cada estrategia para el panel, con los parámetros que se usan de verdad."""

from dataclasses import dataclass

from broker.capital.allocation import LONG_TERM
from broker.settings import AgentSettings
from broker.strategies.long_term.fundamental import FundamentalParams
from broker.strategies.short_term.breakout import BreakoutStrategy
from broker.strategies.short_term.trend_momentum import TrendMomentumParams, TrendMomentumStrategy


@dataclass(frozen=True)
class Backtest:
    """Resultado de 2015 a 2026, copiado de docs/AGENTE.md. Hay que actualizarlo a la vez."""

    annual_pct: float
    worst_drop_pct: float


@dataclass(frozen=True)
class StrategyInfo:
    """Lo que enseña el panel de una estrategia."""

    name: str
    sleeve: str  # parte del capital que usa: «short» o «long»
    enabled: bool
    summary: str
    idea: str
    buys: tuple[str, ...]
    sells: tuple[str, ...]
    review: str
    weakness: str
    backtest: Backtest


INDEX = Backtest(annual_pct=13.0, worst_drop_pct=-33.7)


def catalog(settings: AgentSettings) -> list[StrategyInfo]:
    """Estrategias que puede usar el agente."""
    b, m, f = settings.breakout, TrendMomentumParams(), FundamentalParams()
    return [
        StrategyInfo(
            name=BreakoutStrategy.name,
            sleeve="short",
            enabled=settings.breakout_enabled,
            summary="Compra cuando el precio supera su máximo reciente con mucho volumen.",
            idea="Si una acción rompe un techo que llevaba semanas sin superar y mucha gente la "
            "está comprando, a veces el movimiento continúa unos días.",
            buys=(
                f"El cierre supera el máximo de los últimos {b.breakout_window} días de bolsa.",
                f"El precio está por encima de su media de {b.trend_window} días.",
                f"Se negocia al menos {_number(b.min_relative_volume)} veces lo habitual.",
                f"No ha subido demasiado deprisa (RSI por debajo de {_number(b.max_rsi)}).",
            ),
            sells=(
                f"Baja {_number(b.stop_atr)} veces su movimiento diario normal (stop).",
                f"Sube {_number(b.target_atr)} veces su movimiento diario normal (objetivo).",
                f"Pasan {b.max_holding_days} días de bolsa.",
            ),
            review="Cada día, tras el cierre.",
            weakness="Muchas rupturas son falsas: el precio vuelve a caer y salta el stop.",
            backtest=Backtest(annual_pct=2.4, worst_drop_pct=-28.8),
        ),
        StrategyInfo(
            name=TrendMomentumStrategy.name,
            sleeve="short",
            enabled=settings.momentum_enabled,
            summary="Compra lo que lleva un año subiendo con fuerza.",
            idea="Las acciones que más han subido en el último año tienden a seguir subiendo "
            "durante unos meses. Es una de las pautas más estudiadas de la bolsa.",
            buys=(
                f"Ha subido un {m.min_rise * 100:.0f} % o más en 12 meses, sin contar el último.",
                f"El precio está por encima de su media de {m.trend_window} días.",
            ),
            sells=(
                f"Baja {_number(m.stop_atr)} veces su movimiento diario normal (stop).",
                f"Sube {_number(m.target_atr)} veces su movimiento diario normal (objetivo).",
                f"Pasan {m.max_holding_days} días de bolsa, unos dos meses.",
            ),
            review="El primer día de bolsa de cada mes, tras el cierre.",
            weakness="Cuando el mercado se gira, lo que más había subido suele caer más.",
            backtest=Backtest(annual_pct=2.8, worst_drop_pct=-25.9),
        ),
        StrategyInfo(
            name=LONG_TERM,
            sleeve="long",
            enabled=settings.long_term_enabled,
            summary="Compra empresas que crecen, a un precio razonable, para meses o años.",
            idea="A la larga, el precio de una acción sigue a los beneficios de la empresa. Usa "
            "los resultados que las empresas presentan a la SEC, el supervisor de Estados Unidos.",
            buys=(
                "Los ingresos crecen y el margen no empeora respecto a hace un año.",
                f"Cuesta como mucho {_number(f.max_buy_pe)} veces su beneficio anual (PER).",
                f"El precio está por encima de su media de {f.trend_window} días.",
                f"Entre las que cumplen, elige las mejores: {f.positions} como máximo y "
                f"{f.max_per_sector} por sector.",
            ),
            sells=(
                "Los ingresos caen, deja de ganar dinero o el margen se hunde.",
                f"Se vuelve demasiado cara (PER de {_number(f.max_hold_pe)}).",
                f"Cae un {f.stop_loss * 100:.0f} % desde la compra (stop).",
            ),
            review=f"Cada {f.review_days} días de bolsa, tras el cierre.",
            weakness="Los resultados se conocen tarde, cuando el precio ya suele reflejarlos.",
            backtest=Backtest(annual_pct=11.5, worst_drop_pct=-40.3),
        ),
    ]


def _number(value: float) -> str:
    """Número con coma decimal y sin ceros de más."""
    return f"{value:g}".replace(".", ",")
