import { useState, type FormEvent } from "react";
import { api } from "../api";
import { useSession } from "../session";
import { Logo } from "../components/ui";

export default function LoginPage() {
  const { signIn, demo } = useSession();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent, u = username, p = password) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api.login(u, p);
      signIn(r.token, r.user);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <form className="card" onSubmit={submit} style={{ padding: 28 }}>
        <div className="row"><Logo /><h1>OpsPulse</h1></div>
        <p className="muted" style={{ margin: 0 }}>Anomaly detection and incident response for servers and industrial equipment.</p>
        <label className="field">Username<input value={username} onChange={(e) => setUsername(e.target.value)} autoFocus autoComplete="username" /></label>
        <label className="field">Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></label>
        {error && <div className="error">{error}</div>}
        <button className="btn primary" disabled={busy || !username || !password}>{busy ? "Signing in..." : "Sign in"}</button>
        {demo && (
          <div className="demo notice">
            This is a live demo running on replayed public datasets.{" "}
            <button type="button" className="btn small" onClick={(e) => submit(e as unknown as FormEvent, "admin", "admin-demo-pass")}>Use admin login</button>
          </div>
        )}
      </form>
    </div>
  );
}
