import { useState } from "react";
import { api, type BuyOrder, type Position } from "../api";
import { RangeTrack } from "../charts";
import { count, day, label, moment, money, percent, score, signedEuros, signedMoney, signedPercent } from "../format";
import { Delta, Empty, Table, Ticker, Two, type Column } from "../ui";

const main: Column<Position>[] = [
  { title: "Acción", cell: (row) => <Ticker name={row.ticker} /> },
  { title: "Acciones", numeric: true, cell: (row) => count(row.quantity) },
  { title: "Precio de entrada", numeric: true, cell: (row) => money(row.entry_price) },
  { title: "Precio actual", numeric: true, cell: (row) => money(row.price) },
  {
    title: "Ganancia o pérdida",
    numeric: true,
    cell: (row) => (
      <Delta value={row.pnl}>
        <Two main={signedMoney(row.pnl)} detail={signedPercent(row.pnl_pct)} />
      </Delta>
    ),
  },
  { title: "Stop → objetivo", cell: (row) => <RangeTrack position={row} /> },
];

const extra: Column<Position>[] = [
  {
    title: "Valor y peso",
    numeric: true,
    cell: (row) => <Two main={money(row.value)} detail={percent(row.weight_pct)} />,
  },
  { title: "En euros", numeric: true, cell: (row) => signedEuros(row.pnl_eur) },
  {
    title: "Comprada",
    cell: (row) => (
      <Two main={day(row.opened_at)} detail={row.sessions === 1 ? "1 sesión" : `${row.sessions} sesiones`} />
    ),
  },
  { title: "Estrategia", cell: (row) => label(row.strategy) },
  // Lo comprado a mano no pasa por el análisis.
  { title: "Puntuación", numeric: true, cell: (row) => (row.strategy === "manual" ? "—" : score(row.score)) },
];

/** Tabla de posiciones abiertas. `full` añade las columnas de detalle. */
export function PositionsTable({ rows, full = false }: { rows: Position[]; full?: boolean }) {
  if (rows.length === 0) {
    return <Empty>No hay acciones en cartera. El agente comprará cuando una señal supere el análisis y el riesgo.</Empty>;
  }
  return <Table caption="Posiciones abiertas" columns={full ? [...main, ...extra] : main} rows={rows} />;
}

const orderStatus: Record<string, string> = { active: "Esperando", executed: "Comprada", cancelled: "Cancelada" };

/** Órdenes de compra puestas a mano, con las últimas ya cerradas. */
export function OrdersTable({ rows, reload }: { rows: BuyOrder[]; reload: () => Promise<void> }) {
  const [error, setError] = useState<string | null>(null);
  async function cancel(id: number) {
    try {
      await api(`orders/${id}/cancel`, "POST");
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "No se ha podido cancelar.");
    }
    await reload();
  }
  if (rows.length === 0) {
    return <Empty>No has puesto ninguna. Entra en la ficha de una acción que no tengas y pulsa «Crear orden de compra».</Empty>;
  }
  return (
    <>
      {error && <p className="down order-error" role="alert">{error}</p>}
      <Table
        caption="Tus órdenes de compra"
        columns={[
          { title: "Acción", cell: (row) => <Ticker name={row.ticker} /> },
          { title: "Acciones", numeric: true, cell: (row) => count(row.quantity) },
          { title: "Comprar si baja a", numeric: true, cell: (row) => money(row.limit_price) },
          { title: "Stop", numeric: true, cell: (row) => money(row.stop) },
          { title: "Objetivo", numeric: true, cell: (row) => money(row.target) },
          { title: "Creada", cell: (row) => day(row.created_at) },
          {
            title: "Estado",
            cell: (row) =>
              row.status === "cancelled" ? <Two main="Cancelada" detail={row.reason} /> : (orderStatus[row.status] ?? row.status),
          },
          {
            title: "",
            cell: (row) => row.status === "active" && <button type="button" onClick={() => void cancel(row.id)}>Cancelar</button>,
          },
        ]}
        rows={rows}
      />
    </>
  );
}

/** De cuándo son los precios mostrados. */
export function pricesNote(rows: Position[]): string | undefined {
  const [first] = rows;
  if (!first) return undefined;
  const oldest = rows.reduce((a, b) => (a.price_at < b.price_at ? a : b), first);
  return oldest.price_is_close ? `Precios al cierre del ${day(oldest.price_at)}` : `Precios desde las ${moment(oldest.price_at)}`;
}
