import type { Position } from "../api";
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
  { title: "Puntuación", numeric: true, cell: (row) => score(row.score) },
];

/** Tabla de posiciones abiertas. `full` añade las columnas de detalle. */
export function PositionsTable({ rows, full = false }: { rows: Position[]; full?: boolean }) {
  if (rows.length === 0) {
    return <Empty>No hay acciones en cartera. El agente comprará cuando una señal supere el análisis y el riesgo.</Empty>;
  }
  return <Table caption="Posiciones abiertas" columns={full ? [...main, ...extra] : main} rows={rows} />;
}

/** De cuándo son los precios mostrados. */
export function pricesNote(rows: Position[]): string | undefined {
  const [first] = rows;
  if (!first) return undefined;
  const oldest = rows.reduce((a, b) => (a.price_at < b.price_at ? a : b), first);
  return oldest.price_is_close ? `Precios al cierre del ${day(oldest.price_at)}` : `Precios desde las ${moment(oldest.price_at)}`;
}
