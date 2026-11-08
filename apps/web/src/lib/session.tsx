import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { get, put, setCsrf } from "./api";

export type Workspace = { id: string; name: string; kind: string; organisation_id: string; organisation_name: string; role: string };
type Session = {
  loading: boolean; user: any | null; workspaces: Workspace[]; preferences: any; profile: any; features: any;
  workspace: Workspace | null; setWorkspace: (id: string) => void; refresh: () => Promise<void>;
  theme: "dark" | "light"; setTheme: (t: "dark" | "light") => void;
};
const Ctx = createContext<Session>(null as any);

function safeGet(k: string) { try { return localStorage.getItem(k); } catch { return null; } }
function safeSet(k: string, v: string) { try { localStorage.setItem(k, v); } catch { /* storage unavailable */ } }

function resolveTheme(pref?: string): "dark" | "light" {
  const p = pref || safeGet("qs-theme") || "dark";
  if (p === "system") return window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";
  return p === "light" ? "light" : "dark";
}

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<any>({ loading: true, user: null, workspaces: [], features: {} });
  const [wsId, setWsId] = useState<string | null>(safeGet("qs-workspace"));
  const [theme, setThemeState] = useState<"dark" | "light">(resolveTheme());

  useEffect(() => { document.documentElement.setAttribute("data-theme", theme); }, [theme]);

  const refresh = useCallback(async () => {
    try {
      const s = await get("/auth/session");
      setCsrf(s.csrf_token || null);
      setState({ loading: false, ...s, workspaces: s.workspaces || [] });
      if (s.preferences?.theme) setThemeState(resolveTheme(s.preferences.theme));
      document.documentElement.setAttribute("data-reduced-motion", String(!!s.preferences?.reduced_motion));
    } catch {
      setState({ loading: false, user: null, workspaces: [], features: {} });
    }
  }, []);
  useEffect(() => { refresh(); }, [refresh]);

  const workspaces: Workspace[] = state.workspaces;
  const workspace = workspaces.find((w) => w.id === wsId) || workspaces[0] || null;
  const setWorkspace = (id: string) => { setWsId(id); safeSet("qs-workspace", id); };
  const setTheme = (t: "dark" | "light") => {
    setThemeState(t); safeSet("qs-theme", t);
    if (state.user) put("/me/preferences", { theme: t }).catch(() => undefined);
  };
  return <Ctx.Provider value={{ ...state, workspace, setWorkspace, refresh, theme, setTheme }}>{children}</Ctx.Provider>;
}

export const useSession = () => useContext(Ctx);
