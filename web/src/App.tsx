import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import {
  api,
  type Decision,
  type EquityPoint,
  type Overview,
  type Position,
  type Session,
  type SettingsResponse,
  type Trades,
} from "./api";
import { moment } from "./format";
import { useApi } from "./hooks";
import { Login } from "./Login";
import { Empty, Panel } from "./ui";
import { DecisionsView } from "./views/Decisions";
import { HomeView } from "./views/Home";
import { PositionsTable, pricesNote } from "./views/Portfolio";
import { SettingsView } from "./views/Settings";
import { TradesView } from "./views/Trades";

const tabs = [
  ["resumen", "Resumen"],
  ["cartera", "Cartera"],
  ["operaciones", "Operaciones"],
  ["decisiones", "Decisiones"],
  ["ajustes", "Ajustes"],
] as const;
type Tab = (typeof tabs)[number][0];

/** La pestaña va en la dirección (#cartera): funciona el botón «atrás» y se puede guardar. */
function useTab(): Tab {
  const read = () => tabs.find(([id]) => `#${id}` === location.hash)?.[0] ?? "resumen";
  const [tab, setTab] = useState<Tab>(read);
  useEffect(() => {
    const update = () => setTab(read());
    addEventListener("hashchange", update);
    return () => removeEventListener("hashchange", update);
  }, []);
  return tab;
}

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState<string | null>(null);
  const check = useCallback(() => {
    api<Session>("session").then(
      (value) => { setSession(value); setError(null); },
      (cause: unknown) => setError(cause instanceof Error ? cause.message : "Error desconocido"),
    );
  }, []);
  useEffect(check, [check]);

  if (error) return <main className="login"><p role="alert">{error}</p><button onClick={check}>Reintentar</button></main>;
  if (!session) return null;
  if (!session.logged_in) return <Login onDone={check} />;
  return <Dashboard session={session} onExpired={check} />;
}

function Dashboard({ session, onExpired }: { session: Session; onExpired: () => void }) {
  const tab = useTab();
  const overview = useApi<Overview>("overview", onExpired);

  async function logout() {
    await api("logout", "POST").catch(() => undefined);
    onExpired();
  }
  return (
    <>
      <header className="top">
        <span className="brand">Broker</span>
        <nav aria-label="Secciones">
          {tabs.map(([id, text]) => (
            <a key={id} href={`#${id}`} aria-current={id === tab ? "page" : undefined}>{text}</a>
          ))}
        </nav>
        {overview.data && <AgentControl overview={overview.data} demo={session.demo} reload={overview.reload} />}
        {session.needs_login && <button type="button" className="quiet" onClick={() => void logout()}>Salir</button>}
      </header>
      {session.demo && (
        <p className="banner">
          <strong>Demostración.</strong> El agente ha repetido los últimos meses con precios reales. No son operaciones de tu cuenta.
        </p>
      )}
      {overview.error && <p className="banner alert" role="alert">{overview.error} Los datos pueden estar desactualizados.</p>}
      {overview.data?.agent.last_error && (
        <p className="banner alert">Último error del agente, {moment(overview.data.agent.last_error.at)}: {overview.data.agent.last_error.text}</p>
      )}
      <main className="page">
        <h1 className="sr-only">{tabs.find(([id]) => id === tab)?.[1]}</h1>
        {tab === "resumen" && <HomeTab overview={overview.data} onExpired={onExpired} />}
        {tab === "cartera" && (
          <Loader<Position[]> path="positions" onExpired={onExpired}>
            {(rows) => <Panel title="Acciones en cartera" note={pricesNote(rows)}><PositionsTable rows={rows} full /></Panel>}
          </Loader>
        )}
        {tab === "operaciones" && <Loader<Trades> path="trades" onExpired={onExpired}>{(data) => <TradesView data={data} />}</Loader>}
        {tab === "decisiones" && <Loader<Decision[]> path="decisions" onExpired={onExpired}>{(rows) => <DecisionsView rows={rows} />}</Loader>}
        {tab === "ajustes" && (
          <Loader<SettingsResponse> path="settings" onExpired={onExpired}>{(data, reload) => <SettingsView data={data} reload={reload} />}</Loader>
        )}
      </main>
    </>
  );
}

/** Estado del agente y botón de parada, visibles en todas las pantallas. */
function AgentControl({ overview, demo, reload }: { overview: Overview; demo: boolean; reload: () => Promise<void> }) {
  const { agent } = overview;
  const dialog = useRef<HTMLDialogElement>(null);
  const [error, setError] = useState<string | null>(null);

  async function set(path: "stop" | "resume") {
    try {
      await api(path, "POST");
      setError(null);
      dialog.current?.close();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "No se ha podido cambiar.");
    }
    await reload();
  }
  const [state, text] = agent.stopped
    ? ["stopped", "Compras paradas"]
    : demo
      ? ["off", "Demostración"]
      : agent.alive
        ? ["on", agent.market_open ? "Funcionando, bolsa abierta" : "Funcionando, bolsa cerrada"]
        : ["off", agent.heartbeat ? `Apagado desde ${moment(agent.heartbeat)}` : "Agente sin arrancar"];

  return (
    <div className="agent">
      <span className={`state ${state}`}>{text}</span>
      {agent.stopped ? (
        <button type="button" onClick={() => void set("resume")}>Reanudar compras</button>
      ) : (
        <button type="button" className="danger" onClick={() => dialog.current?.showModal()}>Parar compras</button>
      )}
      <dialog ref={dialog} aria-labelledby="stop-title">
        <h2 id="stop-title">¿Parar las compras?</h2>
        <p>El agente no comprará nada más hasta que lo reanudes. Seguirá vendiendo lo que hay en cartera si salta un stop o se cumple un objetivo.</p>
        {error && <p className="down" role="alert">{error}</p>}
        <div className="dialog-actions">
          <button type="button" onClick={() => dialog.current?.close()}>Cancelar</button>
          <button type="button" className="danger solid" onClick={() => void set("stop")}>Parar compras</button>
        </div>
      </dialog>
    </div>
  );
}

function HomeTab({ overview, onExpired }: { overview: Overview | null; onExpired: () => void }) {
  const positions = useApi<Position[]>("positions", onExpired);
  const equity = useApi<EquityPoint[]>("equity", onExpired);
  const decisions = useApi<Decision[]>("decisions", onExpired);
  if (!overview || !positions.data || !equity.data || !decisions.data) return <Empty>Cargando…</Empty>;
  return <HomeView overview={overview} positions={positions.data} equity={equity.data} decisions={decisions.data} />;
}

/** Carga los datos de una pantalla y avisa si fallan. */
function Loader<T>(props: {
  path: string;
  onExpired: () => void;
  children: (data: T, reload: () => Promise<void>) => ReactNode;
}) {
  const { data, error, reload } = useApi<T>(props.path, props.onExpired);
  if (data === null) return <Empty>{error ?? "Cargando…"}</Empty>;
  return <>{props.children(data, reload)}</>;
}
