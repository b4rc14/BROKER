import { useEffect, useState } from "react";
import { api, type Allocation, type AllocationPreview } from "../api";
import { day, label, money, percent } from "../format";
import { Panel, Table } from "../ui";

/** Capital de cada parte y, si lo hay, el cambio de reparto en curso. */
export function AllocationPanel({ data }: { data: Allocation }) {
  const { transition } = data;
  return (
    <Panel title="Reparto del capital" note="Cada parte invierte solo su dinero. El porcentaje se cambia en Ajustes.">
      <Table
        caption="Capital de cada parte"
        columns={[
          { title: "Parte", cell: (row) => label(row.name) },
          { title: "Capital", numeric: true, cell: (row) => money(row.total) },
          { title: "De la cuenta", numeric: true, cell: (row) => percent(row.share_pct) },
          { title: "Invertido", numeric: true, cell: (row) => money(row.invested) },
          { title: "Efectivo", numeric: true, cell: (row) => money(row.cash) },
        ]}
        rows={data.sleeves.map((sleeve, index) => ({ ...sleeve, id: index }))}
      />
      {transition && (
        <p className="note allocation-note">
          Faltan por pasar {money(transition.remaining)} desde {label(transition.source).toLowerCase()}. A partir del{" "}
          {day(transition.deadline)}, el agente venderá lo que haga falta.
        </p>
      )}
    </Panel>
  );
}

/** Controles del reparto. Antes de guardar, enseña cuánto dinero se movería. */
export function AllocationFields(props: {
  saved: number;
  share: number;
  days: number;
  change: (part: { long_share_pct?: number; transition_days?: number }) => void;
}) {
  const { saved, share, days, change } = props;
  const [preview, setPreview] = useState<AllocationPreview | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setPreview(null);
    setFailed(false);
    if (share === saved) return;
    let current = true;
    // Espera a que se deje de mover el control para no hacer una petición por cada paso.
    const timer = setTimeout(() => {
      api<AllocationPreview>(`allocation/preview?long_share_pct=${share}`).then(
        (value) => current && setPreview(value),
        () => current && setFailed(true),
      );
    }, 250);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [share, saved]);

  return (
    <Panel
      title="Reparto del capital"
      note="Se aplica una vez, al guardarlo. Después, cada parte se queda con lo que gane o pierda."
    >
      <div className="parameters">
        <label>
          <strong>Corto {100 - share} % · Largo {share} %</strong>
          <input
            type="range"
            min={0}
            max={100}
            step={5}
            value={share}
            aria-valuetext={`${share} % para largo plazo`}
            onChange={(event) => change({ long_share_pct: event.target.valueAsNumber })}
          />
          <small>En el backtest, largo plazo rindió menos que el S&amp;P 500 y lo mismo que elegir al azar.</small>
        </label>
        <label>
          <strong>Días para mover el dinero</strong>
          <span className="field">
            <input
              type="number"
              required
              min={1}
              max={90}
              step={1}
              value={Number.isNaN(days) ? "" : days}
              onChange={(event) => change({ transition_days: event.target.valueAsNumber })}
            />
            días
          </span>
          <small>Al acabar, el agente vende lo que haga falta, empezando por lo que peor puntúe.</small>
        </label>
      </div>
      {share !== saved && (
        <p className="note allocation-note" role="status">
          {failed
            ? "No se ha podido calcular cuánto dinero se movería."
            : preview === null
              ? "Calculando…"
              : preview.source === null
                ? "No hay que mover dinero."
                : `Pasarán ${money(preview.amount)} de ${label(preview.source).toLowerCase()} a la otra parte: ${money(preview.free_now)} ahora mismo y ${money(preview.to_release)} durante la transición.`}
        </p>
      )}
    </Panel>
  );
}
