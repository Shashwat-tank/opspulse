import { useEffect, useState, type FormEvent } from "react";
import { api, type User } from "../api";
import { usePoll, useSession } from "../session";
import { dateTime, parseTs } from "../components/ui";

function toLocalInput(d: Date) {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

export default function OnCallPage() {
  const { me } = useSession();
  const { data, error, reload } = usePoll(api.oncall, 30000);
  const [users, setUsers] = useState<User[]>([]);
  const [form, setForm] = useState({ user_id: 0, role: "primary", starts_at: "", ends_at: "" });
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => { api.users().then((u) => { setUsers(u); setForm((f) => ({ ...f, user_id: u[0]?.id ?? 0 })); }); }, []);
  const admin = me?.role === "admin";

  const add = async (e: FormEvent) => {
    e.preventDefault();
    setMsg(null);
    try {
      await api.addShift({ ...form, starts_at: new Date(form.starts_at).toISOString(), ends_at: new Date(form.ends_at).toISOString() });
      setMsg("Shift added.");
      reload();
    } catch (err) { setMsg((err as Error).message); }
  };

  const now = Date.now();
  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>On-call</h1>
          <p>New incidents page the primary. If nobody acknowledges within 5 minutes, the secondary is paged.</p>
        </div>
      </div>
      {error && <div className="error">{error}</div>}
      <div className="grid g2">
        <div className="card stat"><span className="label">Primary now</span><span className="value" style={{ fontFamily: "inherit", fontSize: 22 }}>{data?.primary?.display_name ?? "Nobody"}</span></div>
        <div className="card stat"><span className="label">Secondary now</span><span className="value" style={{ fontFamily: "inherit", fontSize: 22 }}>{data?.secondary?.display_name ?? "Nobody"}</span></div>
      </div>
      <div className="grid g3">
        <div className="card span2" style={{ padding: 6 }}>
          <table>
            <thead><tr><th>Role</th><th>Engineer</th><th>From</th><th>To</th><th></th></tr></thead>
            <tbody>
              {data?.shifts.map((s) => {
                const live = parseTs(s.starts_at).getTime() <= now && parseTs(s.ends_at).getTime() > now;
                return (
                  <tr key={s.id}>
                    <td><span className={`badge ${s.role === "primary" ? "sev-3" : "st-learning"}`}>{s.role}</span></td>
                    <td>{s.user.display_name}{live && <span className="badge st-ok" style={{ marginLeft: 8 }}>on call now</span>}</td>
                    <td className="small">{dateTime(s.starts_at)}</td>
                    <td className="small">{dateTime(s.ends_at)}</td>
                    <td className="num">{admin && <button className="btn small ghost" onClick={() => api.deleteShift(s.id).then(reload)}>Remove</button>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {admin && (
          <form className="card stack" onSubmit={add}>
            <h2>Add a shift</h2>
            <label className="field">Engineer
              <select value={form.user_id} onChange={(e) => setForm({ ...form, user_id: Number(e.target.value) })}>
                {users.map((u) => <option key={u.id} value={u.id}>{u.display_name}</option>)}
              </select>
            </label>
            <label className="field">Role
              <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                <option value="primary">Primary</option><option value="secondary">Secondary</option>
              </select>
            </label>
            <label className="field">Starts<input type="datetime-local" value={form.starts_at} min={toLocalInput(new Date())} onChange={(e) => setForm({ ...form, starts_at: e.target.value })} /></label>
            <label className="field">Ends<input type="datetime-local" value={form.ends_at} onChange={(e) => setForm({ ...form, ends_at: e.target.value })} /></label>
            <button className="btn primary" disabled={!form.starts_at || !form.ends_at}>Add shift</button>
            {msg && <p className="small muted" style={{ margin: 0 }}>{msg}</p>}
          </form>
        )}
      </div>
    </div>
  );
}
