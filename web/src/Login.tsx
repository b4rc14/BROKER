import { useState, type FormEvent } from "react";
import { api } from "./api";

export function Login({ onDone }: { onDone: () => void }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await api("login", "POST", { password });
      onDone();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "No se ha podido entrar.");
      setBusy(false);
    }
  }
  return (
    <main className="login">
      <form onSubmit={(event) => void submit(event)}>
        <h1>Broker</h1>
        <label>
          Contraseña del panel
          <input type="password" autoComplete="current-password" autoFocus required value={password} onChange={(event) => setPassword(event.target.value)} />
        </label>
        {error && <p className="down" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>Entrar</button>
        <p className="note">Es la que pusiste en PANEL_PASSWORD, en el archivo .env.</p>
      </form>
    </main>
  );
}
