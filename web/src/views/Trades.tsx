import { useState } from "react";
import type { Summary, Trade, Trades } from "../api";
import { MonthlyBars } from "../charts";
import { count, day, label, money, month, percent, signedEuros, signedMoney, signedPercent } from "../format";
import { Delta, Empty, Panel, Segmented, Table, Ticker, Two, type Column } from "../ui";

export const tradeColumns: Column<Trade>[] = [
  { title: "Acción", cell: (row) => <Ticker name={row.ticker} /> },
  { title: "Acciones", numeric: true, cell: (row) => count(row.quantity) },
  { title: "Precio de entrada", numeric: true, cell: (row) => <Two main={money(row.entry_price)} detail={day(row.entry_at)} /> },
  { title: "Precio de salida", numeric: true, cell: (row) => <Two main={money(row.exit_price)} detail={day(row.exit_at)} /> },
  {
    title: "Ganancia o pérdida",
    numeric: true,
    cell: (row) => (
      <Delta value={row.pnl}>
        <Two main={signedMoney(row.pnl)} detail={signedPercent(row.return_pct)} />
      </Delta>
    ),
  },
  { title: "En euros", numeric: true, cell: (row) => signedEuros(row.pnl_eur) },
  { title: "Motivo", cell: (row) => <span title={row.note || undefined}>{label(row.reason)}</span> },
  { title: "Días", numeric: true, cell: (row) => count(row.days) },
  { title: "Comisiones", numeric: true, cell: (row) => money(row.commissions) },
  { title: "Estrategia", cell: (row) => label(row.strategy) },
];

const groups = [
  ["by_month", "Mes"],
  ["by_year", "Año"],
  ["by_strategy", "Estrategia"],
  ["by_ticker", "Acción"],
] as const;
const results = [["all", "Todas"], ["gain", "Ganadoras"], ["loss", "Perdedoras"]] as const;

/** Descarga las operaciones en CSV, con separadores que Excel en español entiende. */
function download(rows: Trade[]) {
  const fields = [
    "ticker", "strategy", "quantity", "entry_at", "entry_price", "exit_at", "exit_price",
    "commissions", "entry_fx", "exit_fx", "pnl", "return_pct", "pnl_eur", "reason", "note",
  ] as const;
  const text = (value: string | number | null) =>
    typeof value === "number" ? String(value).replace(".", ",") : (value ?? "");
  const lines = [fields.join(";"), ...rows.map((row) => fields.map((field) => text(row[field])).join(";"))];
  // El primer carácter (BOM) le dice a Excel que el archivo es UTF-8.
  const url = URL.createObjectURL(new Blob(["\ufeff" + lines.join("\r\n")], { type: "text/csv" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "operaciones.csv";
  link.click();
  URL.revokeObjectURL(url);
}

export function TradesView({ data }: { data: Trades }) {
  const [group, setGroup] = useState<(typeof groups)[number][0]>("by_month");
  const [result, setResult] = useState<(typeof results)[number][0]>("all");
  const [ticker, setTicker] = useState("");

  if (data.trades.length === 0) {
    return (
      <Panel title="Operaciones cerradas">
        <Empty>Todavía no se ha cerrado ninguna operación. Aparecerán aquí al vender una posición.</Empty>
      </Panel>
    );
  }
  const rows = data.trades.filter(
    (row) =>
      row.ticker.includes(ticker.trim().toUpperCase()) &&
      (result === "all" || (result === "gain") === row.pnl > 0),
  );
  const total = rows.reduce((sum, row) => sum + row.pnl, 0);
  const summary: Column<Summary & { id: string }>[] = [
    { title: groups.find(([key]) => key === group)?.[1] ?? "", cell: (row) =>
        group === "by_month" ? month(row.key) : group === "by_ticker" ? <Ticker name={row.key} /> : label(row.key) },
    { title: "Operaciones", numeric: true, cell: (row) => count(row.trades) },
    { title: "Ganadoras", numeric: true, cell: (row) => percent((row.wins / row.trades) * 100) },
    { title: "Resultado", numeric: true, cell: (row) => <Delta value={row.pnl}>{signedMoney(row.pnl)}</Delta> },
    { title: "En euros", numeric: true, cell: (row) => signedEuros(row.pnl_eur) },
  ];

  return (
    <>
      <div className="columns">
        <Panel title="Resultado por mes" note="Operaciones cerradas, en dólares">
          <MonthlyBars rows={data.by_month} />
        </Panel>
        <Panel title="Resumen" actions={<Segmented label="Agrupar por" options={groups} value={group} onChange={setGroup} />}>
          <Table caption="Resumen de operaciones" columns={summary} rows={data[group].map((row) => ({ ...row, id: row.key }))} />
        </Panel>
      </div>
      <Panel
        title="Operaciones cerradas"
        note={<>{count(rows.length)} operaciones · <Delta value={total}>{signedMoney(total)}</Delta></>}
        actions={
          <div className="filters">
            <input
              type="search"
              placeholder="Buscar acción"
              aria-label="Buscar acción"
              value={ticker}
              onChange={(event) => setTicker(event.target.value)}
            />
            <Segmented label="Resultado" options={results} value={result} onChange={setResult} />
            <button type="button" onClick={() => download(rows)}>Descargar CSV</button>
          </div>
        }
      >
        {rows.length ? <Table caption="Operaciones cerradas" columns={tradeColumns} rows={rows} /> : <Empty>Ninguna operación coincide con el filtro.</Empty>}
      </Panel>
    </>
  );
}
