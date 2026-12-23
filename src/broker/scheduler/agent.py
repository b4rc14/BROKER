"""El agente: une todos los módulos en dos ciclos.

- Durante la sesión (`session_cycle`): vende lo que haya que vender y hace las compras
  que se decidieron tras el cierre anterior.
- Tras el cierre (`closing_cycle`): busca señales con los precios definitivos del día, las
  analiza, decide qué se comprará al día siguiente y actualiza el diario.

Son los mismos momentos que usa el backtest: señal al cierre y compra en la apertura siguiente.
"""

import logging
from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta

import pandas as pd

from broker.analysis.engine import analyze
from broker.brokers.base import Broker
from broker.capital.sizing import position_size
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
from broker.scanner import scan_latest
from broker.scheduler.market_calendar import (
    NEW_YORK,
    previous_session,
    session_close,
    session_open,
    sessions_held,
)
from broker.strategies.base import Strategy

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

REASON_LABELS = {"stop": "stop-loss", "target": "objetivo alcanzado", "time": "plazo máximo"}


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
    ) -> None:
        """Cambia los ajustes en marcha. Una estrategia en pausa no busca compras nuevas, pero
        sus posiciones abiertas se siguen vigilando."""
        self._risk = risk
        self._strategies = {strategy.name: strategy for strategy in strategies}
        self._paused = frozenset(paused)
        self._trading_enabled = trading_enabled

    # --- Durante la sesión ------------------------------------------------------------------

    def session_cycle(self, now: datetime) -> None:
        """Vigila las ventas y ejecuta las compras pendientes. Se llama cada pocos minutos."""
        day = now.astimezone(NEW_YORK).date()
        self._done_today = {item for item in self._done_today if item[0] == day}
        # Primero las ventas: limitan pérdidas y liberan efectivo.
        for position in self._journal.open_positions():
            self._watch_position(position, now, day)
        for decision in self._journal.decisions("pending"):
            self._try_buy(decision, now, day)
        # Con la operativa desactivada, las órdenes puestas a mano esperan.
        if self._trading_enabled:
            for order in self._journal.active_orders():
                self._try_order(order, now, day)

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
            # Lo comprado a mano no tiene plazo: solo se vende por el stop o el objetivo.
            max_sessions=None
            if position.strategy == MANUAL
            else self._strategies[position.strategy].max_holding_days,
            near_close=now >= session_close(day) - NEAR_CLOSE,
        )
        if reason is None:
            return

        order = Order("sell", position.ticker, position.quantity, price)
        verdict = self._risk.check(order, self._account(day))
        if not verdict.passed:
            logger.error("Venta de %s bloqueada: %s", position.ticker, verdict)
            return
        fill = self._broker.execute(order, verdict, now)
        trade = self._journal.close_position(
            position, fill, reason=reason, fx=self._eurusd(day), kind=self._broker.name
        )
        icon = "🟢" if trade.pnl > 0 else "🔴"
        self._notifier.send(
            f"{icon} He cerrado {trade.ticker} con {trade.return_pct:+.1f} % "
            f"({trade.pnl:+.2f} $) · {REASON_LABELS[reason]}"
        )

    def _try_buy(self, decision: Decision, now: datetime, day: date) -> None:
        """Ejecuta una compra pendiente, o la cancela explicando el motivo."""
        # El ajuste ha podido cambiar desde que se tomó la decisión.
        if not self._trading_enabled or decision.strategy in self._paused:
            self._cancel(decision, "operativa desactivada o estrategia en pausa")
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

        account = self._account(day)
        quantity = self._size(price, decision.stop, account)
        if quantity == 0:
            self._cancel(decision, "no hay hueco en la cartera para una sola acción")
            return
        order = Order("buy", decision.ticker, quantity, price, decision.stop, decision.target)
        verdict = self._risk.check(order, account)
        if not verdict.passed:
            self._cancel(decision, f"riesgo: {'; '.join(verdict.reasons)}")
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

        account = self._account(day)
        request = Order("buy", order.ticker, order.quantity, price, order.stop, order.target)
        reason = order_rejection(request, account, self._risk, self._broker.commission_rate)
        if reason is not None:
            self._warn_order(order, day, reason)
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
        account = self._account(day)
        self._journal.record_equity(
            day,
            cash=account.cash,
            invested=account.invested,
            benchmark_close=float(benchmark["close"].iloc[-1]),
        )
        frames: dict[str, pd.DataFrame] = {}
        for ticker in self._watchlist:
            frame = self._closed_prices(ticker, day)
            if frame is not None:
                frames[ticker] = frame
        logger.info("Cierre del %s: %d de %d activos", day, len(frames), len(self._watchlist))

        for strategy in self._strategies.values():
            if strategy.name in self._paused:
                continue
            for signal in scan_latest(frames, strategy).itertuples():
                self._decide(
                    strategy=strategy,
                    ticker=str(signal.ticker),
                    prices=frames[str(signal.ticker)],
                    stop=float(str(signal.stop)),
                    target=float(str(signal.target)),
                    account=account,
                    day=day,
                    now=now,
                )
        evaluate_decisions(self._journal, self._prices, BENCHMARK, day)
        self._notifier.send(self.daily_summary(day, len(frames)))

    def _decide(
        self,
        *,
        strategy: Strategy,
        ticker: str,
        prices: pd.DataFrame,
        stop: float,
        target: float,
        account: AccountSnapshot,
        day: date,
        now: datetime,
    ) -> None:
        """Analiza una señal y guarda la decisión, se vaya a comprar o no."""
        price = float(prices["close"].iloc[-1])
        analysis = analyze(
            ticker=ticker,
            prices=prices,
            stop=stop,
            target=target,
            strategy=strategy,
            events=self._company_events(ticker, day),
            today=day,
        )
        reason = analysis.rejection(self._risk.profile.min_score)
        if reason is None:
            reason = self._risk_rejection(ticker, price, stop, target, account)

        if reason is not None:
            status = "discarded"
        elif self._trading_enabled:
            status, reason = "pending", "supera el análisis y el riesgo"
        else:
            status, reason = "recorded", "modo solo registrar"
        self._journal.add_decision(
            at=now,
            signal_date=day,
            ticker=ticker,
            strategy=strategy.name,
            status=status,
            reason=reason,
            score=analysis.score,
            reasoning={"components": analysis.components, "details": analysis.details},
            price=price,
            stop=stop,
            target=target,
        )
        logger.info("%s: %s (%.1f) · %s", ticker, status, analysis.score, reason)

    def _risk_rejection(
        self, ticker: str, price: float, stop: float, target: float, account: AccountSnapshot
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
        if ticker in account.position_values:
            return "riesgo: ya está en cartera"
        quantity = self._size(price, stop, tomorrow)
        if quantity == 0:
            return "riesgo: no hay hueco en la cartera para una sola acción"
        verdict = self._risk.check(Order("buy", ticker, quantity, price, stop, target), tomorrow)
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
        midnight = datetime.combine(day, datetime.min.time(), NEW_YORK)
        initial = self._journal.initial_capital
        return AccountSnapshot(
            cash=self._journal.cash,
            position_values=values,
            position_quantities=quantities,
            previous_day_equity=self._journal.equity_before(day) or initial,
            previous_week_equity=self._journal.equity_before(monday) or initial,
            buys_today=self._journal.buys_between(midnight, midnight + timedelta(days=1), "short"),
            stopped=self._journal.stopped,
        )

    def _size(self, price: float, stop: float, account: AccountSnapshot) -> int:
        """Acciones a comprar según el perfil de riesgo."""
        return position_size(
            account=account,
            price=price,
            stop=stop,
            profile=self._risk.profile,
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
