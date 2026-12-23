import { useState, type FormEvent } from "react";
import { api, type RiskProfile, type Settings, type SettingsResponse } from "../api";
import { label, moment, percent, score } from "../format";
import { Empty, Panel, Table } from "../ui";
import { AllocationFields } from "./Allocation";
import { FundFields } from "./Fund";

// Explicación y unidad de cada parámetro, en el orden en que se muestran.
const parameters: [name: string, unit: string, help: string][] = [
  ["breakout_window", "sesiones", "Compra si el cierre supera el máximo de estos días."],
  ["trend_window", "sesiones", "El precio tiene que estar por encima de su media de estos días."],
  ["min_relative_volume", "veces", "Volumen del día comparado con el habitual."],
  ["volume_window", "sesiones", "Días con los que se calcula el volumen habitual."],
  ["max_rsi", "de 100", "Por encima se considera que ha subido demasiado deprisa."],
  ["rsi_window", "sesiones", "Días con los que se calcula el RSI."],
  ["stop_atr", "× ATR", "Pérdida a la que se vende, en movimientos diarios normales."],
  ["target_atr", "× ATR", "Ganancia a la que se vende, en movimientos diarios normales."],
  ["atr_window", "sesiones", "Días con los que se mide el movimiento normal (ATR)."],
  ["max_holding_days", "sesiones", "Se vende al llegar a este plazo. También cuenta para lo que ya está en cartera."],
];

const share = (value: number) => percent(value * 100);
const profileRows: [string, (profile: RiskProfile) => string][] = [
  ["Riesgo por operación", (p) => share(p.risk_per_trade)],
  ["Peso máximo de una acción", (p) => share(p.max_position_pct)],
  ["Dinero invertido como máximo", (p) => share(p.max_exposure_pct)],
  ["Posiciones abiertas", (p) => String(p.max_open_positions)],
  ["Compras al día", (p) => String(p.max_buys_per_day)],
  ["Pérdida diaria que frena las compras", (p) => share(p.max_daily_loss_pct)],
  ["Pérdida semanal que frena las compras", (p) => share(p.max_weekly_loss_pct)],
  ["Puntuación mínima", (p) => score(p.min_score)],
];

export function SettingsView({ data, reload }: { data: SettingsResponse; reload: () => Promise<void> }) {
  const [draft, setDraft] = useState<Settings>(data.settings);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const changed = JSON.stringify(draft) !== JSON.stringify(data.settings);

  function change(part: Partial<Settings>) {
    setDraft({ ...draft, ...part });
    setMessage(null);
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    try {
      await api("settings", "PUT", draft);
      await reload();
      setMessage({ ok: true, text: "Guardado. El agente lo aplicará en su próximo ciclo." });
    } catch (cause) {
      setMessage({ ok: false, text: cause instanceof Error ? cause.message : "No se ha podido guardar." });
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <form onSubmit={(event) => void save(event)}>
        <Panel title="Funcionamiento">
          <label className="switch">
            <input type="checkbox" checked={draft.trading_enabled} onChange={(event) => change({ trading_enabled: event.target.checked })} />
            <span><strong>Operar con el broker simulado</strong><small>Desactivado, el agente solo registra lo que habría hecho.</small></span>
          </label>
          <label className="switch">
            <input type="checkbox" checked={draft.breakout_enabled} onChange={(event) => change({ breakout_enabled: event.target.checked })} />
            <span><strong>Estrategia de ruptura (corto plazo)</strong><small>En pausa no busca compras nuevas, pero sigue vigilando lo que hay en cartera.</small></span>
          </label>
          <label className="switch">
            <input type="checkbox" checked={draft.momentum_enabled} onChange={(event) => change({ momentum_enabled: event.target.checked })} />
            <span><strong>Estrategia de momentum (corto plazo)</strong><small>En pausa no busca compras nuevas, pero sigue vigilando lo que hay en cartera.</small></span>
          </label>
          <label className="switch">
            <input type="checkbox" checked={draft.long_term_enabled} onChange={(event) => change({ long_term_enabled: event.target.checked })} />
            <span><strong>Estrategia de largo plazo</strong><small>Solo compra si tiene parte del capital. En pausa no compra, pero sigue vendiendo cuando toca.</small></span>
          </label>
        </Panel>

        <FundFields draft={draft} change={change} />

        <AllocationFields
          saved={data.settings.long_share_pct}
          share={draft.long_share_pct}
          days={draft.transition_days}
          change={change}
        />

        <Panel title="Perfil de riesgo" note="Los topes duros están en el código y no se pueden cambiar desde aquí.">
          <div className="table-scroll">
            <table className="profiles">
              <thead>
                <tr>
                  <th scope="col"><span className="sr-only">Límite</span></th>
                  {data.profiles.map((profile) => (
                    <th key={profile.name} scope="col" className={profile.name === draft.risk_profile ? "num chosen" : "num"}>
                      <label>
                        <input
                          type="radio"
                          name="profile"
                          checked={profile.name === draft.risk_profile}
                          onChange={() => change({ risk_profile: profile.name })}
                        />
                        {label(profile.name)}
                      </label>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {profileRows.map(([title, value]) => (
                  <tr key={title}>
                    <th scope="row">{title}</th>
                    {data.profiles.map((profile) => (
                      <td key={profile.name} className={profile.name === draft.risk_profile ? "num chosen" : "num"}>{value(profile)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel
          title="Parámetros de la estrategia de ruptura"
          note="Prueba cualquier cambio en el backtest antes de guardarlo aquí."
          actions={<button type="button" onClick={() => change({ breakout: data.defaults })}>Valores por defecto</button>}
        >
          <div className="parameters">
            {parameters.map(([name, unit, help]) => {
              const [min, max] = data.limits[name] ?? [0, 0];
              const whole = Number.isInteger(data.defaults[name]) && unit === "sesiones";
              return (
                <label key={name}>
                  <strong>{label(name)}</strong>
                  <span className="field">
                    <input
                      type="number"
                      required
                      min={min}
                      max={max}
                      step={whole ? 1 : 0.1}
                      // Vacío mientras se borra para escribir otro número.
                      value={Number.isNaN(draft.breakout[name]) ? "" : draft.breakout[name]}
                      onChange={(event) => change({ breakout: { ...draft.breakout, [name]: event.target.valueAsNumber } })}
                    />
                    {unit}
                  </span>
                  <small>{help}</small>
                </label>
              );
            })}
          </div>
        </Panel>

        <div className="save-bar">
          <button type="submit" className="primary" disabled={!changed || saving}>{saving ? "Guardando…" : "Guardar cambios"}</button>
          {changed && <button type="button" onClick={() => change(data.settings)}>Deshacer</button>}
          <p role="status" className={message && !message.ok ? "down" : "note"}>
            {message?.text ?? (!changed
                ? ""
                : draft.long_share_pct !== data.settings.long_share_pct
                  ? "Hay cambios sin guardar. El nuevo reparto puede obligar a vender."
                  : draft.fund_enabled !== data.settings.fund_enabled || draft.min_cash_pct !== data.settings.min_cash_pct
                    ? "Hay cambios sin guardar. El agente ajustará el fondo en la próxima sesión."
                    : "Hay cambios sin guardar. Solo afectan a decisiones nuevas.")}
          </p>
        </div>
      </form>

      <Panel title="Historial de cambios">
        {data.changes.length ? (
          <Table
            caption="Cambios de configuración"
            columns={[
              { title: "Fecha", cell: (row) => moment(row.changed_at) },
              { title: "Ajuste", cell: (row) => label(row.name) },
              { title: "Antes", cell: (row) => <span className="clip">{label(row.old_value)}</span> },
              { title: "Después", cell: (row) => <span className="clip">{label(row.new_value)}</span> },
            ]}
            rows={data.changes}
          />
        ) : (
          <Empty>Todavía no se ha cambiado ningún ajuste.</Empty>
        )}
      </Panel>
    </>
  );
}
