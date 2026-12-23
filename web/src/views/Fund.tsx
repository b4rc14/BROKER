import type { Fund, Settings } from "../api";
import { count, day, money, percent, signedMoney } from "../format";
import { Delta, Empty, Panel, Table } from "../ui";

/** Dinero que está en el fondo del S&P 500, con sus últimas compras y ventas. */
export function FundPanel({ fund }: { fund: Fund }) {
  return (
    <Panel title="Fondo del S&P 500" note="Aquí está el dinero que no se usa para acciones. El agente lo vende cuando hace falta para comprar.">
      <dl className="figures fund-figures">
        <div>
          <dt>Valor</dt>
          <dd>{money(fund.value)}</dd>
          <dd>{count(fund.quantity)} {fund.quantity === 1 ? "participación" : "participaciones"} de SPY</dd>
        </div>
        <div>
          <dt>Sin realizar</dt>
          <dd><Delta value={fund.unrealized}>{signedMoney(fund.unrealized)}</Delta></dd>
        </div>
        <div>
          <dt>Ganancia realizada</dt>
          <dd><Delta value={fund.realized}>{signedMoney(fund.realized)}</Delta></dd>
        </div>
      </dl>
      {fund.orders.length ? (
        <Table
          caption="Últimas compras y ventas del fondo"
          columns={[
            { title: "Fecha", cell: (row) => day(row.at) },
            { title: "Orden", cell: (row) => (row.side === "buy" ? "Compra" : "Venta") },
            { title: "Participaciones", numeric: true, cell: (row) => count(row.quantity) },
            { title: "Precio", numeric: true, cell: (row) => money(row.price) },
            { title: "Importe", numeric: true, cell: (row) => money(row.quantity * row.price) },
          ]}
          rows={fund.orders.slice(0, 8)}
        />
      ) : (
        <Empty>Todavía no se ha invertido nada en el fondo.</Empty>
      )}
    </Panel>
  );
}

function PercentField(props: { title: string; help: string; min: number; value: number; change: (value: number) => void }) {
  return (
    <label>
      <strong>{props.title}</strong>
      <span className="field">
        <input
          type="number"
          required
          min={props.min}
          max={100}
          step={1}
          value={Number.isNaN(props.value) ? "" : props.value}
          onChange={(event) => props.change(event.target.valueAsNumber)}
        />
        %
      </span>
      <small>{props.help}</small>
    </label>
  );
}

/** Ajustes del dinero que no está en acciones. */
export function FundFields({ draft, change }: { draft: Settings; change: (part: Partial<Settings>) => void }) {
  const rest = Math.max(0, 100 - draft.strategy_share_pct - draft.min_cash_pct);
  return (
    <Panel title="Dinero que no está en acciones" note="Los porcentajes son sobre el dinero de corto plazo.">
      <label className="switch">
        <input type="checkbox" checked={draft.fund_enabled} onChange={(event) => change({ fund_enabled: event.target.checked })} />
        <span>
          <strong>Invertirlo en un fondo del S&amp;P 500</strong>
          <small>Si lo desactivas, el agente vende el fondo y las estrategias pueden usar todo el dinero.</small>
        </span>
      </label>
      {draft.fund_enabled && (
        <>
          <div className="parameters">
            <PercentField
              title="Para las estrategias, como máximo"
              help="El tamaño de cada compra se calcula sobre esta parte. No limita tus órdenes a mano."
              min={1}
              value={draft.strategy_share_pct}
              change={(value) => change({ strategy_share_pct: value })}
            />
            <PercentField
              title="Siempre en efectivo"
              help="Si baja de aquí, el agente vende fondo para reponerlo."
              min={0}
              value={draft.min_cash_pct}
              change={(value) => change({ min_cash_pct: value })}
            />
          </div>
          {Number.isFinite(rest) && (
            <p className="note allocation-note">
              En el fondo habrá alrededor de un {percent(rest)}, más lo que las estrategias no estén usando. El fondo sube y baja con la bolsa.
            </p>
          )}
        </>
      )}
    </Panel>
  );
}
