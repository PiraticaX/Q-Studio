// Application shell: sidebar, top bar (workspace switcher, command palette, notifications, profile), status bar and routes.
import React, { useEffect, useMemo, useState } from "react";
import { LuLayoutDashboard, LuFolder, LuCode, LuWaypoints, LuCpu, LuAtom, LuBookOpen, LuServer, LuGauge, LuSettings, LuBell, LuSun, LuMoon, LuLogOut, LuSearch, LuPanelLeft, LuUsers, LuCreditCard, LuCircleHelp, LuLibrary } from "react-icons/lu";
import { Link, match, useNavigate, useRouter } from "../../lib/router";
import { useSession } from "../../lib/session";
import { get, post } from "../../lib/api";
import { Badge, Kbd, useInterval } from "../../components/ui";
import { Dashboard } from "./Dashboard";
import { Projects } from "./Projects";
import { ProjectWorkspace } from "./ProjectWorkspace";
import { CircuitDesigner } from "./CircuitDesigner";
import { JobResults } from "./JobResults";
import { SimulationLab, VisualisationIndex, Compare } from "./Lab";
import { Algorithms, AlgorithmDetail } from "./Algorithms";
import { Hardware } from "./Hardware";
import { Settings } from "./Settings";
import { WorkspaceAdmin, Billing } from "./Admin";
import { Notifications } from "./Notifications";
import { CopilotPage, RunCopilot } from "./Copilot";
import { noteNavigation } from "../../lib/copilotSession";
import { desktop } from "../../lib/desktop";
import { DesktopSettings } from "./DesktopSettings";

const NAV = [
  { to: "/app", icon: LuLayoutDashboard, label: "Overview", exact: true },
  { to: "/app/projects", icon: LuFolder, label: "Projects" },
  { to: "/app/editor", icon: LuCode, label: "Editor" },
  { to: "/app/designer", icon: LuWaypoints, label: "Circuit Designer" },
  { to: "/app/lab", icon: LuCpu, label: "Simulation Lab" },
  { to: "/app/visualise", icon: LuAtom, label: "Visualisation" },
  { to: "/app/algorithms", icon: LuBookOpen, label: "Algorithms" },
  { to: "/app/hardware", icon: LuServer, label: "Hardware" },
  { to: "/app/compare", icon: LuGauge, label: "Benchmarks" },
  { to: "/app/copilot", icon: LuLibrary, label: "Q-Studio Copilot" },
];
const ADMIN = [
  { to: "/app/workspace", icon: LuUsers, label: "Workspace" },
  { to: "/app/billing", icon: LuCreditCard, label: "Plan & billing" },
  { to: "/app/settings", icon: LuSettings, label: "Settings" },
];
const visibleNav = NAV.filter(item => !desktop || item.to !== "/app/hardware");
const visibleAdmin = ADMIN.filter(item => !desktop || item.to === "/app/settings");

function safeGet(k: string) { try { return localStorage.getItem(k); } catch { return null; } }

function RecentRedirect({ kind }: { kind: "editor" | "designer" }) {
  const nav = useNavigate();
  useEffect(() => {
    const last = safeGet("qs-last-project");
    nav(last ? `/app/projects/${last}/${kind === "editor" ? "code" : "circuits"}` : "/app/projects?hint=" + kind, { replace: true });
  }, []);
  return null;
}

const ROUTES: [string, (p: any) => React.ReactNode][] = [
  ["/app", () => <Dashboard />],
  ["/app/projects", () => <Projects />],
  ["/app/editor", () => <RecentRedirect kind="editor" />],
  ["/app/designer", () => <RecentRedirect kind="designer" />],
  ["/app/projects/:pid/jobs/:jid", (p) => <JobResults key={p.jid} projectId={p.pid} jobId={p.jid} />],
  ["/app/projects/:pid/:tab", (p) => <ProjectWorkspace projectId={p.pid} tab={p.tab} />],
  ["/app/projects/:pid", (p) => <ProjectWorkspace projectId={p.pid} tab="code" />],
  ["/app/circuits/:cid", (p) => <CircuitDesigner circuitId={p.cid} />],
  ["/app/lab", () => <SimulationLab />],
  ["/app/visualise", () => <VisualisationIndex />],
  ["/app/compare", () => <Compare />],
  ["/app/algorithms", () => <Algorithms />],
  ["/app/algorithms/:id", (p) => <AlgorithmDetail id={p.id} />],
  ["/app/hardware", () => <Hardware />],
  ["/app/copilot", () => <CopilotPage />],
  ["/app/settings", () => <Settings tab="profile" />],
  ["/app/settings/:tab", (p) => <Settings tab={p.tab} />],
  ["/app/workspace", () => <WorkspaceAdmin />],
  ["/app/billing", () => <Billing />],
  ["/app/notifications", () => <Notifications />],
];

function CommandPalette({ onClose }: { onClose: () => void }) {
  const nav = useNavigate(); const s = useSession(); const [q, setQ] = useState(""); const [projects, setProjects] = useState<any[]>([]); const [sel, setSel] = useState(0);
  useEffect(() => { if (s.workspace) get("/projects", { workspace_id: s.workspace.id, limit: 200 }).then((r) => setProjects(r.projects)).catch(() => undefined); }, [s.workspace?.id]);
  const items = useMemo(() => {
    const cmds = [...visibleNav, ...visibleAdmin].map((n) => ({ label: `Go to ${n.label}`, hint: "Navigate", run: () => nav(n.to) }));
    cmds.push({ label: "Toggle light / dark theme", hint: "Appearance", run: () => s.setTheme(s.theme === "dark" ? "light" : "dark") });
    cmds.push({ label: "Create project", hint: "Projects", run: () => nav("/app/projects?new=1") });
    const ps = projects.map((p) => ({ label: p.name, hint: `Project · ${p.framework}`, run: () => nav(`/app/projects/${p.id}`) }));
    const all = [...cmds, ...ps];
    return q ? all.filter((i) => i.label.toLowerCase().includes(q.toLowerCase())) : all;
  }, [q, projects]);
  return <div className="overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div className="modal" role="dialog" aria-label="Command palette" style={{ alignSelf: "flex-start", marginTop: "12vh" }}>
      <div style={{ padding: 12, borderBottom: "1px solid var(--border)" }}>
        <input className="input" autoFocus placeholder="Search commands and projects…" value={q} onChange={(e) => { setQ(e.target.value); setSel(0); }}
          onKeyDown={(e) => { if (e.key === "Escape") onClose(); if (e.key === "ArrowDown") setSel(Math.min(sel + 1, items.length - 1)); if (e.key === "ArrowUp") setSel(Math.max(sel - 1, 0));
            if (e.key === "Enter" && items[sel]) { items[sel].run(); onClose(); } }} aria-label="Command search" /></div>
      <div style={{ maxHeight: 380, overflow: "auto", padding: 6 }} role="listbox">{items.slice(0, 60).map((it, i) =>
        <div key={it.label + i} role="option" aria-selected={i === sel} className={`tree-item ${i === sel ? "active" : ""}`} style={{ height: 34, justifyContent: "space-between" }}
          onMouseEnter={() => setSel(i)} onClick={() => { it.run(); onClose(); }}><span>{it.label}</span><span className="meta">{it.hint}</span></div>)}
        {!items.length && <div className="meta" style={{ padding: 12 }}>No matches</div>}</div></div></div>;
}

/** Last-resort renderer guard: a malformed response must never terminate the desktop shell. */
class AppErrorBoundary extends React.Component<{ children: React.ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  componentDidCatch(error: Error) { console.error("Q-Studio renderer recovered from an error", error); }
  render() {
    if (this.state.error) return <div className="page stack lg" role="alert">
      <h1>That view could not be loaded</h1>
      <p className="muted">The local service may be busy. Your research data is still safe.</p>
      <div className="row"><button className="btn primary" onClick={() => this.setState({ error: null })}>Retry view</button><button className="btn" onClick={() => window.location.reload()}>Reload Q-Studio</button></div>
    </div>;
    return this.props.children;
  }
}

export function AppShell() {
  const { loc, navigate } = useRouter(); const s = useSession();
  const [collapsed, setCollapsed] = useState(safeGet("qs-sidebar") === "collapsed");
  useEffect(() => { if (desktop?.copilot) noteNavigation(`${s.user?.id || 'local'}:${s.workspace?.id || 'default'}`,loc.path); }, [loc.path,s.user?.id,s.workspace?.id]);
  const [copilotDock, setCopilotDock] = useState(false);
  const [palette, setPalette] = useState(false); const [menu, setMenu] = useState(false); const [unread, setUnread] = useState(0); const [health, setHealth] = useState<any>(null);
  const poll = () => get("/notifications", { unread: 1, limit: 1 }).then((r) => setUnread(r.unread)).catch(() => undefined);
  useEffect(() => { poll(); fetch("/readyz").then((r) => r.json()).then(setHealth).catch(() => setHealth({ status: "unavailable" })); }, []);
  useInterval(poll, 30000);
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      if (mod && (e.key.toLowerCase() === "k" || (e.shiftKey && e.key.toLowerCase() === "p"))) { e.preventDefault(); setPalette(true); }
      if (mod && e.key.toLowerCase() === "b") { e.preventDefault(); setCollapsed((c) => { try { localStorage.setItem("qs-sidebar", c ? "open" : "collapsed"); } catch { /* */ } return !c; }); }
    };
    window.addEventListener("keydown", on); return () => window.removeEventListener("keydown", on);
  }, []);
  let page: React.ReactNode = <div className="page"><h1>Not found</h1></div>;
  for (const [p, render] of ROUTES) { const m = match(p, loc.path); if (m) { page = render(m); break; } }
  if (desktop && /^\/app\/settings(?:\/|$)/.test(loc.path)) page = <DesktopSettings />;
  if (desktop && ["/app/hardware", "/app/billing", "/app/workspace"].includes(loc.path)) {
    page = <div className="page"><h1>Available in Web Studio</h1><p>This feature needs a hosted workspace.</p></div>;
  }
  const fullBleed = /^\/app\/(projects\/[^/]+(\/(code|circuits))?$|circuits\/)/.test(loc.path) && !/\/jobs\//.test(loc.path);
  const active = (to: string, exact?: boolean) => exact ? loc.path === to : loc.path === to || loc.path.startsWith(to + "/");
  return <div className={`shell ${collapsed ? "collapsed" : ""}`}>
    <header className="topbar">
      <div className="brand"><button className="btn ghost sm icon" aria-label="Toggle sidebar (Ctrl+B)" onClick={() => setCollapsed(!collapsed)}><LuPanelLeft size={16} /></button>
        <Link to="/app" className="row"><img src="/brand/qiris-mark-64.png" alt="QIRIS logo" /><div><b>Q-Studio</b><br /><span>by QIRIS</span></div></Link></div>
      <select className="select" style={{ width: 220, height: 32 }} aria-label="Workspace" value={s.workspace?.id || ""} onChange={(e) => { s.setWorkspace(e.target.value); navigate("/app"); }}>
        {s.workspaces.map((w) => <option key={w.id} value={w.id}>{w.name} · {w.organisation_name}</option>)}</select>
      <button className="btn sm" onClick={() => setPalette(true)} style={{ minWidth: 220, justifyContent: "space-between", color: "var(--text-muted)" }}>
        <span className="row"><LuSearch size={14} />Search or run a command</span><Kbd>Ctrl K</Kbd></button>
      <div className="grow" />
      <Link to="/docs" className="btn ghost sm icon" aria-label="Help and documentation"><LuCircleHelp size={16} /></Link>
      <button className="btn ghost sm icon" aria-label="Toggle theme" onClick={() => s.setTheme(s.theme === "dark" ? "light" : "dark")}>{s.theme === "dark" ? <LuSun size={16} /> : <LuMoon size={16} />}</button>
      <Link to="/app/notifications" className="btn ghost sm" aria-label={`Notifications, ${unread} unread`} style={{ position: "relative" }}><LuBell size={16} />{unread > 0 && <span className="badge accent" style={{ height: 16, padding: "0 5px" }}>{unread}</span>}</Link>
      <div style={{ position: "relative" }}>
        <button className="btn sm" onClick={() => setMenu(!menu)} aria-haspopup="menu" aria-expanded={menu}>
          <span style={{ width: 22, height: 22, borderRadius: "50%", background: "var(--elevated)", border: "1px solid var(--border)", display: "inline-flex", alignItems: "center", justifyContent: "center", fontSize: 11 }}>
            {(s.user?.display_name || "?").slice(0, 1).toUpperCase()}</span><span className="truncate" style={{ maxWidth: 120 }}>{s.user?.display_name}</span></button>
        {menu && <div className="menu" role="menu" style={{ right: 0, top: 40 }} onMouseLeave={() => setMenu(false)}>
          {!desktop && <div className="meta" style={{ padding: "6px 10px" }}>{s.user?.email}</div>}
          <button role="menuitem" onClick={() => { setMenu(false); navigate("/app/settings"); }}><LuSettings size={14} />Settings</button>
          {!desktop && <><button role="menuitem" onClick={() => { setMenu(false); navigate("/app/billing"); }}><LuCreditCard size={14} />Plan & billing</button>
          <button role="menuitem" onClick={async () => { await post("/auth/logout").catch(() => undefined); await s.refresh(); navigate("/login"); }}><LuLogOut size={14} />Sign out</button></>}
        </div>}
      </div>
    </header>
    <nav className="sidebar" aria-label="Main navigation">
      <div className="section">Workspace</div>
      {visibleNav.map((n) => <Link key={n.to} to={n.to} className={`navlink ${active(n.to, n.exact) ? "active" : ""}`} aria-current={active(n.to, n.exact) ? "page" : undefined} title={n.label}><n.icon size={17} /><span>{n.label}</span></Link>)}
      <div className="section">Administration</div>
      {visibleAdmin.map((n) => <Link key={n.to} to={n.to} className={`navlink ${active(n.to) ? "active" : ""}`} title={n.label}><n.icon size={17} /><span>{n.label}</span></Link>)}
    </nav>
    <main className="main" style={fullBleed ? { overflow: "hidden" } : undefined}><AppErrorBoundary key={loc.path}>{page}</AppErrorBoundary></main>
    <footer className="statusbar" aria-label="Status">
      <span>{s.workspace ? `${s.workspace.name} · ${s.workspace.role}` : "no workspace"}</span>
      <span>engine qstudio-native 1.0.0</span>
      <span className="sep" />
      <span>{health ? (health.status === "ready" ? `● API ready · schema v${health.schema_version}` : "○ API unavailable") : "…"}</span>
      <span>env {s.features?.environment}</span><span>{desktop ? "Q-Studio Desktop 1.2.2" : "Q-Studio 1.0.0"}</span>
    </footer>
    {desktop?.copilot && <><button className="btn sm" style={{position:"fixed",right:20,bottom:36,zIndex:80}} onClick={() => setCopilotDock(!copilotDock)} aria-expanded={copilotDock}>{copilotDock ? "Close Copilot" : "Open Copilot"}</button>
      <aside aria-label="Session Copilot" style={{display:copilotDock ? "block":"none",position:"fixed",right:16,top:60,bottom:82,width:"min(560px, calc(100vw - 32px))",overflowY:"auto",zIndex:79,background:"var(--bg)",border:"1px solid var(--border)",borderRadius:8,boxShadow:"0 12px 40px #0007",padding:12}}><RunCopilot logs={[]} /></aside></>}
    {palette && <CommandPalette onClose={() => setPalette(false)} />}
  </div>;
}

export { Badge };
