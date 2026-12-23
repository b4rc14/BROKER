"""El agente: une todos los módulos en dos ciclos.

- Durante la sesión (`session_cycle`): vende lo que haya que vender y hace las compras
  que se decidieron tras el cierre anterior.
- Tras el cierre (`closing_cycle`): busca señales con los precios definitivos del día, las
  analiza, decide qué se comprará al día siguiente y actualiza el diario. Una vez al mes revisa
  también la cartera de largo plazo.

El capital tiene dos partes, corto y largo plazo, y cada una solo compra con su dinero. Lo que
corto plazo no usa está en un fondo del S&P 500, y se vende cuando hace falta para comprar.

Son los mismos momentos que usa el backtest: señal al cierre y compra en la apertura siguiente.
"""

import json
import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta

import pandas as pd

from broker.analysis.engine import Analysis, analyze
from broker.brokers.base import Broker
from broker.capital.allocation import (
    LONG_TERM,
    MIN_TRANSFER,
    SLEEVES,
    SaleCandidate,
    Sleeve,
    SleeveValue,
    Transition,
    available_transfer,
    choose_sales,
    plan_transition,
    sleeve_of,
)
from broker.capital.fund import FundRules, adjustment, buying_account, shares_to_raise
from broker.capital.sizing import CASH_BUFFER_RATE, position_size
from broker.capital.sleeves import sleeve_account
from broker.data.errors import DataSourceError
from broker.data.events import CompanyEvents, EventSource
from broker.data.quotes import QuoteSource
from broker.data.sources.base import PriceSource
from broker.journal.evaluator import evaluate_decisions
from broker.journal.store import BuyOrder, Decision, Journal, Position
from broker.notifier.base import Notifier
from broker.portfolio.exits import exit_reason, split_factor
from broker.portfolio.orders import MANUAL, order_rejection
from broker.risk.manager import AccountSnapshot, Order, RiskManager
from broker.risk.profiles import long_term_profile
from broker.scanner import scan_latest
from broker.scheduler.market_calendar import (
    NEW_YORK,
    previous_session,
    session_close,
    session_open,
    sessions_held,
)
from broker.strategies.base import Strategy
from broker.strategies.choice import AUTO, allows
from broker.strategies.long_term.fundamental import (
    FundamentalParams,
    choose_portfolio,
    explain,
    levels,
    scores,
    sell_reason,
)
from broker.strategies.long_term.review import ReviewSource

logger = logging.getLogger(__name__)

BENCHMARK = "SPY"  # fondo cotizado que replica el S&P 500
EURUSD = "EURUSD=X"  # dólares por euro
HISTORY = timedelta(days=1_100)  # unos 3 años para analizar cada oportunidad
MAX_QUOTE_AGE = timedelta(minutes=30)
# El backtest compra en la apertura: pasada una hora, el precio ya no sería comparable.
ENTRY_WINDOW = timedelta(hours=1)
NEAR_CLOSE = timedelta(minutes=20)
# Cambio de precio en un día tan grande que probablemente sea un split sin reflejar todavía.
SUSPICIOUS_MOVE = 0.35

REASON_LABELS = {
    "stop": "stop-loss",
    "target": "objetivo alcanzado",
    "time": "plazo máximo",
    "thesis": "tesis invalidada",
    "allocation": "cambio de reparto",
}
NEUTRAL_SCORE = 5.0  # para una posición que hoy no se puede puntuar


class DataNotReadyError(Exception):
    """Los precios de cierre del día todavía no están publicados: hay que reintentar luego."""


class Agent:
    """Toma y ejecuta todas las decisiones. El estado vive en el diario, no en memoria."""

    def __init__(
        self,
        *,
        journal: Journal,
        prices: PriceSource,
        quotes: QuoteSource,
        events: EventSource,
        broker: Broker,
        risk: RiskManager,
        notifier: Notifier,
        strategies: Sequence[Strategy],
        watchlist: Sequence[str],
        trading_enabled: bool = True,
        long_term: ReviewSource | None = None,
        long_term_params: FundamentalParams | None = None,
        fund: FundRules | None = None,
    ) -> None:
        self._journal = journal
        self._prices = prices
        self._quotes = quotes
        self._events = events
        self._broker = broker
        self._risk = risk
        self._notifier = notifier
        self._strategies = {strategy.name: strategy for strategy in strategies}
        self._watchlist = list(watchlist)
        self._trading_enabled = trading_enabled
        self._long_term = long_term  # None: no se revisa la cartera de largo plazo
        self._long_params = long_term_params or FundamentalParams()
        self._fund = fund  # None: no se toca el fondo
        self._paused: frozenset[str] = frozenset()
        # Avisos y comprobaciones ya hechos hoy, para no repetirlos en cada ciclo.
        self._done_today: set[tuple[date, str]] = set()
        # Última cotización de cada activo, para valorar la cartera durante la sesión.
        self._last_quotes: dict[str, tuple[date, float]] = {}

    def configure(
        self,
        *,
        risk: RiskManager,
        strategies: Sequence[Strategy],
        paused: Collection[str],
        trading_enabled: bool,
        fund: FundRules | None = None,
    ) -> None:
        """Cambia los ajustes en marcha. Una estrategia en pausa no busca compras nuevas, pero
        sus posiciones abiertas se siguen vigilando."""
        self._risk = risk
        self._strategies = {strategy.name: strategy for strategy in strategies}
        self._paused = frozenset(paused)
        self._trading_enabled = trading_enabled
        if fund != self._fund:
            # Reglas nuevas: se vuelve a ajustar hoy, aunque ya se hubiera hecho.
            self._done_today = {item for item in self._done_today if item[1] != "fund"}
        self._fund = fund

    # --- Reparto entre corto y largo plazo ----------------------------------------------------

    def apply_allocation(self, long_share_pct: int, transition_days: int, now: datetime) -> None:
        """Aplica un reparto nuevo. Con el mismo porcentaje no hace nada: cada parte se queda
        con lo que gane o pierda."""
        old = self._journal.long_share_pct
        if long_share_pct == old:
            return
        day = now.astimezone(NEW_YORK).date()
        values: dict[Sleeve, SleeveValue] = {}
        for sleeve in SLEEVES:
            part = self._sleeve_account(day, sleeve)
            values[sleeve] = SleeveValue(part.cash, part.invested + part.fund)
        transition = plan_transition(
            values, long_share_pct / 100, day, timedelta(days=transition_days)
        )
        note = f"reparto {100 - old}/{old} → {100 - long_share_pct}/{long_share_pct}"
        if transition is not None:
            transition = replace(transition, note=note)
        self._journal.set_allocation(long_share_pct, transition)
        amounts = f"corto {values['short'].total:.2f} $, largo {values['long'].total:.2f} $"
        self._journal.record_config({"allocation": f"{note} (antes: {amounts})"}, now)
        self._notifier.send(f"⚖️ Nuevo {note}. Antes: {amounts}.")
        if transition is not None:
            self._move_free_cash(transition)

    def _move_free_cash(self, transition: Transition) -> Transition | None:
        """Pasa el efectivo libre a la otra parte y devuelve lo que falta por mover."""
        amount = available_transfer(transition, self._journal.sleeve_cash(transition.source))
        remaining = self._journal.transfer(transition, amount) if amount > 0 else transition
        if remaining is None:
            self._notifier.send(f"⚖️ Cambio de reparto completado ({transition.note}).")
            if transition.destination == "long":
                # Con todo el dinero ya disponible, no se espera al mes siguiente para invertirlo.
                self._journal.set_state("long_review", "")
        return remaining

    def _advance_transition(self, now: datetime, day: date) -> None:
        """Continúa el cambio de reparto. Al acabar el plazo, vende lo que haga falta."""
        transition = self._journal.transition
        if transition is None:
            return
        if transition.source == "short" and self._trading_enabled:
            self._raise_cash(transition.remaining, now, day)  # el fondo se puede vender ya
        remaining = self._move_free_cash(transition)
        if remaining is None or day < remaining.deadline or not self._trading_enabled:
            return
        held = {
            position.id: position
            for position in self._journal.open_positions()
            if sleeve_of(position.strategy) == remaining.source
        }
        if not held:
            # Ha perdido valor desde el cambio: ya no queda nada más que pasar.
            self._journal.end_transition()
            self._notifier.send(f"⚖️ Cambio de reparto terminado ({transition.note}).")
            return
        candidates: list[SaleCandidate] = []
        for position in held.values():
            try:
                price = self._fresh_price(position.ticker, now)
            except DataSourceError as exc:
                logger.warning("No se puede vender %s: %s", position.ticker, exc)
                continue
            if abs(price / position.reference_close - 1) > SUSPICIOUS_MOVE:
                continue  # posible split: `_watch_position` ya ha avisado
            gain = position.quantity * (price - position.entry_price)
            score = self._current_score(position, day)
            candidates.append(SaleCandidate(position.id, position.quantity, price, score, gain))
        prices = {item.id: item.price for item in candidates}
        costs = self._broker.commission_rate + CASH_BUFFER_RATE
        for sale in choose_sales(candidates, remaining.remaining, costs):
            position = held[sale.position_id]
            price = prices[sale.position_id]
            sold = self._sell(
                position, sale.quantity, price, "allocation", now, day, note=remaining.note
            )
            if not sold:
                continue
            pending = self._move_free_cash(remaining)
            if pending is None:
                return
            remaining = pending

    def _current_score(self, position: Position, day: date) -> float:
        """Puntuación de hoy (0 a 10) de una posición, para decidir cuál vender antes."""
        if sleeve_of(position.strategy) == "long":
            saved = json.loads(self._journal.get_state("long_scores") or "{}")
            return float(saved.get(position.ticker, NEUTRAL_SCORE))
        # Una orden puesta a mano no tiene estrategia: se analiza con la de corto plazo.
        strategy = self._strategies.get(position.strategy) or next(iter(self._strategies.values()))
        session = previous_session(day)
        prices = self._closed_prices(position.ticker, session)
        if prices is None:
            return NEUTRAL_SCORE
        return analyze(
            ticker=position.ticker,
            prices=prices,
            stop=position.stop,
            target=position.target,
            strategy=strategy,
            events=self._company_events(position.ticker, session),
            today=session,
        ).score

    def _is_giving_money(self, strategy: str) -> bool:
        """Mientras una parte tiene que ceder dinero, no abre posiciones nuevas."""
        transition = self._journal.transition
        return transition is not None and transition.source == sleeve_of(strategy)

    # --- Fondo del S&P 500 --------------------------------------------------------------------

    @property
    def _cost_rate(self) -> float:
        """Comisión y margen para el deslizamiento de una orden."""
        return self._broker.commission_rate + CASH_BUFFER_RATE

    def _buying_account(self, day: date, *, manual: bool = False) -> AccountSnapshot:
        """Cuenta de corto plazo para comprar. Las órdenes a mano no tienen el tope del fondo."""
        limited = self._fund is not None and self._fund.enabled and not manual
        share = self._fund.strategy_share if limited and self._fund is not None else 1.0
        return buying_account(self._sleeve_account(day, "short"), share, self._cost_rate)

    def _raise_cash(self, needed: float, now: datetime, day: date) -> bool:
        """Vende fondo hasta tener `needed` en efectivo. Devuelve False si no se consigue."""
        missing = needed - self._journal.sleeve_cash("short")
        held = self._journal.fund().quantity
        if missing <= 0:
            return True
        if held == 0:
            return False
        try:
            price = self._fund_price(now)
        except DataSourceError as exc:
            logger.warning("No se puede vender el fondo: %s", exc)
            return False
        self._trade_fund(-shares_to_raise(missing, price, self._cost_rate, held), price, now, day)
        return self._journal.sleeve_cash("short") >= needed

    def _balance_fund(self, now: datetime, day: date) -> None:
        """Una vez al día, tras las compras de la apertura, invierte lo que sobra.

        Si el efectivo ha bajado del mínimo, vende lo justo para reponerlo.
        """
        if self._fund is None or not self._trading_enabled or (day, "fund") in self._done_today:
            return
        held = self._journal.fund().quantity
        if self._journal.decisions("pending") or (held == 0 and not self._fund.enabled):
            return
        try:
            price = self._fund_price(now)
        except DataSourceError as exc:
            logger.warning("No se ajusta el fondo: %s", exc)
            return
        account = self._sleeve_account(day, "short")
        change = adjustment(self._fund, account, price, held, self._cost_rate)
        if change > 0 and (self._is_giving_money(MANUAL) or self._risk.buying_halted(account)):
            return  # se vuelve a intentar en el próximo ciclo
        if self._trade_fund(change, price, now, day):
            self._done_today.add((day, "fund"))

    def _trade_fund(self, change: int, price: float, now: datetime, day: date) -> bool:
        """Compra (positivo) o vende (negativo) participaciones, si el riesgo lo permite."""
        if change == 0:
            return True
        order = Order("buy" if change > 0 else "sell", BENCHMARK, abs(change), price)
        held = self._journal.fund().quantity
        verdict = self._risk.check_fund(order, self._sleeve_account(day, "short"), held)
        if not verdict.passed:
            logger.error("Orden del fondo bloqueada: %s", verdict)
            return False
        fill = self._broker.execute(order, verdict, now)
        self._journal.add_fund_order(fill, fx=self._eurusd(day))
        action = "He invertido" if change > 0 else "He sacado"
        place = "en el" if change > 0 else "del"
        self._notifier.send(
            f"🏦 {action} {fill.quantity * fill.price:.2f} $ {place} fondo del S&P 500"
        )
        return True

    def _fund_price(self, now: datetime) -> float:
        """Cotización actual del fondo, que queda guardada para valorarlo."""
        price = self._fresh_price(BENCHMARK, now)
        _, last = self._journal.fund_price
        if last > 0 and abs(price / last - 1) > SUSPICIOUS_MOVE:
            raise DataSourceError(f"{BENCHMARK} pasa de {last:.2f} a {price:.2f}: posible split")
        self._journal.set_fund_price(now.isoformat(), price)
        return price

    # --- Durante la sesión ------------------------------------------------------------------

    def session_cycle(self, now: datetime) -> None:
        """Vigila las ventas y ejecuta las compras pendientes. Se llama cada pocos minutos."""
        day = now.astimezone(NEW_YORK).date()
        self._done_today = {item for item in self._done_today if item[0] == day}
        # Primero las ventas: limitan pérdidas y liberan efectivo.
        for position in self._journal.open_positions():
            self._watch_position(position, now, day)
        if self._journal.fund().quantity > 0:
            try:
                self._fund_price(now)
            except DataSourceError as exc:
                logger.warning("Sin precio del fondo: %s", exc)
        self._advance_transition(now, day)
        for decision in self._journal.decisions("pending"):
            self._try_buy(decision, now, day)
        # Con la operativa desactivada, las órdenes puestas a mano esperan.
        if self._trading_enabled:
            for order in self._journal.active_orders():
                self._try_order(order, now, day)
        self._balance_fund(now, day)

    def _watch_position(self, position: Position, now: datetime, day: date) -> None:
        """Vende la posición si se cumple alguna de sus reglas de salida."""
        try:
            position = self._adjust_split(position, day)
            price = self._fresh_price(position.ticker, now)
        except DataSourceError as exc:
            logger.warning("No se puede vigilar %s: %s", position.ticker, exc)
            self._notify_once(
                day,
                f"watch:{position.ticker}",
                f"⚠️ Sin precio de {position.ticker}: su stop no se vigila hasta recuperarlo.",
            )
            return

        self._journal.set_last_price(position.id, price, now)
        if abs(price / position.reference_close - 1) > SUSPICIOUS_MOVE:
            # Se vuelve a buscar el split en cada ciclo. Si la caída era real, el cierre de hoy
            # pasará a ser la referencia y el stop saltará en la próxima sesión.
            self._done_today.discard((day, f"split:{position.id}"))
            self._notify_once(
                day,
                f"move:{position.ticker}",
                f"⚠️ {position.ticker} cotiza a {price:.2f} $ y cerró a "
                f"{position.reference_close:.2f} $: posible split, no lo vendo sin confirmar.",
            )
            return

        reason = exit_reason(
            price=price,
            stop=position.stop,
            target=position.target,
            sessions=sessions_held(position.opened_at.astimezone(NEW_YORK).date(), day),
            # Lo comprado a mano y el largo plazo no tienen plazo máximo.
            max_sessions=None
            if position.strategy in (MANUAL, LONG_TERM)
            else self._strategies[position.strategy].max_holding_days,
            near_close=now >= session_close(day) - NEAR_CLOSE,
        )
        if reason is not None:
            self._sell(position, position.quantity, price, reason, now, day)
            return
        # Ventas decididas en la última revisión de largo plazo.
        pending = json.loads(self._journal.get_state("long_sells") or "{}")
        if str(position.id) in pending:
            note = pending[str(position.id)]
            self._sell(position, position.quantity, price, "thesis", now, day, note=note)

    def _sell(
        self,
        position: Position,
        quantity: int,
        price: float,
        reason: str,
        now: datetime,
        day: date,
        *,
        note: str = "",
    ) -> bool:
        """Vende toda la posición o una parte. Devuelve False si el riesgo la bloquea."""
        order = Order("sell", position.ticker, quantity, price)
        verdict = self._risk.check(order, self._account(day))
        if not verdict.passed:
            logger.error("Venta de %s bloqueada: %s", position.ticker, verdict)
            return False
        fill = self._broker.execute(order, verdict, now)
        trade = self._journal.close_position(
            position, fill, reason=reason, fx=self._eurusd(day), kind=self._broker.name, note=note
        )
        icon = "🟢" if trade.pnl > 0 else "🔴"
        action = (
            "He cerrado" if quantity == position.quantity else f"He vendido {quantity} acciones de"
        )
        detail = f" ({note})" if note else ""
        self._notifier.send(
            f"{icon} {action} {trade.ticker} con {trade.return_pct:+.1f} % "
            f"({trade.pnl:+.2f} $) · {REASON_LABELS[reason]}{detail}"
        )
        return True

    def _try_buy(self, decision: Decision, now: datetime, day: date) -> None:
        """Ejecuta una compra pendiente, o la cancela explicando el motivo."""
        # El ajuste ha podido cambiar desde que se tomó la decisión.
        if not self._trading_enabled or decision.strategy in self._paused:
            self._cancel(decision, "operativa desactivada o estrategia en pausa")
            return
        choice = self._journal.strategy_choices().get(decision.ticker, AUTO)
        if not allows(choice, decision.strategy):
            self._cancel(decision, "se ha elegido otra estrategia para esta acción")
            return
        if self._is_giving_money(decision.strategy):
            self._cancel(decision, "cambio de reparto en curso")
            return
        if decision.ticker in self._held_tickers():
            self._cancel(decision, "ya está en cartera")
            return
        expired = now > session_open(day) + ENTRY_WINDOW
        if decision.signal_date != previous_session(day) or expired:
            self._cancel(decision, "ha pasado el momento de compra")
            return
        try:
            daily = self._prices.get_daily_prices(decision.ticker, decision.signal_date, day)
            price = self._fresh_price(decision.ticker, now)
        except DataSourceError as exc:
            # Sigue pendiente: se reintenta en el próximo ciclo mientras dure la ventana.
            logger.warning("Compra de %s aplazada: %s", decision.ticker, exc)
            return
        if split_factor(daily, decision.signal_date, decision.price) is not None:
            self._cancel(decision, "split desde la señal: los niveles ya no son válidos")
            return
        if not decision.stop < price < decision.target:
            self._cancel(decision, f"el precio ({price:.2f}) ha saltado el stop o el objetivo")
            return

        sleeve = sleeve_of(decision.strategy)
        risk = self._risk_for(sleeve)
        account = (
            self._sleeve_account(day, "long") if sleeve == "long" else self._buying_account(day)
        )
        quantity = self._size(price, decision.stop, account, risk)
        if quantity == 0:
            self._cancel(decision, "no hay hueco en la cartera para una sola acción")
            return
        order = Order("buy", decision.ticker, quantity, price, decision.stop, decision.target)
        verdict = risk.check(order, account)
        if not verdict.passed:
            self._cancel(decision, f"riesgo: {'; '.join(verdict.reasons)}")
            return
        cost = quantity * price * (1 + self._cost_rate)
        if sleeve == "short" and not self._raise_cash(cost, now, day):
            logger.warning("Compra de %s aplazada: falta vender el fondo", decision.ticker)
            return
        fill = self._broker.execute(order, verdict, now)
        self._journal.open_position(decision, fill, fx=self._eurusd(day))
        self._notifier.send(
            f"🛒 He comprado {fill.quantity} {fill.ticker} a {fill.price:.2f} $ · "
            f"stop {decision.stop:.2f} · objetivo {decision.target:.2f} · "
            f"puntuación {decision.score:.1f}"
        )

    def _cancel(self, decision: Decision, reason: str) -> None:
        self._journal.cancel_decision(decision.id, reason)
        logger.info("Compra de %s cancelada: %s", decision.ticker, reason)
        self._notifier.send(f"⏭️ No compro {decision.ticker}: {reason}")

    def _try_order(self, order: BuyOrder, now: datetime, day: date) -> None:
        """Compra una orden puesta a mano si el precio ha bajado hasta el pedido.

        Si los límites de riesgo no la dejan pasar ahora, sigue activa y se vuelve a intentar.
        """
        try:
            price = self._fresh_price(order.ticker, now)
            if price > order.limit_price:
                return
            daily = self._prices.get_daily_prices(order.ticker, order.reference_date, day)
        except DataSourceError as exc:
            logger.warning("Orden de %s aplazada: %s", order.ticker, exc)
            return
        session = previous_session(day)
        if pd.Timestamp(session) not in daily.index:
            logger.warning("Orden de %s aplazada: falta el cierre del %s", order.ticker, session)
            return
        close = float(daily["close"].loc[pd.Timestamp(session)])
        if split_factor(daily, order.reference_date, order.reference_close) is not None:
            self._cancel_order(order, "ha habido un split: los precios ya no son válidos", now)
            return
        if abs(price / close - 1) > SUSPICIOUS_MOVE:
            # Puede ser un split que la fuente todavía no refleja.
            self._warn_order(order, day, f"cotiza a {price:.2f} $ y cerró a {close:.2f} $")
            return
        if price <= order.stop:
            self._cancel_order(order, f"el precio ({price:.2f} $) ya está por debajo del stop", now)
            return

        if self._is_giving_money(MANUAL):
            self._warn_order(order, day, "cambio de reparto en curso")
            return
        if order.ticker in self._held_tickers():
            self._warn_order(order, day, "ya está en cartera")
            return

        account = self._buying_account(day, manual=True)
        request = Order("buy", order.ticker, order.quantity, price, order.stop, order.target)
        reason = order_rejection(request, account, self._risk, self._broker.commission_rate)
        if reason is not None:
            self._warn_order(order, day, reason)
            return
        cost = order.quantity * price * (1 + self._cost_rate)
        if not self._raise_cash(cost, now, day):
            self._warn_order(order, day, "no he podido vender el fondo para pagarla")
            return
        fill = self._broker.execute(request, self._risk.check(request, account), now)
        try:
            self._journal.fill_order(
                order,
                fill,
                strategy=MANUAL,
                signal_date=session,
                close=close,
                fx=self._eurusd(day),
            )
        except RuntimeError as exc:
            self._warn_order(order, day, str(exc))
            return
        self._notifier.send(
            f"🛒 Tu orden: he comprado {fill.quantity} {fill.ticker} a {fill.price:.2f} $ · "
            f"stop {order.stop:.2f} · objetivo {order.target:.2f}"
        )

    def _cancel_order(self, order: BuyOrder, reason: str, now: datetime) -> None:
        if self._journal.close_order(order.id, "cancelled", reason, now):
            self._notifier.send(f"⏭️ Cancelo tu orden de {order.ticker}: {reason}")

    def _warn_order(self, order: BuyOrder, day: date, reason: str) -> None:
        self._notify_once(
            day, f"order:{order.id}", f"⏳ Tu orden de {order.ticker} sigue esperando: {reason}"
        )

    # --- Tras el cierre ---------------------------------------------------------------------

    def closing_cycle(self, day: date, now: datetime) -> None:
        """Procesa la sesión `day`, ya cerrada. Se puede repetir sin duplicar nada."""
        benchmark = self._closed_prices(BENCHMARK, day)
        if benchmark is None:
            raise DataNotReadyError(f"Todavía no hay cierre de {BENCHMARK} del {day}.")

        self._mark_to_close(day)
        self._journal.set_fund_price(day.isoformat(), float(benchmark["close"].iloc[-1]))
        account = self._account(day)
        self._journal.record_equity(
            day,
            cash=account.cash,
            invested=account.invested + account.fund,
            benchmark_close=float(benchmark["close"].iloc[-1]),
        )
        frames: dict[str, pd.DataFrame] = {}
        for ticker in self._watchlist:
            frame = self._closed_prices(ticker, day)
            if frame is not None:
                frames[ticker] = frame
        logger.info("Cierre del %s: %d de %d activos", day, len(frames), len(self._watchlist))

        short_account = self._buying_account(day)
        choices = self._journal.strategy_choices()
        # Señales de cada acción: (estrategia, stop, objetivo).
        signals: dict[str, list[tuple[Strategy, float, float]]] = {}
        for strategy in self._strategies.values():
            if strategy.name in self._paused:
                continue
            for signal in scan_latest(frames, strategy).itertuples():
                ticker = str(signal.ticker)
                if allows(choices.get(ticker, AUTO), strategy.name):
                    levels_found = (float(str(signal.stop)), float(str(signal.target)))
                    signals.setdefault(ticker, []).append((strategy, *levels_found))
        for ticker, options in signals.items():
            self._decide(ticker, frames[ticker], options, short_account, day, now)
        self._review_long_term(day, now)
        evaluate_decisions(self._journal, self._prices, BENCHMARK, day)
        self._notifier.send(self.daily_summary(day, len(frames)))

    def _decide(
        self,
        ticker: str,
        prices: pd.DataFrame,
        options: Sequence[tuple[Strategy, float, float]],
        account: AccountSnapshot,
        day: date,
        now: datetime,
    ) -> None:
        """Analiza las señales de una acción y guarda las decisiones, se vaya a comprar o no.

        Si hay señal de varias estrategias, se queda con la de mejor puntuación entre las que
        superan el análisis y el riesgo.
        """
        price = float(prices["close"].iloc[-1])
        events = self._company_events(ticker, day)
        results: list[tuple[Strategy, float, float, Analysis, str | None]] = []
        for strategy, stop, target in options:
            analysis = analyze(
                ticker=ticker,
                prices=prices,
                stop=stop,
                target=target,
                strategy=strategy,
                events=events,
                today=day,
            )
            reason = analysis.rejection(self._risk.profile.min_score)
            if reason is None:
                reason = self._risk_rejection(strategy.name, ticker, price, stop, target, account)
            results.append((strategy, stop, target, analysis, reason))
        valid = [item for item in results if item[4] is None]
        best = max(valid, key=lambda item: item[3].score) if valid else None
        for item in results:
            strategy, stop, target, analysis, reason = item
            if best is not None and reason is None and item is not best:
                reason = f"otra estrategia puntúa mejor ({best[3].score:.1f})"
            self._record(
                strategy=strategy.name,
                ticker=ticker,
                rejection=reason,
                accepted="supera el análisis y el riesgo",
                score=analysis.score,
                reasoning={"components": analysis.components, "details": analysis.details},
                price=price,
                stop=stop,
                target=target,
                day=day,
                now=now,
            )

    def _record(
        self,
        *,
        strategy: str,
        ticker: str,
        rejection: str | None,
        accepted: str,
        score: float,
        reasoning: Mapping[str, object],
        price: float,
        stop: float,
        target: float,
        day: date,
        now: datetime,
    ) -> None:
        """Guarda la decisión: descartada, pendiente de comprar o solo registrada."""
        reason = rejection
        if reason is not None:
            status = "discarded"
        elif self._trading_enabled:
            status, reason = "pending", accepted
        else:
            status, reason = "recorded", "modo solo registrar"
        self._journal.add_decision(
            at=now,
            signal_date=day,
            ticker=ticker,
            strategy=strategy,
            status=status,
            reason=reason,
            score=score,
            reasoning=reasoning,
            price=price,
            stop=stop,
            target=target,
        )
        logger.info("%s: %s (%.1f) · %s", ticker, status, score, reason)

    def _review_long_term(self, day: date, now: datetime) -> None:
        """Revisa la cartera de largo plazo una vez al mes: qué vender y qué comprar mañana."""
        account = self._sleeve_account(day, "long")
        if self._long_term is None or account.equity < MIN_TRANSFER:
            return
        params = self._long_params
        last = self._journal.get_state("long_review")
        # `sessions_held` cuenta los dos extremos.
        if last and sessions_held(date.fromisoformat(last), day) <= params.review_days:
            return
        held = {
            position.ticker: position
            for position in self._journal.open_positions()
            if sleeve_of(position.strategy) == "long"
        }
        try:
            data = self._long_term.load(day, held)
        except DataSourceError as exc:
            logger.warning("Revisión de largo plazo aplazada: %s", exc)
            self._notify_once(day, "long", f"⚠️ Revisión de largo plazo aplazada: {exc}")
            return

        # Lo que hoy no se ha podido consultar se mantiene y sigue ocupando su hueco.
        unknown = {ticker for ticker in held if ticker in data.failed}
        sells: dict[str, str] = {}
        for ticker, position in held.items():
            if ticker in unknown:
                continue
            company = data.companies.get(ticker)
            if company is None:
                sells[ticker] = "sin resultados recientes o fuera del índice"
            elif reason := sell_reason(company, params):
                sells[ticker] = reason
            else:
                self._journal.raise_target(position, levels(company, params)[1])
        points = {ticker: value * 10 for ticker, value in scores(data.companies).items()}
        self._journal.set_state(
            "long_sells", json.dumps({str(held[ticker].id): why for ticker, why in sells.items()})
        )
        self._journal.set_state(
            "long_scores", json.dumps({t: points[t] for t in held if t in points})
        )

        if LONG_TERM not in self._paused and not self._is_giving_money(LONG_TERM):
            # Mañana se vende antes de comprar: se cuenta ya con ese dinero y esos huecos.
            after = replace(
                account,
                cash=account.cash + sum(account.position_values[ticker] for ticker in sells),
                position_values={
                    t: value for t, value in account.position_values.items() if t not in sells
                },
            )
            slots = replace(params, positions=params.positions - len(unknown))
            # No se compra lo que tiene otra estrategia elegida ni lo que ya va a comprar corto.
            choices = self._journal.strategy_choices()
            taken = {item.ticker for item in self._journal.decisions("pending")}
            allowed = {
                ticker: company
                for ticker, company in data.companies.items()
                if ticker in held
                or (ticker not in taken and allows(choices.get(ticker, AUTO), LONG_TERM))
            }
            for ticker in choose_portfolio(allowed, held.keys() - unknown, slots):
                if ticker in held:
                    continue
                company = data.companies[ticker]
                stop, target = levels(company, params)
                self._record(
                    strategy=LONG_TERM,
                    ticker=ticker,
                    rejection=self._risk_rejection(
                        LONG_TERM, ticker, company.price, stop, target, after
                    ),
                    accepted="crece, a un precio razonable y en tendencia alcista",
                    score=points[ticker],
                    reasoning={"details": explain(company)},
                    price=company.price,
                    stop=stop,
                    target=target,
                    day=day,
                    now=now,
                )
        self._notifier.send(
            f"🌳 Revisión de largo plazo: {len(data.companies)} empresas, {len(sells)} ventas"
        )
        # Al final: si algo falla a medias, la revisión se repite entera.
        self._journal.set_state("long_review", day.isoformat())

    def _risk_rejection(
        self,
        strategy: str,
        ticker: str,
        price: float,
        stop: float,
        target: float,
        account: AccountSnapshot,
    ) -> str | None:
        """Comprobación previa de riesgo: motivo para no comprar mañana, o None.

        La definitiva se hace al comprar. Aquí no cuentan los límites del día de hoy (compras
        hechas, pérdidas, botón de parada) porque mañana pueden ser distintos.
        """
        tomorrow = replace(
            account,
            previous_day_equity=None,
            previous_week_equity=None,
            buys_today=0,
            stopped=False,
        )
        if ticker in self._held_tickers():
            return "riesgo: ya está en cartera"
        if self._is_giving_money(strategy):
            return "cambio de reparto en curso"
        risk = self._risk_for(sleeve_of(strategy))
        quantity = self._size(price, stop, tomorrow, risk)
        if quantity == 0:
            return "riesgo: no hay hueco en la cartera para una sola acción"
        verdict = risk.check(Order("buy", ticker, quantity, price, stop, target), tomorrow)
        return None if verdict.passed else "riesgo: " + "; ".join(verdict.reasons)

    def _mark_to_close(self, day: date) -> None:
        """Actualiza el último cierre conocido de cada posición."""
        for position in self._journal.open_positions():
            try:
                self._adjust_split(position, day)
            except DataSourceError as exc:
                logger.warning("Sin cierre de %s: %s", position.ticker, exc)
                continue
            frame = self._closed_prices(position.ticker, day)
            if frame is not None:
                self._journal.set_reference(position.id, day, float(frame["close"].iloc[-1]))

    # --- Informes ---------------------------------------------------------------------------

    def status(self, now: datetime) -> str:
        """Estado actual, con las posiciones valoradas al último cierre conocido."""
        day = now.astimezone(NEW_YORK).date()
        account = self._account(day)
        halted = self._risk.buying_halted(account)
        state = "🛑 sin compras: " + "; ".join(halted) if halted else "✅ funcionando"
        lines = [
            state,
            f"Capital: {account.equity:.2f} $ (efectivo {account.cash:.2f} $)",
        ]
        if account.fund > 0:
            lines.append(f"🏦 Fondo S&P 500: {account.fund:.2f} $")
        if self._journal.long_share_pct or self._journal.transition:
            for sleeve, name in zip(SLEEVES, ("Corto plazo", "Largo plazo"), strict=True):
                part = self._sleeve_account(day, sleeve)
                lines.append(f"{name}: {part.equity:.2f} $ (efectivo {part.cash:.2f} $)")
        if transition := self._journal.transition:
            lines.append(f"⚖️ Faltan por mover {transition.remaining:.2f} $ ({transition.note})")
        for position in self._journal.open_positions():
            change = (position.reference_close / position.entry_price - 1) * 100
            lines.append(f"• {position.ticker}: {position.quantity} acciones, {change:+.1f} %")
        return "\n".join(lines)

    def daily_summary(self, day: date, scanned: int) -> str:
        """Resumen de una sesión cerrada."""
        account = self._account(day)
        previous = self._journal.equity_before(day) or self._journal.initial_capital
        lines = [
            f"📊 Resumen del {day}",
            f"Capital: {account.equity:.2f} $ ({(account.equity / previous - 1) * 100:+.2f} % hoy)",
            f"Posiciones: {len(account.position_values)} · activos revisados: {scanned}",
        ]
        labels = {"pending": "🟢 comprar", "recorded": "📝 registrar", "discarded": "❌ descartar"}
        today = [item for item in self._journal.decisions() if item.signal_date == day]
        for item in today:
            label = labels.get(item.status, item.status)
            lines.append(f"{label} {item.ticker} ({item.score:.1f}): {item.reason}")
        if not today:
            lines.append("Sin señales de compra.")
        return "\n".join(lines)

    # --- Ayudas -----------------------------------------------------------------------------

    def _account(self, day: date) -> AccountSnapshot:
        """Foto de la cuenta: última cotización de hoy o, si no la hay, último cierre."""
        values: dict[str, float] = {}
        quantities: dict[str, int] = {}
        for position in self._journal.open_positions():
            value = position.quantity * self._last_price(position, day)
            values[position.ticker] = values.get(position.ticker, 0.0) + value
            quantities[position.ticker] = quantities.get(position.ticker, 0) + position.quantity
        monday = day - timedelta(days=day.weekday())
        initial = self._journal.initial_capital
        return AccountSnapshot(
            cash=self._journal.cash,
            position_values=values,
            position_quantities=quantities,
            previous_day_equity=self._journal.equity_before(day) or initial,
            previous_week_equity=self._journal.equity_before(monday) or initial,
            stopped=self._journal.stopped,
            fund=self._journal.fund_value,
        )

    def _sleeve_account(self, day: date, sleeve: Sleeve) -> AccountSnapshot:
        """Foto de una de las dos partes, con sus compras de hoy."""
        midnight = datetime.combine(day, datetime.min.time(), NEW_YORK)
        return sleeve_account(
            self._account(day),
            {item.ticker: item.strategy for item in self._journal.open_positions()},
            sleeve,
            cash=self._journal.sleeve_cash(sleeve),
            buys_today=self._journal.buys_between(midnight, midnight + timedelta(days=1), sleeve),
        )

    def _risk_for(self, sleeve: Sleeve) -> RiskManager:
        """Gestor de riesgo con los límites de esa parte."""
        if sleeve == "short":
            return self._risk
        return RiskManager(long_term_profile(self._risk.profile), self._broker.commission_rate)

    def _held_tickers(self) -> set[str]:
        """Activos en cartera. Uno no puede estar en las dos partes a la vez."""
        return {position.ticker for position in self._journal.open_positions()}

    def _size(self, price: float, stop: float, account: AccountSnapshot, risk: RiskManager) -> int:
        """Acciones a comprar según el perfil de riesgo."""
        return position_size(
            account=account,
            price=price,
            stop=stop,
            profile=risk.profile,
            commission_rate=self._broker.commission_rate,
        )

    def _closed_prices(self, ticker: str, day: date) -> pd.DataFrame | None:
        """Histórico hasta `day` incluido, o None si falta el cierre de ese día."""
        try:
            frame = self._prices.get_daily_prices(ticker, day - HISTORY, day)
        except DataSourceError as exc:
            logger.warning("Se omite %s: %s", ticker, exc)
            return None
        # Con un cierre antiguo se tomaría por nueva una señal que ya ha pasado.
        return frame if frame.index[-1] == pd.Timestamp(day) else None

    def _adjust_split(self, position: Position, day: date) -> Position:
        """Ajusta la posición si ha habido un split. Lo comprueba una vez al día."""
        key = (day, f"split:{position.id}")
        if key in self._done_today:
            return position
        prices = self._prices.get_daily_prices(position.ticker, position.reference_date, day)
        factor = split_factor(prices, position.reference_date, position.reference_close)
        if factor is not None:
            self._journal.apply_split(position, factor)
            self._notifier.send(f"✂️ Split en {position.ticker}: posición ajustada (x{factor:.3f})")
            position = next(p for p in self._journal.open_positions() if p.id == position.id)
        self._done_today.add(key)
        return position

    def _fresh_price(self, ticker: str, now: datetime) -> float:
        """Cotización actual. Una atrasada se rechaza: operar con ella no sería realista."""
        quote = self._quotes.get_quote(ticker)
        if now - quote.at > MAX_QUOTE_AGE:
            raise DataSourceError(f"La cotización de '{ticker}' es de las {quote.at:%H:%M (%d/%m)}")
        self._last_quotes[ticker] = (now.astimezone(NEW_YORK).date(), quote.price)
        return quote.price

    def _last_price(self, position: Position, day: date) -> float:
        """Cotización de hoy si se conoce y es posterior al último cierre guardado."""
        quoted_on, price = self._last_quotes.get(position.ticker, (None, 0.0))
        if quoted_on == day and position.reference_date < day:
            return price
        return position.reference_close

    def _company_events(self, ticker: str, day: date) -> CompanyEvents | None:
        """Noticias de la empresa, o None si fallan (el análisis las considera neutras)."""
        try:
            return self._events.get_events(ticker, day)
        except DataSourceError as exc:
            logger.warning("%s", exc)
            return None

    def _eurusd(self, day: date) -> float | None:
        """Dólares por euro. Si falla se usa el último conocido, para no frenar la operación."""
        try:
            frame = self._prices.get_daily_prices(EURUSD, day - timedelta(days=7), day)
            rate = float(frame["close"].iloc[-1])
            self._journal.set_state("eurusd", repr(rate))
            return rate
        except DataSourceError as exc:
            logger.warning("Sin tipo de cambio actual: %s", exc)
            saved = self._journal.get_state("eurusd")
            return None if saved is None else float(saved)

    def _notify_once(self, day: date, key: str, text: str) -> None:
        """Envía un aviso como mucho una vez al día."""
        if (day, key) not in self._done_today:
            self._done_today.add((day, key))
            self._notifier.send(text)
