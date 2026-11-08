// Overview dashboard — every figure is queried from stored application data (GET /dashboard).
import React from "react";
import { LuPlus, LuFolder, LuWaypoints, LuBookOpen, LuCode, LuActivity } from "react-icons/lu";
import { get, ago, fmtDate } from "../../lib/api";
import { Link, useNavigate } from "../../lib/router";
import { useSession } from "../../lib/session";
import { Badge, Empty, ErrorNotice, Panel, SkeletonRows, StatusBadge, useAsync, Button } from "../../components/ui";
import { BarChart, LineChart } from "../../viz/charts";

export function Dashboard() {
  const s = useSession(); const nav = useNavigate();
  const { data: d, error, loading, reload } = useAsync(() => s.workspace ? get("/dashboard", { workspace_id: s.workspace.id }) : Promise.resolve(null), [s.workspace?.id]);
  return <div className="page">
    <div className="page-head"><div><h1>Overview</h1><p>{s.workspace ? <>{s.workspace.name} · {s.workspace.organisation_name}</> : "No workspace"} — welcome back, {s.user?.display_name}.</p></div>
      <div className="row"><Button icon={<LuBookOpen size={15} />} onClick={() => nav("/app/algorithms")}>Algorithm library</Button>
        <Button variant="primary" icon={<LuPlus size={15} />} onClick={() => nav("/app/projects?new=1")}>New project</Button></div></div>
    <ErrorNotice error={error} onRetry={reload} />
    {loading || !d ? <div className="grid c4">{Array.from({ length: 4 }, (_, i) => <div key={i} className="card"><SkeletonRows n={2} /></div>)}</div> : <div className="stack xl">
      <div className="grid c4">
        {[["Projects", d.totals.projects], ["Circuits", d.totals.circuits], ["Experiments", d.totals.experiments], ["Executions", d.totals.jobs]].map(([k, v]) =>
          <div key={k as string} className="card stat"><span className="k">{k}</span><span className="v">{Number(v).toLocaleString()}</span></div>)}
      </div>
      {d.totals.projects === 0 && <Panel><Empty icon={<LuFolder size={28} />} title="Create your first project"
        action={<div className="row"><Button variant="primary" onClick={() => nav("/app/projects?new=1")}>Create project</Button><Button onClick={() => nav("/app/algorithms")}>Start from an algorithm</Button></div>}>
        Projects hold source files, circuits, experiments, results, plots and datasets.</Empty></Panel>}
      <div className="grid c3">
        <Panel title="Quick actions"><div className="stack">
          <Button icon={<LuCode size={15} />} onClick={() => nav("/app/projects?new=1&template=qiskit")}>New Qiskit project</Button>
          <Button icon={<LuCode size={15} />} onClick={() => nav("/app/projects?new=1&template=pennylane")}>New PennyLane project</Button>
          <Button icon={<LuWaypoints size={15} />} onClick={() => nav("/app/designer")}>Open circuit designer</Button>
          <Button icon={<LuActivity size={15} />} onClick={() => nav("/app/lab")}>Simulation lab</Button></div></Panel>
        <Panel title="Usage (this workspace's organisation)" actions={d.plan && <Badge tone="accent">{d.plan.name}</Badge>}>
          {d.usage ? <table className="table"><tbody>
            <tr><td>Jobs today</td><td className="num">{d.usage.jobs_today} / {d.plan?.entitlements.jobs_per_day ?? "∞"}</td></tr>
            <tr><td>Active jobs</td><td className="num">{d.usage.jobs_active} / {d.plan?.entitlements.concurrent_jobs ?? "∞"}</td></tr>
            <tr><td>Simulation time (month)</td><td className="num">{(d.usage.month.simulation_seconds || 0).toFixed(2)} s</td></tr>
            <tr><td>Projects</td><td className="num">{d.usage.projects} / {d.plan?.entitlements.max_projects ?? "∞"}</td></tr>
            <tr><td>Shots executed</td><td className="num">{Number(d.totals.shots).toLocaleString()}</td></tr></tbody></table> : <span className="muted">—</span>}</Panel>
        <Panel title="Notifications" actions={<Link className="link meta" to="/app/notifications">All</Link>}>
          {d.notifications.length ? <div className="stack">{d.notifications.map((n: any) => <Link key={n.id} to={n.link || "/app/notifications"} className="row between">
            <span className="truncate" style={{ fontWeight: n.read_at ? 400 : 600 }}>{n.title}</span><span className="meta">{ago(n.created_at)}</span></Link>)}</div> : <span className="muted">No notifications.</span>}</Panel>
      </div>
      <div className="grid c2">
        <Panel title="Executions — last 14 days">
          <LineChart series={[{ name: "Jobs", primary: true, points: d.daily_jobs.map((r: any, i: number) => ({ x: i - 13, y: Number(r.n) })) }]} height={200} xLabel="Days from today" yLabel="Jobs" name="jobs-14d" />
        </Panel>
        <Panel title="Job status">
          {d.jobs_by_status.length ? <BarChart data={d.jobs_by_status.map((r: any) => ({ label: r.status, value: Number(r.n), highlight: r.status === "succeeded" }))} height={200} valueFormat="d" yLabel="Jobs" name="job-status" />
            : <Empty title="No executions yet">Run a program or circuit to populate execution metrics.</Empty>}
        </Panel>
      </div>
      <div className="grid c2">
        <Panel title="Recent projects" actions={<Link className="link meta" to="/app/projects">All projects</Link>} flush>
          {d.recent_projects.length ? <table className="table"><tbody>{d.recent_projects.map((p: any) => <tr key={p.id} className="clickable" onClick={() => nav(`/app/projects/${p.id}`)}>
            <td>{p.pinned ? "★ " : ""}{p.name}</td><td><Badge>{p.framework}</Badge></td><td className="meta">{ago(p.updated_at)}</td></tr>)}</tbody></table> : <Empty title="No projects yet" />}
        </Panel>
        <Panel title="Recent executions" flush>
          {d.recent_jobs.length ? <table className="table"><tbody>{d.recent_jobs.map((j: any) => <tr key={j.id} className="clickable" onClick={() => nav(`/app/projects/${j.project_id}/jobs/${j.id}`)}>
            <td><StatusBadge status={j.status} /></td><td className="truncate" style={{ maxWidth: 180 }}>{j.project_name}</td><td className="meta">{j.kind} · {j.backend}</td>
            <td className="num">{j.runtime_ms != null ? `${j.runtime_ms.toFixed(1)} ms` : "—"}</td><td className="meta">{ago(j.created_at)}</td></tr>)}</tbody></table> : <Empty title="No executions yet" />}
        </Panel>
      </div>
      <div className="grid c3">
        <Panel title="Saved circuits" flush>{d.circuits.length ? <table className="table"><tbody>{d.circuits.map((c: any) => <tr key={c.id} className="clickable" onClick={() => nav(`/app/circuits/${c.id}`)}>
          <td>{c.name}</td><td className="meta">{c.qubits}q · {c.operations} ops</td><td className="meta">v{c.version}</td></tr>)}</tbody></table> : <Empty title="No circuits yet" />}</Panel>
        <Panel title="Framework usage" flush>{d.framework_usage.length ? <table className="table"><tbody>{d.framework_usage.map((r: any) => <tr key={r.framework}><td>{r.framework}</td><td className="num">{r.n}</td></tr>)}</tbody></table> : <Empty title="No runs yet" />}</Panel>
        <Panel title="Simulator & hardware usage" flush>{d.backend_usage.length ? <table className="table"><thead><tr><th>Provider / backend</th><th className="num">Jobs</th><th className="num">Avg runtime</th></tr></thead>
          <tbody>{d.backend_usage.map((r: any) => <tr key={r.provider_id + r.backend}><td>{r.provider_id === "qstudio_local" ? "Q-Studio" : r.provider_id} / {r.backend}</td><td className="num">{r.n}</td>
            <td className="num">{r.avg_runtime_ms != null ? `${Number(r.avg_runtime_ms).toFixed(1)} ms` : "—"}</td></tr>)}</tbody></table> : <Empty title="No runs yet" />}
          {d.hardware_jobs.length === 0 && <div className="meta" style={{ padding: "8px 12px" }}>No hardware jobs submitted. Connect a provider under Hardware.</div>}</Panel>
      </div>
      <div className="grid c2">
        <Panel title="Recent experiments" flush>{d.recent_experiments.length ? <table className="table"><tbody>{d.recent_experiments.map((e: any) => <tr key={e.id} className="clickable" onClick={() => nav(`/app/projects/${e.project_id}/experiments`)}>
          <td className="truncate" style={{ maxWidth: 260 }}>{e.name}</td><td className="meta">{e.project_name}</td><td className="num">{e.job_count} runs</td></tr>)}</tbody></table> : <Empty title="No experiments yet" />}</Panel>
        <Panel title="Workspace activity" flush>{d.activity.length ? <table className="table"><tbody>{d.activity.map((a: any, i: number) => <tr key={i}>
          <td className="meta" style={{ whiteSpace: "nowrap" }}>{fmtDate(a.ts)}</td><td>{a.actor || "system"}</td><td className="muted">{a.action.replace(".", " ")}</td><td className="truncate" style={{ maxWidth: 160 }}>{a.project_name}</td></tr>)}</tbody></table> : <Empty title="No activity yet" />}</Panel>
      </div>
    </div>}
  </div>;
}
