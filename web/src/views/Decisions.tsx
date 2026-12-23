import { useState } from "react";
import type { Decision } from "../api";
import { count, day, label, money, score, signedPercent } from "../format";
import { Delta, Empty, Panel, Segmented, Ticker } from "../ui";

const statuses: Record<string, string> = {
  executed: "Comprada",
  pending: "Pendiente",
  discarded: "Descartada",
  cancelled: "Cancelada",
  recorded: "Solo registrada",
};
const filters = [
  ["all", "Todas"],
  ["executed", "Compradas"],
  ["discarded", "Descartadas"],
  ["cancelled", "Canceladas"],
] as const;
const horizons: Record<number, string> = { 1: "1 día", 7: "1 semana", 30: "1 mes", 91: "3 meses" };

/** Una decisión. Se despliega para ver el razonamiento y lo que pasó después. */
export function DecisionRow({ row }: { row: Decision }) {
  return (
    <details className="decision">
      <summary>
        <span className={`tag ${row.status}`}>{statuses[row.status] ?? row.status}</span>
        <Ticker name={row.ticker} />
        <span className="decision-reason">{row.reason}</span>
        <span className="decision-score" title="Puntuación del análisis, de 0 a 10">{row.strategy === "manual" ? "—" : score(row.score)}</span>
        <time dateTime={row.signal_date}>{day(row.signal_date)}</time>
      </summary>
      <div className="decision-body">
        <div>
          <h3>Puntuación</h3>
          {row.strategy === "manual" && <p className="note">Es una orden tuya: no pasa por el análisis.</p>}
          <dl className="components">
            {Object.entries(row.components).map(([name, value]) => (
              <div key={name}>
                <dt>{label(name)}</dt>
                <dd>
                  <span className="meter" aria-hidden="true"><i style={{ width: `${value * 10}%` }} /></span>
                  {score(value)}
                </dd>
              </div>
            ))}
          </dl>
        </div>
        <div>
          <h3>Razonamiento</h3>
          <ul>{row.details.map((text) => <li key={text}>{text}</li>)}</ul>
          <p className="note">
            Precio {money(row.price)} · stop {money(row.stop)} · objetivo {money(row.target)} · {label(row.strategy)}
          </p>
        </div>
        <div>
          <h3>Qué pasó después</h3>
          {row.evaluations.length === 0 ? (
            <p className="note">Todavía no ha pasado un día.</p>
          ) : (
            <table className="compact">
              <thead><tr><th scope="col">Plazo</th><th scope="col" className="num">Acción</th><th scope="col" className="num">S&amp;P 500</th></tr></thead>
              <tbody>
                {row.evaluations.map((item) => (
                  <tr key={item.horizon_days}>
                    <td>{horizons[item.horizon_days] ?? `${item.horizon_days} días`}</td>
                    <td className="num"><Delta value={item.return_pct}>{signedPercent(item.return_pct)}</Delta></td>
                    <td className="num">{signedPercent(item.benchmark_return_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </details>
  );
}

export function DecisionsView({ rows }: { rows: Decision[] }) {
  const [filter, setFilter] = useState<(typeof filters)[number][0]>("all");
  const shown = rows.filter((row) => filter === "all" || row.status === filter);
  return (
    <Panel
      title="Decisiones"
      note={`${count(shown.length)} oportunidades analizadas, se compraran o no`}
      actions={<Segmented label="Filtrar" options={filters} value={filter} onChange={setFilter} />}
    >
      {shown.length ? shown.map((row) => <DecisionRow key={row.id} row={row} />) : <Empty>No hay decisiones de este tipo.</Empty>}
    </Panel>
  );
}
