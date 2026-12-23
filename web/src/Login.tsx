import { useState, type FormEvent } from "react";
import { api } from "./api";

export function Login({ demo, onDone }: { demo: boolean; onDone: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("login", "POST", { username, password });
      onDone();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "No se ha podido entrar.");
      setPassword("");
      setBusy(false);
    }
  }
  return (
    <main className="login">
      <form onSubmit={(event) => void submit(event)}>
        <div>
          <h1>Broker</h1>
          <p className="note">Entra para ver tu cuenta.</p>
        </div>
        <label>
          Usuario
          <input type="text" autoComplete="username" autoCapitalize="none" spellCheck={false} autoFocus required maxLength={50} value={username} onChange={(event) => setUsername(event.target.value)} />
        </label>
        <label>
          Contraseña
          <input type="password" autoComplete="current-password" required maxLength={200} value={password} onChange={(event) => setPassword(event.target.value)} />
        </label>
        {error && <p className="down" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{busy ? "Entrando…" : "Entrar"}</button>
        {demo && <p className="note">Es una demostración: el usuario y la contraseña de prueba están en la terminal.</p>}
      </form>
    </main>
  );
}
