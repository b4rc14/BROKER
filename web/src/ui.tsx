// Piezas pequeñas que se repiten en varias pantallas.
import type { ReactNode } from "react";

/** Importe o porcentaje con color según el signo. El signo va escrito: no depende del color. */
export function Delta({ value, children }: { value: number; children: ReactNode }) {
  return <span className={value > 0 ? "up" : value < 0 ? "down" : undefined}>{children}</span>;
}

/** Dato principal con otro secundario debajo. Ahorra columnas en las tablas. */
export function Two({ main, detail }: { main: string; detail: string }) {
  return (
    <>
      {main}
      <small className="below">{detail}</small>
    </>
  );
}

/** Dirección de la ficha de una acción dentro del panel. */
export const stockLink = (ticker: string) => `accion/${encodeURIComponent(ticker)}`;

/** Nombre de una acción con enlace a su ficha. */
export function Ticker({ name }: { name: string }) {
  return <a className="ticker" href={`#${stockLink(name)}`}>{name}</a>;
}

export function Panel(props: { title: string; note?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="panel">
      <header className="panel-head">
        <div>
          <h2>{props.title}</h2>
          {props.note && <p className="note">{props.note}</p>}
        </div>
        {props.actions}
      </header>
      {props.children}
    </section>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="empty">{children}</p>;
}

/** Grupo de botones para elegir una opción. */
export function Segmented<T extends string>(props: {
  label: string;
  options: readonly (readonly [T, string])[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div className="segmented" role="group" aria-label={props.label}>
      {props.options.map(([value, text]) => (
        <button key={value} type="button" aria-pressed={value === props.value} onClick={() => props.onChange(value)}>
          {text}
        </button>
      ))}
    </div>
  );
}

export interface Column<T> {
  title: string;
  cell: (row: T) => ReactNode;
  /** Las columnas numéricas se alinean a la derecha para comparar cifras. */
  numeric?: boolean;
}

export function Table<T extends { id: number | string }>(props: { caption: string; columns: Column<T>[]; rows: T[] }) {
  return (
    <div className="table-scroll" tabIndex={0} role="region" aria-label={props.caption}>
      <table>
        <caption className="sr-only">{props.caption}</caption>
        <thead>
          <tr>
            {props.columns.map((column) => (
              <th key={column.title} scope="col" className={column.numeric ? "num" : undefined}>
                {column.title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {props.rows.map((row) => (
            <tr key={row.id}>
              {props.columns.map((column) => (
                <td key={column.title} className={column.numeric ? "num" : undefined}>
                  {column.cell(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
