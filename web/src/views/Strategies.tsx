import { useState } from "react";
import { api, type Strategies, type StrategyInfo } from "../api";
import { label, percent } from "../format";
import { Empty, Panel, Table, Ticker } from "../ui";

const choices = ["auto", "breakout", "momentum", "fundamental", "none"];
const choiceLabel = (choice: string) =>
  choice === "auto" ? "Decide el agente" : choice === "none" ? "No comprar" : label(choice);

/** Selector de la estrategia de una acción. Se guarda al elegir. */
export function StrategyChoice(props: { ticker: string; choice: string; reload: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function save(strategy: string) {
    setBusy(true);
    try {
      await api(`stocks/${encodeURIComponent(props.ticker)}/strategy`, "PUT", { strategy });
      await props.reload();
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "No se ha podido guardar.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <select
        aria-label={`Estrategia de ${props.ticker}`}
        value={props.choice}
        disabled={busy}
        onChange={(event) => void save(event.target.value)}
      >
        {choices.map((choice) => <option key={choice} value={choice}>{choiceLabel(choice)}</option>)}
      </select>
      {error && <small className="below down" role="alert">{error}</small>}
    </>
  );
}

interface Sketch {
  /** Precio inventado, de izquierda a derecha, en un lienzo de 320 × 120. */
  line: string;
  buy: [number, number];
  sell: [number, number];
  /** Nivel que explica la compra. */
  guide: string;
  guideLabel: string;
  text: string;
}
const sketches: Record<string, Sketch> = {
  breakout: {
    line: "10,84 35,62 58,80 84,60 110,78 138,61 162,74 184,52 206,38 226,44 250,20",
    buy: [184, 52],
    sell: [250, 20],
    guide: "10,58 184,58",
    guideLabel: "máximo reciente",
    text: "El precio choca varias veces con un máximo, lo supera, se compra y se vende más arriba.",
  },
  momentum: {
    line: "10,104 40,96 66,99 96,82 124,86 152,66 178,70 204,52 226,56 252,38 280,24",
    buy: [204, 52],
    sell: [280, 24],
    guide: "10,112 204,72",
    guideLabel: "media de fondo",
    text: "El precio lleva un año subiendo por encima de su media, se compra y se vende más arriba.",
  },
  fundamental: {
    line: "10,92 40,86 72,90 104,74 136,80 168,62 200,66 232,46 264,40 300,20",
    buy: [72, 90],
    sell: [300, 20],
    guide: "10,104 300,42",
    guideLabel: "beneficios",
    text: "Los beneficios crecen, el precio los sigue durante años y se vende cuando sube mucho más que ellos.",
  },
};

/** Dibujo esquemático de una compra que sale bien. No son datos reales. */
function Example({ name }: { name: string }) {
  const sketch = sketches[name];
  if (!sketch) return null;
  const [buyX, buyY] = sketch.buy;
  const [sellX, sellY] = sketch.sell;
  return (
    <figure className="sketch">
      <svg viewBox="0 0 360 125" role="img" aria-label={sketch.text}>
        <polyline className="sketch-guide" points={sketch.guide} />
        <polyline className="sketch-price" points={sketch.line} />
        <circle className="sketch-dot" cx={buyX} cy={buyY} r={5} />
        <text x={buyX + 8} y={buyY + 18}>compra</text>
        <circle className="sketch-dot" cx={sellX} cy={sellY} r={5} />
        <text x={sellX + 10} y={sellY + 4}>venta</text>
      </svg>
      <figcaption className="note">Ejemplo inventado de una compra que sale bien. Línea discontinua: {sketch.guideLabel}.</figcaption>
    </figure>
  );
}

function Rules({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <h3>{title}</h3>
      <ul>{items.map((item) => <li key={item}>{item}</li>)}</ul>
    </div>
  );
}

function StrategyCard({ info, data }: { info: StrategyInfo; data: Strategies }) {
  const noCapital = info.sleeve === "long" && !data.long_capital;
  const state = !info.enabled ? "En pausa: no compra" : noCapital ? "Sin capital asignado: no compra" : "Activa";
  return (
    <Panel
      title={label(info.name)}
      note={info.summary}
      actions={<span className={`state ${info.enabled && !noCapital ? "on" : "off"}`}>{state}</span>}
    >
      <div className="strategy">
        <div className="strategy-intro">
          <p>{info.idea}</p>
          <p><strong>Cuándo mira el mercado:</strong> {info.review}</p>
          <p><strong>Punto débil:</strong> {info.weakness}</p>
        </div>
        <Example name={info.name} />
        <Rules title="Compra si se cumple todo" items={info.buys} />
        <Rules title="Vende si pasa algo de esto" items={info.sells} />
      </div>
      <p className="note strategy-result">
        En el backtest de 2015 a 2026 ganó un <strong>{percent(info.backtest.annual_pct)}</strong> al año, con una peor caída del{" "}
        {percent(Math.abs(info.backtest.worst_drop_pct))}. El S&amp;P 500 ganó un {percent(data.index.annual_pct)}, con una caída del{" "}
        {percent(Math.abs(data.index.worst_drop_pct))}.
      </p>
    </Panel>
  );
}

/** Explicación de cada estrategia y elección para cada acción. */
export function StrategiesView({ data, reload }: { data: Strategies; reload: () => Promise<void> }) {
  const [search, setSearch] = useState("");
  const rows = data.stocks.filter((stock) => stock.id.includes(search.trim().toUpperCase()));
  return (
    <>
      <p>
        Una estrategia es un conjunto de reglas fijas que dicen cuándo comprar y cuándo vender. Ninguna ha ganado al S&amp;P 500 en
        las pruebas con datos del pasado.
      </p>
      {data.strategies.map((info) => <StrategyCard key={info.name} info={info} data={data} />)}
      <Panel
        title="Qué estrategia sigue cada acción"
        note="Elegir una estrategia no compra la acción: solo se comprará cuando se cumplan sus reglas. Lo que ya está en cartera sigue con la suya."
        actions={
          <div className="filters">
            <input type="search" aria-label="Buscar acción" placeholder="Buscar acción" value={search} onChange={(event) => setSearch(event.target.value)} />
          </div>
        }
      >
        {rows.length ? (
          <Table
            caption="Estrategia de cada acción"
            columns={[
              { title: "Acción", cell: (row) => <Ticker name={row.id} /> },
              { title: "Para comprar", cell: (row) => <StrategyChoice ticker={row.id} choice={row.choice} reload={reload} /> },
              { title: "En cartera con", cell: (row) => (row.position ? label(row.position) : "—") },
            ]}
            rows={rows}
          />
        ) : (
          <Empty>Ninguna acción coincide.</Empty>
        )}
        <p className="note allocation-note">
          Si decide el agente y varias estrategias de corto plazo dan señal el mismo día, usa la que mejor puntúe en su análisis. Largo
          plazo compra con su propio dinero y solo lo que no vaya a comprar corto plazo.
        </p>
      </Panel>
    </>
  );
}
