import { useState } from "react";
import type { Decision, EquityPoint, Overview, Position } from "../api";
import { EquityChart } from "../charts";
import { count, day, money, percent, score as points1, signedEuros, signedMoney, signedPercent } from "../format";
import { Delta, Empty, Panel, Segmented } from "../ui";
import { DecisionRow } from "./Decisions";
import { PositionsTable, pricesNote } from "./Portfolio";

const ranges = [["22", "1 mes"], ["65", "3 meses"], ["0", "Todo"]] as const;

export function HomeView(props: { overview: Overview; positions: Position[]; equity: EquityPoint[]; decisions: Decision[] }) {
  const { overview, positions, decisions } = props;
  const [range, setRange] = useState<(typeof ranges)[number][0]>("0");
  // slice(-0) devuelve todo.
  const points = props.equity.slice(-Number(range));
  const difference = overview.benchmark_return_pct === null ? null : overview.return_pct - overview.benchmark_return_pct;

  return (
    <>
      <section className="headline" aria-label="Cifras principales">
        <div className="hero">
          <p>Valor de la cuenta</p>
          <strong>{money(overview.equity)}</strong>
          <p>
            <Delta value={overview.return_pct}>{signedPercent(overview.return_pct)}</Delta> desde {money(overview.initial_capital)}
            {difference !== null && (
              <> · {points1(Math.abs(difference))} puntos {difference >= 0 ? "más" : "menos"} que el S&amp;P 500</>
            )}
          </p>
        </div>
        <dl className="figures">
          <div>
            <dt>Realizado en acciones</dt>
            <dd><Delta value={overview.realized}>{signedMoney(overview.realized)}</Delta></dd>
            <dd>{signedEuros(overview.realized_eur)}</dd>
          </div>
          <div>
            <dt>Sin realizar en acciones</dt>
            <dd><Delta value={overview.unrealized}>{signedMoney(overview.unrealized)}</Delta></dd>
            <dd>{count(overview.positions)} en cartera</dd>
          </div>
          {overview.fund.quantity > 0 && (
            <div>
              <dt>Fondo S&amp;P 500</dt>
              <dd>{money(overview.fund.value)}</dd>
              <dd>{percent((overview.fund.value / overview.equity) * 100)} de la cuenta</dd>
            </div>
          )}
          <div>
            <dt>Efectivo</dt>
            <dd>{money(overview.cash)}</dd>
            <dd>{percent((overview.cash / overview.equity) * 100)} de la cuenta</dd>
          </div>
          <div>
            <dt>Operaciones cerradas</dt>
            <dd>{count(overview.trades)}</dd>
            <dd>{overview.trades ? `${percent((overview.wins / overview.trades) * 100)} ganadoras` : "ninguna todavía"}</dd>
          </div>
        </dl>
      </section>

      <Panel
        title="Evolución"
        note={props.equity.length ? `Al cierre de cada sesión, hasta el ${day(props.equity.at(-1)?.day ?? "")}` : undefined}
        actions={props.equity.length > 22 && <Segmented label="Periodo" options={ranges} value={range} onChange={setRange} />}
      >
        {points.length > 1 ? <EquityChart points={points} /> : <Empty>La gráfica aparecerá cuando haya al menos dos cierres registrados.</Empty>}
      </Panel>

      <Panel title="En cartera" note={pricesNote(positions)}>
        <PositionsTable rows={positions} />
      </Panel>

      <Panel title="Últimas decisiones">
        {decisions.length ? decisions.slice(0, 6).map((row) => <DecisionRow key={row.id} row={row} />) : <Empty>El agente todavía no ha analizado ninguna oportunidad.</Empty>}
      </Panel>
    </>
  );
}
