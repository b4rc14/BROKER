import { useState, type FormEvent } from "react";
import { api, type Position, type Stock } from "../api";
import { StockChart, type ChartEvent, type Levels } from "../charts";
import { count, day, money, moment, signedMoney, signedPercent } from "../format";
import { Delta, Empty, Panel, Segmented, stockLink, Table } from "../ui";
import { DecisionRow } from "./Decisions";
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

/** Formulario para cambiar el stop y el objetivo. Las líneas del gráfico se mueven a la vez. */
function LevelsForm(props: {
  position: Position;
  lowestStop: number;
  draft: Levels | null;
  setDraft: (draft: Levels | null) => void;
  reload: () => Promise<void>;
}) {
  const { position, draft, setDraft } = props;
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const levels = draft ?? position;

  async function save(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    try {
      await api(`positions/${position.id}/levels`, "PUT", { stop: levels.stop, target: levels.target });
      await props.reload();
      setDraft(null);
      setMessage({ ok: true, text: "Guardado. El agente venderá en estos precios." });
    } catch (cause) {
      setMessage({ ok: false, text: cause instanceof Error ? cause.message : "No se ha podido guardar." });
    } finally {
      setSaving(false);
    }
  }
  const field = (name: keyof Levels, title: string) => {
    const result = (levels[name] - position.entry_price) * position.quantity;
    return (
      <label>
        <strong>{title}</strong>
        <span className="field">
          <input
            type="number"
            required
            step={0.01}
            min={0.01}
            // Vacío mientras se borra para escribir otro número.
            value={Number.isNaN(levels[name]) ? "" : Math.round(levels[name] * 100) / 100}
            onChange={(event) => {
              setDraft({ stop: levels.stop, target: levels.target, [name]: event.target.valueAsNumber });
              setMessage(null);
            }}
          />
          $
        </span>
        <small>{Number.isNaN(result) ? "—" : <>Resultado aproximado: {signedMoney(result)}</>}</small>
      </label>
    );
  };

  return (
    <form className="levels" onSubmit={(event) => void save(event)}>
      {field("stop", "Vender si baja a (stop)")}
      {field("target", "Vender si sube a (objetivo)")}
      <div className="levels-actions">
        <button type="submit" className="primary" disabled={!draft || saving}>{saving ? "Guardando…" : "Guardar"}</button>
        {draft && <button type="button" onClick={() => { setDraft(null); setMessage(null); }}>Deshacer</button>}
      </div>
      <p role="status" className={message && !message.ok ? "down" : "note"}>
        {/* Al volver a arrastrar una línea, el aviso de guardado ya no vale. */}
        {message && !(message.ok && draft)
          ? message.text
          : `Escribe el precio o arrastra las líneas del gráfico. Tu perfil de riesgo permite bajar el stop hasta ${money(props.lowestStop)}.`}
      </p>
    </form>
  );
}

/** Ficha de una acción: gráfico, posición abierta, operaciones y decisiones. */
export function StockView({ data, reload }: { data: Stock; reload: () => Promise<void> }) {
  // Stop y objetivo elegidos pero sin guardar; null si no se han tocado.
  const [draft, setDraft] = useState<Levels | null>(null);
  const [range, setRange] = useState<(typeof ranges)[number][0]>("130");
  const [style, setStyle] = useState<(typeof styles)[number][0]>("line");
  const { position, trades, decisions } = data;
  const prices = data.prices.slice(-Number(range));
  const last = prices.at(-1);
  const previous = prices.at(-2);
  const first = prices[0];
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
            position={position}
            levels={draft ?? position}
            onMove={(name, price) => position && setDraft({ stop: position.stop, target: position.target, ...draft, [name]: price })}
            candles={style === "candles"}
          />
        ) : (
          <Empty>Todavía no hay precios guardados de esta acción. Los guarda el agente al cierre de la bolsa.</Empty>
        )}
        {position && data.lowest_stop !== null && (
          // La clave descarta lo que estuviera a medias si la posición cambia.
          <LevelsForm key={position.id} position={position} lowestStop={data.lowest_stop} draft={draft} setDraft={setDraft} reload={reload} />
        )}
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
