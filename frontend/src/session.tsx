import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, tokenStore, type User } from "./api";

interface Session {
  me: User | null;
  demo: boolean;
  openIncidents: number;
  signIn: (token: string, user: User) => void;
  signOut: () => void;
  refresh: () => void;
}

const Ctx = createContext<Session | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const [demo, setDemo] = useState(false);
  const [openIncidents, setOpen] = useState(0);

  const refresh = useCallback(() => {
    api.health().then((h) => { setDemo(h.demo); setOpen(h.open_incidents); }).catch(() => {});
  }, []);

  useEffect(() => {
    refresh();
    if (!tokenStore.get()) { setReady(true); return; }
    api.me().then(setMe).catch(() => tokenStore.clear()).finally(() => setReady(true));
  }, [refresh]);

  useEffect(() => {
    const onOut = () => setMe(null);
    window.addEventListener("opspulse:signed-out", onOut);
    return () => window.removeEventListener("opspulse:signed-out", onOut);
  }, []);

  useEffect(() => {
    if (!me) return;
    const id = window.setInterval(refresh, 15_000);
    return () => window.clearInterval(id);
  }, [me, refresh]);

  const signIn = (token: string, user: User) => { tokenStore.set(token); setMe(user); };
  const signOut = () => { tokenStore.clear(); setMe(null); };

  if (!ready) return null;
  return <Ctx.Provider value={{ me, demo, openIncidents, signIn, signOut, refresh }}>{children}</Ctx.Provider>;
}

export function useSession() {
  const s = useContext(Ctx);
  if (!s) throw new Error("useSession outside SessionProvider");
  return s;
}

/** Re-run a loader every `ms` while the page is open. */
export function usePoll<T>(load: () => Promise<T>, ms: number, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(() => {
    load().then((d) => { setData(d); setError(null); }).catch((e) => setError(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    run();
    const id = window.setInterval(run, ms);
    return () => window.clearInterval(id);
  }, [run, ms]);
  return { data, error, reload: run, setData };
}
