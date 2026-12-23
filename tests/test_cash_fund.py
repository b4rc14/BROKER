"""Tests del fondo donde se guarda el dinero que no está en acciones."""

import pandas as pd
import pytest

from broker.backtest.cash_fund import CashFund, monthly_uptrend
from broker.backtest.engine import BacktestConfig, run_backtest

DAYS = pd.bdate_range("2026-01-05", periods=8, name="date")
CONFIG = BacktestConfig(max_positions=1, risk_per_trade=1.0, commission_rate=0, slippage_rate=0)


class BuyOnThirdDay:
    """Compra con todo el dinero en la cuarta sesión y vende por plazo dos sesiones después."""

    name = "fake"
    max_holding_days = 2

    def signals(self, prices: pd.DataFrame) -> pd.DataFrame:
        entry = [index == 2 for index in range(len(prices))]
        return pd.DataFrame({"entry": entry, "stop": 1.0, "target": 900.0}, index=prices.index)


def _frame(values: list[float]) -> pd.DataFrame:
    close = pd.Series(values, index=DAYS, dtype=float)
    return pd.DataFrame(
        {"open": close, "high": close, "low": close, "close": close, "volume": 1000.0}
    )


FLAT = _frame([100.0] * 8)
GROWS = _frame([100, 100, 110, 110, 110, 110, 110, 121])


def _run(choice: list[str], config: BacktestConfig = CONFIG, trade: bool = True) -> pd.Series:
    fund = CashFund({"UP": GROWS, "SAFE": FLAT}, pd.Series(choice, index=DAYS), min_cash=0.1)
    eligible = {"AAA": pd.Series(trade, index=DAYS)}
    return run_backtest({"AAA": FLAT}, BuyOnThirdDay(), config, eligible, fund).equity


def test_idle_money_grows_and_a_minimum_stays_in_cash() -> None:
    equity = _run(["UP"] * 8, trade=False)
    # Se decide el primer día y se compra el segundo: 9.000 suben un 10 % y 1.000 siguen quietos.
    assert equity.iloc[1] == pytest.approx(10_000)
    assert equity.iloc[2] == pytest.approx(10_900)


def test_fund_is_sold_to_buy_stocks_and_bought_back_later() -> None:
    fund = CashFund({"UP": GROWS}, pd.Series("UP", index=DAYS))
    result = run_backtest({"AAA": FLAT}, BuyOnThirdDay(), CONFIG, cash_fund=fund)
    # 10.900 disponibles: 109 acciones a 100, aunque en efectivo solo hubiera 1.000.
    assert result.trades["shares"].tolist() == [109]
    assert result.stocks_pct.iloc[3] == pytest.approx(100)
    # Tras vender, el dinero vuelve al fondo y aprovecha la última subida (salvo el 10 %).
    assert result.equity.iloc[-1] == pytest.approx(10_900 * (0.1 + 0.9 * 1.1))


def test_switches_to_the_safe_fund_the_day_after_the_signal() -> None:
    late = _run(["UP", "UP", "SAFE", *["SAFE"] * 5], trade=False)
    assert late.iloc[-1] == pytest.approx(10_900)  # ya estaba fuera en la última subida


def test_every_fund_order_pays_costs() -> None:
    config = BacktestConfig(max_positions=1, commission_rate=0.01, slippage_rate=0.0)
    assert _run(["SAFE"] * 8, config, trade=False).iloc[-1] == pytest.approx(9_910)
    # Cambiar de fondo cuesta una venta y una compra más.
    assert _run([*["SAFE"] * 4, *["UP"] * 4], config, trade=False).iloc[5] < 9_760


def test_without_a_fund_cash_stays_idle() -> None:
    result = run_backtest({"AAA": FLAT}, BuyOnThirdDay(), CONFIG)
    assert result.equity.eq(10_000).all()


def test_uptrend_only_changes_at_month_end() -> None:
    days = pd.bdate_range("2026-01-01", "2026-04-30")
    close = pd.Series(100.0 + pd.RangeIndex(len(days)), index=days)
    close["2026-02-10":] = 50.0  # type: ignore[misc]
    uptrend = monthly_uptrend(close, window=5)
    assert uptrend["2026-02-26"]
    assert not uptrend["2026-02-27"]  # último día de febrero con bolsa
    # Quitar el futuro no cambia lo que se sabía, salvo en el último día, que no cierra mes.
    known = monthly_uptrend(close.loc[:"2026-03-16"], window=5)  # type: ignore[misc]
    pd.testing.assert_series_equal(known, uptrend.loc[:"2026-03-16"])  # type: ignore[misc]


def test_strategy_only_uses_its_share_of_the_money() -> None:
    config = BacktestConfig(
        max_positions=2, risk_per_trade=1.0, commission_rate=0, slippage_rate=0, strategy_share=0.3
    )
    prices = {name: FLAT.copy() for name in ("AAA", "BBB", "CCC")}
    fund = CashFund({"SAFE": FLAT}, pd.Series("SAFE", index=DAYS))
    result = run_backtest(prices, BuyOnThirdDay(), config, cash_fund=fund)
    # 3.000 de 10.000 para la estrategia, en dos huecos de 1.500.
    assert result.trades["shares"].tolist() == [15, 15]
    assert result.stocks_pct.max() == pytest.approx(30)
