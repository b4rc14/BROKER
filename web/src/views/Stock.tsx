import { useState, type FormEvent } from "react";
import { api, type OrderValues, type Position, type Stock } from "../api";
import { StockChart, type ChartEvent, type Levels } from "../charts";
import { count, day, money, moment, signedMoney, signedPercent } from "../format";
import { Delta, Empty, Panel, Segmented, stockLink, Table } from "../ui";
import { DecisionRow } from "./Decisions";
import { StrategyChoice } from "./Strategies";
import { tradeColumns } from "./Trades";

// Sesiones de bolsa de cada periodo.
const ranges = [["22", "1 mes"], ["65", "3 meses"], ["130", "6 meses"], ["252", "1 año"]] as const;
const styles = [["line", "Línea"], ["candles", "Velas"]] as const;

/** Compras y ventas de esta acción, para marcarlas en el gráfico. */
function events({ position, trades }: Stock): ChartEvent[] {
  const list: ChartEvent[] = trades.flatMap((trade) => [
    { day: trade.entry_at.slice(0, 10), kind: "buy", price: trade.entry_price, quantity: trade.quantity },
    { day: trade.exit_at.slice(0, 10), kind: "sell", price: trade.exit_price, quantity: trade.quantity },
  ]);
  if (position) {
    list.push({
      day: position.opened_at.slice(0, 10),
      kind: "buy",
      price: position.entry_price,
      quantity: position.quantity,
    });
  }
  return list;
}

/** Campo de precio con lo que se ganaría o perdería si se vende ahí. */
function PriceField(props: { title: string; value: number; help: string; onChange: (value: number) => void }) {
  return (
    <label>
      <strong>{props.title}</strong>
      <span className="field">
        <input
          type="number"
          required
          step={0.01}
          min={0.01}
          // Vacío mientras se borra para escribir otro número.
          value={Number.isNaN(props.value) ? "" : Math.round(props.value * 100) / 100}
          onChange={(event) => props.onChange(event.target.valueAsNumber)}
        />
        $
      </span>
      <small>{props.help}</small>
    </label>
  );
}

/** Texto con el resultado aproximado, sin contar comisiones. */
const outcome = (levels: Levels, name: "stop" | "target", quantity: number) => {
  const result = (levels[name] - levels.entry) * quantity;
  return Number.isNaN(result) ? "—" : `Resultado aproximado: ${signedMoney(result)}`;
};

interface FormProps {
  draft: Levels | null;
  setDraft: (draft: Levels | null) => void;
  reload: () => Promise<void>;
}

/** Envía un formulario: botón ocupado mientras tanto y mensaje de resultado al acabar. */
function useSubmit() {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  async function submit(action: () => Promise<unknown>, done: string) {
    setBusy(true);
    try {
      await action();
      setMessage({ ok: true, text: done });
    } catch (cause) {
      setMessage({ ok: false, text: cause instanceof Error ? cause.message : "No se ha podido guardar." });
    } finally {
      setBusy(false);
    }
  }
  return { busy, message, setMessage, submit };
}

/** Formulario para cambiar el stop y el objetivo. Las líneas del gráfico se mueven a la vez. */
function LevelsForm({ position, lowestStop, draft, setDraft, reload }: FormProps & { position: Position; lowestStop: number }) {
  const { busy, message, setMessage, submit } = useSubmit();
  const levels = draft ?? positionLevels(position);
  function change(part: Partial<Levels>) {
    setDraft({ ...levels, ...part });
    setMessage(null);
  }
  function save(event: FormEvent) {
    event.preventDefault();
    void submit(async () => {
      await api(`positions/${position.id}/levels`, "PUT", { stop: levels.stop, target: levels.target });
      await reload();
      setDraft(null);
    }, "Guardado. El agente venderá en estos precios.");
  }

  return (
    <form className="levels" onSubmit={save}>
      <PriceField title="Vender si baja a (stop)" value={levels.stop} help={outcome(levels, "stop", position.quantity)} onChange={(stop) => change({ stop })} />
      <PriceField title="Vender si sube a (objetivo)" value={levels.target} help={outcome(levels, "target", position.quantity)} onChange={(target) => change({ target })} />
      <div className="levels-actions">
        <button type="submit" className="primary" disabled={!draft || busy}>{busy ? "Guardando…" : "Guardar"}</button>
        {draft && <button type="button" onClick={() => { setDraft(null); setMessage(null); }}>Deshacer</button>}
      </div>
      <p role="status" className={message && !message.ok ? "down" : "note"}>
        {/* Al volver a arrastrar una línea, el aviso de guardado ya no vale. */}
        {message && !(message.ok && draft)
          ? message.text
          : `Escribe el precio o arrastra las líneas del gráfico. Tu perfil de riesgo permite bajar el stop hasta ${money(lowestStop)}.`}
      </p>
    </form>
  );
}

/** Orden de compra a un precio elegido: botón para crearla, formulario u orden que está esperando. */
function OrderForm({ data, draft, setDraft, reload }: FormProps & { data: Stock }) {
  const { order, suggested_order: suggested, ticker } = data;
  const { busy, message, setMessage, submit } = useSubmit();
  const [quantity, setQuantity] = useState(0);
  const price = data.prices.at(-1)?.close ?? 0;
  const status = message && <p role="status" className={message.ok ? "note" : "down"}>{message.text}</p>;

  if (order) {
    const cancel = () =>
      submit(async () => {
        await api(`orders/${order.id}/cancel`, "POST");
        await reload();
      }, "Orden cancelada.");
    return (
      <div className="levels">
        <p>
          <strong>Orden esperando:</strong> comprar {count(order.quantity)} {order.quantity === 1 ? "acción" : "acciones"} si baja a{" "}
          {money(order.limit_price)}, con stop en {money(order.stop)} y objetivo en {money(order.target)}.
        </p>
        <button type="button" disabled={busy} onClick={() => void cancel()}>Cancelar orden</button>
        {status}
      </div>
    );
  }
  if (!suggested) return null;
  if (!draft) {
    return (
      <div className="levels">
        <button
          type="button"
          className="primary"
          onClick={() => {
            setQuantity(suggested.quantity);
            setDraft(orderLevels(suggested));
            setMessage(null);
          }}
        >
          Crear orden de compra
        </button>
        {status}
      </div>
    );
  }

  function change(part: Partial<Levels>) {
    if (draft) setDraft({ ...draft, ...part });
    setMessage(null);
  }
  function save(event: FormEvent) {
    event.preventDefault();
    if (!draft) return;
    const body = { ticker, quantity, limit_price: draft.entry, stop: draft.stop, target: draft.target };
    void submit(async () => {
      await api("orders", "POST", body);
      await reload();
      setDraft(null);
    }, "Orden creada. El agente comprará cuando llegue a ese precio.");
  }
  const total = quantity * draft.entry;
  return (
    <form className="levels" onSubmit={save}>
      <label>
        <strong>Acciones</strong>
        <span className="field">
          <input
            type="number"
            required
            min={1}
            step={1}
            value={Number.isNaN(quantity) ? "" : quantity}
            onChange={(event) => { setQuantity(event.target.valueAsNumber); setMessage(null); }}
          />
        </span>
        <small>{Number.isNaN(total) ? "—" : `Unos ${money(total)}`}</small>
      </label>
      <PriceField
        title="Comprar si baja a"
        value={draft.entry}
        help={Number.isNaN(draft.entry) ? "—" : `${signedPercent((draft.entry / price - 1) * 100)} respecto al precio actual`}
        onChange={(entry) => change({ entry })}
      />
      <PriceField title="Vender si baja a (stop)" value={draft.stop} help={outcome(draft, "stop", quantity)} onChange={(stop) => change({ stop })} />
      <PriceField title="Vender si sube a (objetivo)" value={draft.target} help={outcome(draft, "target", quantity)} onChange={(target) => change({ target })} />
      <div className="levels-actions">
        <button type="submit" className="primary" disabled={busy}>{busy ? "Creando…" : "Crear orden"}</button>
        <button type="button" onClick={() => { setDraft(null); setMessage(null); }}>Descartar</button>
      </div>
      {status ?? (
        <p className="note">
          {draft.entry >= price
            ? "Ya cotiza a ese precio o por debajo: el agente comprará en cuanto pueda, con la bolsa abierta."
            : "Escribe los precios o arrastra las líneas del gráfico. Los valores iniciales son solo un punto de partida."}{" "}
          La orden espera hasta que se cumpla o la canceles, y pasa por los mismos límites de riesgo que las compras del agente.
        </p>
      )}
    </form>
  );
}

const positionLevels = (position: Position): Levels => ({ entry: position.entry_price, stop: position.stop, target: position.target });
const orderLevels = (order: OrderValues): Levels => ({ entry: order.limit_price, stop: order.stop, target: order.target });

/** Ficha de una acción: gráfico, posición abierta, operaciones y decisiones. */
export function StockView({ data, reload }: { data: Stock; reload: () => Promise<void> }) {
  // Precios elegidos pero sin guardar; null si no se han tocado.
  const [draft, setDraft] = useState<Levels | null>(null);
  const [range, setRange] = useState<(typeof ranges)[number][0]>("130");
  const [style, setStyle] = useState<(typeof styles)[number][0]>("line");
  const { position, trades, decisions } = data;
  const prices = data.prices.slice(-Number(range));
  const last = prices.at(-1);
  const previous = prices.at(-2);
  const first = prices[0];
  const { order, suggested_order: suggested } = data;
  // Niveles guardados: los de la posición, los de la orden o, al crear una, los propuestos.
  const saved = position ? positionLevels(position) : order ? orderLevels(order) : draft && suggested ? orderLevels(suggested) : null;
  const live = position !== null && !position.price_is_close;

  function back() {
    // Si se ha entrado directamente en la ficha, no hay página anterior.
    if (history.length > 1) history.back();
    else location.hash = "cartera";
  }

  return (
    <>
      <div className="stock-nav">
        <button type="button" onClick={back}>← Volver</button>
        <label>
          Ver otra acción
          <select value={data.ticker} onChange={(event) => { location.hash = stockLink(event.target.value); }}>
            {data.tickers.map((ticker) => <option key={ticker}>{ticker}</option>)}
          </select>
        </label>
      </div>

      <section className="headline" aria-label="Precio y posición">
        <div className="hero">
          <h1>{data.ticker}</h1>
          <strong>{last ? money(last.close) : "—"}</strong>
          {last && previous && (
            <p>
              <Delta value={last.close - previous.close}>
                {signedMoney(last.close - previous.close)} ({signedPercent((last.close / previous.close - 1) * 100)})
              </Delta>{" "}
              en la última sesión
            </p>
          )}
        </div>
        {position ? (
          <dl className="figures">
            <div>
              <dt>Ganancia o pérdida</dt>
              <dd><Delta value={position.pnl}>{signedMoney(position.pnl)}</Delta></dd>
              <dd>{signedPercent(position.pnl_pct)}</dd>
            </div>
            <div>
              <dt>En cartera</dt>
              <dd>{count(position.quantity)} {position.quantity === 1 ? "acción" : "acciones"}</dd>
              <dd>valen {money(position.value)}</dd>
            </div>
            <div>
              <dt>Precio de entrada</dt>
              <dd>{money(position.entry_price)}</dd>
              <dd>{day(position.opened_at)}</dd>
            </div>
            <div>
              <dt>Stop</dt>
              <dd>{money(position.stop)}</dd>
              <dd>a {signedPercent((position.stop / position.price - 1) * 100)}</dd>
            </div>
            <div>
              <dt>Objetivo</dt>
              <dd>{money(position.target)}</dd>
              <dd>a {signedPercent((position.target / position.price - 1) * 100)}</dd>
            </div>
          </dl>
        ) : (
          <p className="note">No está en cartera ahora mismo.</p>
        )}
      </section>

      <Panel
        title="Precio"
        note={
          last && first && (
            <>
              <Delta value={last.close - first.close}>{signedPercent((last.close / first.close - 1) * 100)}</Delta> en el periodo ·{" "}
              {live ? `último precio, ${moment(position.price_at)}` : `cierre del ${day(last.day)}`}
            </>
          )
        }
        actions={
          <div className="filters">
            <Segmented label="Tipo de gráfico" options={styles} value={style} onChange={setStyle} />
            <Segmented label="Periodo" options={ranges} value={range} onChange={setRange} />
          </div>
        }
      >
        {prices.length > 1 ? (
          // La clave reinicia el cursor al cambiar de periodo.
          <StockChart
            key={range}
            ticker={data.ticker}
            prices={prices}
            events={events(data)}
            levels={draft ?? saved}
            saved={saved}
            entryLabel={position ? "Entrada" : "Comprar"}
            movable={position ? ["stop", "target"] : draft ? ["entry", "stop", "target"] : []}
            onMove={(name, price) => saved && setDraft({ ...saved, ...draft, [name]: price })}
            candles={style === "candles"}
          />
        ) : (
          <Empty>Todavía no hay precios guardados de esta acción. Los guarda el agente al cierre de la bolsa.</Empty>
        )}
        {position && data.lowest_stop !== null && (
          // La clave descarta lo que estuviera a medias si la posición cambia.
          <LevelsForm key={position.id} position={position} lowestStop={data.lowest_stop} draft={draft} setDraft={setDraft} reload={reload} />
        )}
        {!position && <OrderForm data={data} draft={draft} setDraft={setDraft} reload={reload} />}
      </Panel>

      <Panel
        title="Estrategia para comprarla"
        note={
          position
            ? "Se usará en la próxima compra. La posición que ya tienes sigue con la suya."
            : "Elegir una no la compra: el agente esperará a que se cumplan sus reglas. No afecta a tus órdenes a mano."
        }
        actions={<StrategyChoice ticker={data.ticker} choice={data.strategy_choice} reload={reload} />}
      >
        <p className="note allocation-note"><a href="#estrategias">Cómo funciona cada estrategia</a></p>
      </Panel>

      <Panel title={`Operaciones cerradas de ${data.ticker}`}>
        {trades.length ? <Table caption="Operaciones cerradas" columns={tradeColumns.slice(1)} rows={trades} /> : <Empty>Ninguna por ahora.</Empty>}
      </Panel>
      <Panel title={`Decisiones sobre ${data.ticker}`}>
        {decisions.length ? decisions.map((row) => <DecisionRow key={row.id} row={row} />) : <Empty>El agente no ha visto ninguna oportunidad en esta acción.</Empty>}
      </Panel>
    </>
  );
}
