"""Perfiles de riesgo: los límites que se aplican a cada orden."""

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class RiskProfile:
    """Límites de un perfil. Los porcentajes son fracciones del capital (0.01 = 1 %)."""

    name: str
    risk_per_trade: float  # pérdida máxima de una operación si salta el stop
    max_position_pct: float  # peso máximo de un activo en la cartera
    max_exposure_pct: float  # parte máxima del capital que puede estar invertida
    max_open_positions: int
    max_buys_per_day: int
    max_stop_distance_pct: float  # distancia máxima entre la entrada y el stop
    max_daily_loss_pct: float  # al alcanzarla no se compra más hasta el día siguiente
    max_weekly_loss_pct: float  # al alcanzarla no se compra más hasta la semana siguiente
    min_score: float  # puntuación mínima del análisis (0 a 10)

    def __post_init__(self) -> None:
        """Rechaza cualquier perfil que supere los topes duros, venga de donde venga."""
        limits = {
            "risk_per_trade": HARD_MAX_RISK_PER_TRADE,
            "max_position_pct": HARD_MAX_POSITION_PCT,
            "max_exposure_pct": HARD_MAX_EXPOSURE_PCT,
            "max_daily_loss_pct": HARD_MAX_DAILY_LOSS_PCT,
            "max_weekly_loss_pct": HARD_MAX_WEEKLY_LOSS_PCT,
        }
        for field, hard_limit in limits.items():
            value = getattr(self, field)
            if not 0 < value <= hard_limit:
                raise ValueError(
                    f"Perfil '{self.name}': {field}={value} fuera del tope duro (0, {hard_limit}]."
                )


# Topes duros: ningún perfil puede superarlos. Solo se cambian editando este archivo.
HARD_MAX_RISK_PER_TRADE = 0.02
HARD_MAX_POSITION_PCT = 0.25
HARD_MAX_EXPOSURE_PCT = 1.0  # 100 % = nunca hay apalancamiento
HARD_MAX_DAILY_LOSS_PCT = 0.05
HARD_MAX_WEEKLY_LOSS_PCT = 0.10

PROFILES: dict[str, RiskProfile] = {
    profile.name: profile
    for profile in (
        RiskProfile(
            name="conservative",
            risk_per_trade=0.005,
            max_position_pct=0.08,
            max_exposure_pct=0.50,
            max_open_positions=6,
            max_buys_per_day=2,
            max_stop_distance_pct=0.08,
            max_daily_loss_pct=0.01,
            max_weekly_loss_pct=0.03,
            min_score=6.5,
        ),
        # Los límites del moderado son los supuestos del backtest (1 % de riesgo, 10 posiciones),
        # para que los resultados en simulado se puedan comparar con él.
        RiskProfile(
            name="moderate",
            risk_per_trade=0.01,
            max_position_pct=0.10,
            max_exposure_pct=0.90,
            max_open_positions=10,
            max_buys_per_day=4,
            max_stop_distance_pct=0.12,
            max_daily_loss_pct=0.02,
            max_weekly_loss_pct=0.05,
            min_score=6.0,
        ),
        RiskProfile(
            name="aggressive",
            risk_per_trade=0.02,
            max_position_pct=0.20,
            max_exposure_pct=1.0,
            max_open_positions=12,
            max_buys_per_day=6,
            max_stop_distance_pct=0.20,
            max_daily_loss_pct=0.04,
            max_weekly_loss_pct=0.08,
            min_score=5.5,
        ),
    )
}


def long_term_profile(profile: RiskProfile) -> RiskProfile:
    """Límites para largo plazo: más posiciones, más pequeñas y con el stop mucho más lejos.

    Los porcentajes se aplican sobre la parte de largo plazo. La exposición y las pérdidas que
    frenan las compras son las del perfil elegido, y los topes duros también se comprueban aquí.
    """
    return replace(
        profile,
        max_position_pct=0.05,
        max_open_positions=20,
        max_buys_per_day=20,  # la primera cartera se compra entera en un día
        max_stop_distance_pct=0.35,
        risk_per_trade=0.02,  # 5 % de peso con un stop al 35 % arriesga un 1,75 %
    )
