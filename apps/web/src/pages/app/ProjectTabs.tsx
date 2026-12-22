// Project tabs: circuits, runs, experiments (compare), plot studio, datasets, activity/comments, settings.
import React, { useMemo, useState } from "react";
import { KnowledgeButton } from "../../components/KnowledgePanel";
import { LuPlus, LuDownload, LuGitBranch, LuRotateCcw, LuTrash2, LuSave, LuUserPlus, LuMessageSquare, LuWaypoints, LuChartLine, LuDatabase, LuUpload } from "react-icons/lu";
import { del, download, get, patch, post, put, ago, bytes, fmtDate } from "../../lib/api";
import { Link, useNavigate } from "../../lib/router";
import { Badge, Button, Confirm, Empty, ErrorNotice, Field, Modal, Notice, Panel, Seg, SkeletonRows, StatusBadge, useAsync, useInterval, useToast } from "../../components/ui";
import { BarChart, Heatmap, LineChart } from "../../viz/charts";
import { Plot3D } from "../../viz/quantum";
import { CircuitView } from "../../circuit/CircuitView";
import { fromQsir } from "../../circuit/model";

// ------------------------------------------------------------------ circuits
export function CircuitsTab({ project }: { project: any }) {
  const nav = useNavigate(); const toast = useToast(); const canEdit = project.my_permissions.includes("project.edit") && !project.archived_at;
  const { data, error, loading, reload } = useAsync(() => get(`/projects/${project.id}/circuits`), [project.id]);
  const circuits = data?.circuits ?? [];
  const [creating, setCreating] = useState(false); const [name, setName] = useState("New circuit"); const [qubits, setQubits] = useState(2); const [src, setSrc] = useState(""); const [err, setErr] = useState<any>(null);
  return <div className="stack lg">
    <div className="page-head" style={{ marginBottom: 0 }}><div><h2>Circuits</h2><p>Versioned QSIR circuits. Open one in the visual designer.</p></div>
      {canEdit && <Button variant="primary" icon={<LuPlus size={15} />} onClick={() => setCreating(true)}>New circuit</Button>}</div>
    <ErrorNotice error={error} onRetry={reload} />
    {loading ? <SkeletonRows /> : !circuits.length ? <Panel><Empty icon={<LuWaypoints size={28} />} title={error ? "Circuits could not be loaded" : "No circuits yet"}>{error ? <Button onClick={reload}>Retry</Button> : <>Create a blank circuit, import code, or open a program in the editor and choose “Open in designer”.</>}</Empty></Panel> :
      <div className="grid c2">{circuits.map((c: any) => <div key={c.id} className="card hover stack" onClick={() => nav(`/app/circuits/${c.id}`)} role="link" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && nav(`/app/circuits/${c.id}`)}>
        <div className="row between"><b>{c.name}</b><div className="row"><Badge>v{c.version}</Badge><Badge>{c.source_framework}</Badge></div></div>
        <div style={{ overflow: "hidden", maxHeight: 180, pointerEvents: "none" }}><CircuitView c={fromQsir(c.qsir)} /></div>
        <div className="meta">{c.metrics.num_qubits} qubits · depth {c.metrics.depth} · {c.metrics.size} ops · updated {ago(c.updated_at)} by {c.author}</div></div>)}</div>}
    {creating && <Modal title="New circuit" onClose={() => setCreating(false)} footer={<><Button onClick={() => setCreating(false)}>Cancel</Button>
      <Button variant="primary" onClick={async () => { setErr(null); try {
        const body: any = { name }; if (src.trim()) body.source = src; else body.qsir = { schema: "qsir", version: 1, name, num_qubits: qubits, num_clbits: qubits, operations: [] };
        const r = await post(`/projects/${project.id}/circuits`, body); toast("ok", "Circuit created"); nav(`/app/circuits/${r.circuit.id}`);
      } catch (e) { setErr(e); } }}>Create</Button></>}>
      <div className="stack lg"><Field label="Name"><input className="input" value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Qubits (blank circuit)"><input className="input" type="number" min={1} max={24} value={qubits} onChange={(e) => setQubits(Number(e.target.value))} /></Field>
        <Field label="…or import from code" hint="Paste Qiskit, Cirq, PennyLane or OpenQASM. Unsupported constructs are reported."><textarea className="textarea mono" rows={8} value={src} onChange={(e) => setSrc(e.target.value)} /></Field>
        <ErrorNotice error={err} /></div></Modal>}
  </div>;
}

// ---------------------------------------------------------------------- runs
export function RunsTab({ project }: { project: any }) {
  const nav = useNavigate(); const [sel, setSel] = useState<string[]>([]);
  const { data, error, loading, reload } = useAsync(() => get(`/projects/${project.id}/jobs`, { limit: 200 }), [project.id]);
  const jobs = data?.jobs ?? [];
  const hasActive = jobs.some((j: any) => ["draft", "validating", "queued", "provisioning", "compiling", "submitted", "running", "collecting"].includes(j.status));
  useInterval(reload, hasActive ? 1500 : null);
  return <div className="stack lg">
    <div className="page-head" style={{ marginBottom: 0 }}><div><h2>Runs</h2><p>Every execution with its configuration, status and result summary.</p></div>
      <div className="row"><Button onClick={reload}>Refresh</Button><Button variant="primary" disabled={sel.length < 2} onClick={() => nav(`/app/compare?jobs=${sel.join(",")}`)}>Compare {sel.length || ""}</Button></div></div>
    <ErrorNotice error={error} onRetry={reload} />
    <Panel flush>{loading ? <div style={{ padding: 16 }}><SkeletonRows /></div> : !jobs.length ? <Empty title={error ? "Runs could not be loaded" : "No runs yet"}>{error ? <Button onClick={reload}>Retry</Button> : "Run a file from the editor or a circuit from the designer."}</Empty> :
      <table className="table"><thead><tr><th /><th>Status</th><th>Kind</th><th>Experiment</th><th>Backend</th><th className="num">Shots</th><th className="num">Runtime</th><th>Top outcome</th><th>Submitted</th></tr></thead>
        <tbody>{jobs.map((j: any) => { const top = j.result_summary?.counts_top ? Object.entries(j.result_summary.counts_top)[0] : null;
          return <tr key={j.id} className="clickable" onClick={() => nav(`/app/projects/${project.id}/jobs/${j.id}`)}>
            <td onClick={(e) => e.stopPropagation()}><input type="checkbox" aria-label="Select for comparison" checked={sel.includes(j.id)} onChange={(e) => setSel(e.target.checked ? [...sel, j.id] : sel.filter((x) => x !== j.id))} /></td>
            <td><StatusBadge status={j.status} /></td><td>{j.kind}{j.framework ? ` · ${j.framework}` : ""}</td><td className="truncate" style={{ maxWidth: 220 }}>{j.experiment_name}</td>
            <td className="meta">{j.provider_id === "qstudio_local" ? "" : j.provider_id + " / "}{j.backend}{j.config?.noise ? " · noisy" : ""}</td><td className="num">{j.shots}</td>
            <td className="num">{j.runtime_ms != null ? `${Number(j.runtime_ms).toFixed(1)} ms` : "—"}</td><td className="mono">{top ? `${top[0]} (${top[1]})` : "—"}</td><td className="meta">{ago(j.created_at)}</td></tr>; })}</tbody></table>}</Panel>
  </div>;
}

// --------------------------------------------------------------- experiments
export function ExperimentsTab({ project }: { project: any }) {
  const nav = useNavigate(); const [open, setOpen] = useState<string | null>(null); const [creating, setCreating] = useState(false); const toast = useToast();
  const { data, error, loading, reload } = useAsync(() => get(`/projects/${project.id}/experiments`), [project.id]);
  const experiments = data?.experiments ?? [];
  const exp = useAsync(() => open ? get(`/experiments/${open}`) : Promise.resolve(null), [open]);
  const hasActive = experiments.some((e: any) => ["draft", "validating", "queued", "provisioning", "compiling", "submitted", "running", "collecting"].includes(e.status));
  const expJobs = exp.data?.jobs ?? [];
  useInterval(() => { reload(); if (open) exp.reload(); }, hasActive ? 1500 : null);
  const [f, setF] = useState({ name: "", description: "" });
  return <div className="stack lg">
    <div className="page-head" style={{ marginBottom: 0 }}><div><h2>Experiment registry</h2><p>Runs are grouped into experiments with immutable source/circuit hashes, parameters, seeds and environment.</p></div>
      <Button variant="primary" icon={<LuPlus size={15} />} onClick={() => setCreating(true)}>New experiment</Button></div>
    <ErrorNotice error={error} />
    <div className="grid c2">
      <Panel title="Experiments" flush>{loading ? <div style={{ padding: 16 }}><SkeletonRows /></div> : !experiments.length ? <Empty title={error ? "Experiments could not be loaded" : "No experiments yet"}>{error && <Button onClick={reload}>Retry</Button>}</Empty> :
        <table className="table"><tbody>{experiments.map((e: any) => <tr key={e.id} className={`clickable ${open === e.id ? "selected" : ""}`} onClick={() => setOpen(e.id)}>
          <td><div style={{ fontWeight: 600 }}>{e.name}</div><div className="meta">{e.author} · {ago(e.last_run_at || e.updated_at)}</div></td><td className="num">{e.job_count} runs</td>
          <td>{e.status ? <StatusBadge status={e.status} /> : null}</td></tr>)}</tbody></table>}</Panel>
      <Panel title={exp.data?.experiment?.name || "Details"}>{!open ? <span className="muted">Select an experiment.</span> : exp.loading ? <SkeletonRows /> : exp.data && <div className="stack">
        {exp.data.experiment.description && <p className="muted">{exp.data.experiment.description}</p>}
        <table className="table"><thead><tr><th>Run</th><th>Status</th><th>Backend</th><th>Seed</th><th>Circuit hash</th></tr></thead><tbody>{expJobs.map((j: any) =>
          <tr key={j.id} className="clickable" onClick={() => nav(`/app/projects/${project.id}/jobs/${j.id}`)}><td className="mono">{j.id.slice(0, 8)}</td><td><StatusBadge status={j.status} /></td>
            <td className="meta">{j.backend}</td><td className="num">{j.result_summary?.seed ?? j.seed ?? "—"}</td><td className="mono meta">{(j.circuit_hash || "—").slice(7, 19)}</td></tr>)}</tbody></table>
        <div className="row"><Button disabled={expJobs.length < 2} onClick={() => nav(`/app/compare?jobs=${expJobs.slice(0, 6).map((j: any) => j.id).join(",")}`)}>Compare runs</Button>
          <KnowledgeButton kind="experiment" context={{ experiment_id: open }} /></div></div>}</Panel>
    </div>
    {creating && <Modal title="New experiment" onClose={() => setCreating(false)} footer={<><Button onClick={() => setCreating(false)}>Cancel</Button>
      <Button variant="primary" onClick={async () => { try { await post(`/projects/${project.id}/experiments`, f); toast("ok", "Experiment created"); setCreating(false); reload(); } catch (e: any) { toast("err", e.message); } }}>Create</Button></>}>
      <div className="stack lg"><Field label="Name"><input className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Objective / description"><textarea className="textarea" value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field></div></Modal>}
  </div>;
}

// --------------------------------------------------------------- plot studio
type PlotCfg = { type: string; source: { kind: "dataset" | "job"; id: string }; x: string; y: string[]; z?: string; title: string; xLabel: string; yLabel: string; logY?: boolean };

function rowsFromJob(res: any): any[] {
  const r = res?.result; if (r?.counts) { const tot = Object.values(r.counts).reduce((a: any, b: any) => a + b, 0) as number;
    return Object.entries(r.counts).sort().map(([k, v]: any, i) => ({ index: i, bitstring: k, count: v, frequency: v / tot, probability: r.probabilities?.[k] ?? null })); }
  if (res?.variational?.history) return res.variational.history;
  if (r?.probabilities) return Object.entries(r.probabilities).map(([k, v], i) => ({ index: i, bitstring: k, probability: v }));
  return [];
}

export function PlotsTab({ project }: { project: any }) {
  const toast = useToast();
  const plots = useAsync(() => get(`/projects/${project.id}/plots`), [project.id]);
  const datasets = useAsync(() => get(`/projects/${project.id}/datasets`), [project.id]);
  const jobs = useAsync(() => get(`/projects/${project.id}/jobs`, { limit: 100 }), [project.id]);
  const savedPlots = plots.data?.plots ?? [];
  const [cfg, setCfg] = useState<PlotCfg>({ type: "line", source: { kind: "dataset", id: "" }, x: "", y: [], title: "Untitled plot", xLabel: "", yLabel: "" });
  const [editing, setEditing] = useState<string | null>(null);
  const rows = useAsync(async () => {
    if (!cfg.source.id) return [];
    if (cfg.source.kind === "dataset") return (await get(`/datasets/${cfg.source.id}`)).dataset.data || [];
    return rowsFromJob((await get(`/jobs/${cfg.source.id}/result`)).result);
  }, [cfg.source.kind, cfg.source.id]);
  const cols = useMemo(() => rows.data && rows.data[0] ? Object.keys(rows.data[0]) : [], [rows.data]);
  const numeric = cols.filter((c) => rows.data?.some((r: any) => typeof r[c] === "number"));
  const series = cfg.y.map((yk) => ({ name: yk, points: (rows.data || []).map((r: any, i: number) => ({ x: Number(cfg.x ? r[cfg.x] : i), y: Number(r[yk]) })).filter((p: any) => Number.isFinite(p.x) && Number.isFinite(p.y)) }));
  const chart = () => {
    if (!rows.data?.length || !cfg.y.length) return <Empty icon={<LuChartLine size={28} />} title="Choose data and axes">Select a dataset or run result, an x column and one or more y columns.</Empty>;
    if (cfg.type === "bar" || cfg.type === "histogram") return <BarChart title={cfg.title} name={cfg.title} xLabel={cfg.xLabel || cfg.x} yLabel={cfg.yLabel || cfg.y[0]}
      data={rows.data.slice(0, 120).map((r: any, i: number) => ({ label: String(cfg.x ? r[cfg.x] : i), value: Number(r[cfg.y[0]]) || 0 }))} />;
    if (cfg.type === "heatmap") { const xs = Array.from(new Set(rows.data.map((r: any) => r[cfg.x]))).slice(0, 40); const ys = Array.from(new Set(rows.data.map((r: any) => r[cfg.y[0]]))).slice(0, 40);
      const m = ys.map((yv) => xs.map((xv) => Number(rows.data.find((r: any) => r[cfg.x] === xv && r[cfg.y[0]] === yv)?.[cfg.z || ""] ?? 0)));
      return <Heatmap title={cfg.title} matrix={m} rowLabels={ys.map(String)} colLabels={xs.map(String)} cell={xs.length > 16 ? 18 : 30} />; }
    if (cfg.type === "scatter3d" || cfg.type === "surface") {
      const pts = rows.data.map((r: any) => [Number(r[cfg.x]), Number(r[cfg.y[0]]), Number(r[cfg.z || ""])] as [number, number, number]).filter((p: any) => p.every(Number.isFinite));
      if (cfg.type === "surface") { const xs = Array.from(new Set(pts.map((p: any) => p[0]))).sort((a: any, b: any) => a - b); const ys = Array.from(new Set(pts.map((p: any) => p[1]))).sort((a: any, b: any) => a - b);
        const z = ys.map((yv) => xs.map((xv) => pts.find((p: any) => p[0] === xv && p[1] === yv)?.[2] ?? NaN));
        if (z.flat().some((v) => !Number.isFinite(v))) return <Notice tone="warn">A surface needs a complete x × y grid; use 3D scatter for irregular data.</Notice>;
        return <Plot3D kind="surface" grid={{ xs: xs as number[], ys: ys as number[], z }} title={cfg.title} xLabel={cfg.x} yLabel={cfg.y[0]} zLabel={cfg.z} />; }
      return <Plot3D kind="scatter3d" points={pts} title={cfg.title} xLabel={cfg.x} yLabel={cfg.y[0]} zLabel={cfg.z} />;
    }
    return <LineChart series={series} scatter={cfg.type === "scatter"} title={cfg.title} name={cfg.title} xLabel={cfg.xLabel || cfg.x || "index"} yLabel={cfg.yLabel || cfg.y.join(", ")} logY={cfg.logY} />;
  };
  const save = async () => {
    try { const body = { title: cfg.title, kind: cfg.type === "scatter3d" || cfg.type === "surface" ? cfg.type : cfg.type, config: cfg, job_id: cfg.source.kind === "job" ? cfg.source.id : undefined };
      if (editing) await put(`/plots/${editing}`, body); else { const r = await post(`/projects/${project.id}/plots`, body); setEditing(r.plot.id); }
      toast("ok", "Plot saved to project"); plots.reload(); } catch (e: any) { toast("err", e.message); }
  };
  return <div className="stack lg">
    <div className="page-head" style={{ marginBottom: 0 }}><div><h2>Plot studio</h2><p>Scientific plots from datasets and run results, rendered with the locked Q-Studio palette.</p></div>
      <div className="row"><Button onClick={() => { setEditing(null); setCfg({ type: "line", source: { kind: "dataset", id: "" }, x: "", y: [], title: "Untitled plot", xLabel: "", yLabel: "" }); }}>New plot</Button>
        <Button variant="primary" icon={<LuSave size={15} />} onClick={save} disabled={!cfg.y.length}>{editing ? "Update plot" : "Save plot"}</Button></div></div>
    <div className="grid" style={{ gridTemplateColumns: "280px 1fr" }}>
      <Panel title="Configuration"><div className="stack lg">
        <Field label="Plot type"><select className="select" value={cfg.type} onChange={(e) => setCfg({ ...cfg, type: e.target.value })}>
          {[["line", "Line"], ["scatter", "Scatter"], ["bar", "Bar"], ["histogram", "Histogram"], ["heatmap", "Heatmap (x, y → z)"], ["surface", "3D surface"], ["scatter3d", "3D scatter"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></Field>
        <Field label="Data source"><select className="select" value={`${cfg.source.kind}:${cfg.source.id}`} onChange={(e) => { const [kind, id] = e.target.value.split(":"); setCfg({ ...cfg, source: { kind: kind as any, id }, x: "", y: [] }); }}>
          <option value="dataset:">— select —</option>
          <optgroup label="Datasets">{datasets.data?.datasets.map((d: any) => <option key={d.id} value={`dataset:${d.id}`}>{d.name} ({d.row_count} rows)</option>)}</optgroup>
          <optgroup label="Run results">{jobs.data?.jobs.filter((j: any) => j.status === "succeeded").map((j: any) => <option key={j.id} value={`job:${j.id}`}>{j.kind} · {j.id.slice(0, 8)} · {ago(j.created_at)}</option>)}</optgroup></select></Field>
        <Field label="X column"><select className="select" value={cfg.x} onChange={(e) => setCfg({ ...cfg, x: e.target.value })}><option value="">(row index)</option>{cols.map((c) => <option key={c}>{c}</option>)}</select></Field>
        <Field label="Y column(s)"><div className="stack" style={{ maxHeight: 140, overflow: "auto" }}>{numeric.map((c) => <label key={c} className="check"><input type="checkbox" checked={cfg.y.includes(c)}
          onChange={(e) => setCfg({ ...cfg, y: e.target.checked ? [...cfg.y, c] : cfg.y.filter((x) => x !== c) })} />{c}</label>)}{!numeric.length && <span className="meta">No numeric columns</span>}</div></Field>
        {["heatmap", "surface", "scatter3d"].includes(cfg.type) && <Field label="Z / value column"><select className="select" value={cfg.z || ""} onChange={(e) => setCfg({ ...cfg, z: e.target.value })}><option value="">—</option>{numeric.map((c) => <option key={c}>{c}</option>)}</select></Field>}
        <Field label="Title"><input className="input" value={cfg.title} onChange={(e) => setCfg({ ...cfg, title: e.target.value })} /></Field>
        <div className="grid c2"><Field label="X label"><input className="input" value={cfg.xLabel} onChange={(e) => setCfg({ ...cfg, xLabel: e.target.value })} /></Field>
          <Field label="Y label"><input className="input" value={cfg.yLabel} onChange={(e) => setCfg({ ...cfg, yLabel: e.target.value })} /></Field></div>
        {(cfg.type === "line" || cfg.type === "scatter") && <label className="check"><input type="checkbox" checked={!!cfg.logY} onChange={(e) => setCfg({ ...cfg, logY: e.target.checked })} />Logarithmic y axis (positive values only)</label>}
      </div></Panel>
      <Panel title="Preview">{rows.loading && cfg.source.id ? <SkeletonRows /> : <ErrorNotice error={rows.error} />}{!rows.loading && chart()}</Panel>
    </div>
    <Panel title="Saved plots" flush>{plots.loading ? <div style={{ padding: 16 }}><SkeletonRows /></div> : !savedPlots.length ? <Empty title={plots.error ? "Saved plots could not be loaded" : "No saved plots"}>{plots.error && <Button onClick={plots.reload}>Retry</Button>}</Empty> :
      <table className="table"><tbody>{savedPlots.map((p: any) => <tr key={p.id} className={`clickable ${editing === p.id ? "selected" : ""}`} onClick={() => { setEditing(p.id); setCfg(p.config); }}>
        <td>{p.title}</td><td><Badge>{p.kind}</Badge></td><td className="meta">theme v{p.theme_version}</td><td className="meta">{p.author} · {ago(p.updated_at)}</td>
        <td onClick={(e) => e.stopPropagation()}><Button size="sm" variant="ghost" icon={<LuTrash2 size={13} />} aria-label="Delete plot" onClick={async () => { await del(`/plots/${p.id}`); plots.reload(); }} /></td></tr>)}</tbody></table>}</Panel>
  </div>;
}

// ------------------------------------------------------------------ datasets
export function DataTab({ project }: { project: any }) {
  const toast = useToast(); const { data, error, loading, reload } = useAsync(() => get(`/projects/${project.id}/datasets`), [project.id]);
  const datasetsList = data?.datasets ?? [];
  const jobs = useAsync(() => get(`/projects/${project.id}/jobs`, { limit: 100 }), [project.id]);
  const [view, setView] = useState<string | null>(null); const ds = useAsync(() => view ? get(`/datasets/${view}`) : Promise.resolve(null), [view]);
  const [jobSel, setJobSel] = useState("");
  return <div className="stack lg">
    <div className="page-head" style={{ marginBottom: 0 }}><div><h2>Datasets</h2><p>Upload CSV/JSON or derive tables from run results for plotting and QML.</p></div>
      <div className="row"><label className="btn"><LuUpload size={15} />Upload CSV / JSON<input type="file" accept=".csv,.json" hidden onChange={async (e) => {
        const f = e.target.files?.[0]; if (!f) return; try { await post(`/projects/${project.id}/datasets`, { name: f.name.replace(/\.\w+$/, ""), format: f.name.endsWith(".json") ? "json" : "csv", content: await f.text() }); toast("ok", "Dataset uploaded"); reload(); } catch (x: any) { toast("err", x.message); } e.target.value = ""; }} /></label>
        <select className="select" style={{ width: 240 }} value={jobSel} onChange={(e) => setJobSel(e.target.value)} aria-label="Run result"><option value="">From run result…</option>
          {jobs.data?.jobs.filter((j: any) => j.status === "succeeded").map((j: any) => <option key={j.id} value={j.id}>{j.kind} · {j.id.slice(0, 8)}</option>)}</select>
        <Button disabled={!jobSel} onClick={async () => { try { await post(`/projects/${project.id}/datasets/from-job`, { job_id: jobSel }); toast("ok", "Dataset created"); reload(); } catch (e: any) { toast("err", e.message); } }}>Create</Button></div></div>
    <div className="grid c2">
      <Panel title="Datasets" flush>{loading ? <div style={{ padding: 16 }}><SkeletonRows /></div> : !datasetsList.length ? <Empty icon={<LuDatabase size={28} />} title={error ? "Datasets could not be loaded" : "No datasets"}>{error && <Button onClick={reload}>Retry</Button>}</Empty> :
        <table className="table"><tbody>{datasetsList.map((d: any) => <tr key={d.id} className={`clickable ${view === d.id ? "selected" : ""}`} onClick={() => setView(d.id)}>
          <td>{d.name}</td><td className="num">{d.row_count} rows</td><td className="meta">{bytes(d.size_bytes)}</td>
          <td onClick={(e) => e.stopPropagation()}><div className="row end"><Button size="sm" variant="ghost" icon={<LuDownload size={13} />} aria-label="Download CSV" onClick={() => download(`/datasets/${d.id}`, { format: "csv" })} />
            <Button size="sm" variant="ghost" icon={<LuTrash2 size={13} />} aria-label="Delete" onClick={async () => { await del(`/datasets/${d.id}`); setView(null); reload(); }} /></div></td></tr>)}</tbody></table>}</Panel>
      <Panel title={ds.data?.dataset?.name || "Preview"}>{!view ? <span className="muted">Select a dataset.</span> : ds.loading ? <SkeletonRows /> : ds.data && <div style={{ maxHeight: 420, overflow: "auto" }}>
        <table className="table"><thead><tr>{ds.data.dataset.columns.map((c: string) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>{(ds.data.dataset.data || []).slice(0, 200).map((r: any, i: number) => <tr key={i}>{ds.data.dataset.columns.map((c: string) => <td key={c} className={typeof r[c] === "number" ? "num" : ""}>{r[c] == null ? "—" : String(r[c])}</td>)}</tr>)}</tbody></table>
        <div className="meta">{ds.data.dataset.content_hash}</div></div>}</Panel>
    </div></div>;
}

// --------------------------------------------------------- activity/comments
export function ActivityTab({ project }: { project: any }) {
  const act = useAsync(() => get(`/projects/${project.id}/activity`), [project.id]); const com = useAsync(() => get(`/projects/${project.id}/comments`), [project.id]);
  const activity = act.data?.activity ?? []; const comments = com.data?.comments ?? [];
  const [body, setBody] = useState(""); const toast = useToast();
  return <div className="grid c2">
    <Panel title="Activity history" flush><ErrorNotice error={act.error} onRetry={act.reload} />{act.loading ? <div style={{ padding: 16 }}><SkeletonRows /></div> : <table className="table"><tbody>{activity.map((a: any) =>
      <tr key={a.id}><td className="meta" style={{ whiteSpace: "nowrap" }}>{fmtDate(a.ts)}</td><td>{a.actor_name || "system"}</td><td><span className="mono">{a.action}</span></td>
        <td className="meta truncate" style={{ maxWidth: 220 }}>{Object.entries(a.details || {}).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ")}</td></tr>)}</tbody></table>}</Panel>
    <Panel title={<span className="row"><LuMessageSquare size={14} />Comments</span>}><div className="stack lg">
      <ErrorNotice error={com.error} onRetry={com.reload} />{comments.length ? comments.map((c: any) => <div key={c.id} className="stack" style={{ gap: 2, borderBottom: "1px solid var(--border)", paddingBottom: 8 }}>
        <div className="row between"><b>{c.author_name}</b><span className="meta">{ago(c.created_at)}</span></div><div style={{ whiteSpace: "pre-wrap" }}>{c.body}</div></div>) : <span className="muted">No comments yet.</span>}
      <textarea className="textarea" placeholder="Write a comment… mention collaborators with @email" value={body} onChange={(e) => setBody(e.target.value)} aria-label="Comment" />
      <div><Button variant="primary" disabled={!body.trim()} onClick={async () => { try { await post(`/projects/${project.id}/comments`, { body }); setBody(""); com.reload(); act.reload(); } catch (e: any) { toast("err", e.message); } }}>Comment</Button></div>
    </div></Panel></div>;
}

// ------------------------------------------------------------------- settings
export function ProjectSettingsTab({ project, onChange }: { project: any; onChange: () => void }) {
  const toast = useToast(); const nav = useNavigate(); const versions = useAsync(() => get(`/projects/${project.id}/versions`), [project.id]);
  const versionsList = versions.data?.versions ?? [];
  const [f, setF] = useState({ name: project.name, description: project.description, visibility: project.visibility, tags: project.tags.join(", ") });
  const [share, setShare] = useState({ email: "", role: "viewer", expires_in_days: "" }); const [label, setLabel] = useState(""); const [restore, setRestore] = useState<any>(null); const [delOpen, setDelOpen] = useState(false);
  const canEdit = project.my_permissions.includes("project.edit"); const canShare = project.my_permissions.includes("project.share");
  return <div className="stack xl">
    <Panel title="Details"><div className="stack lg">
      <div className="grid c2"><Field label="Name"><input className="input" value={f.name} disabled={!canEdit} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Visibility"><select className="select" value={f.visibility} disabled={!canEdit} onChange={(e) => setF({ ...f, visibility: e.target.value })}><option value="workspace">Workspace</option><option value="private">Private</option><option value="organisation">Organisation</option></select></Field></div>
      <Field label="Description (Markdown)"><textarea className="textarea" value={f.description} disabled={!canEdit} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
      <Field label="Tags"><input className="input" value={f.tags} disabled={!canEdit} onChange={(e) => setF({ ...f, tags: e.target.value })} /></Field>
      <div className="row"><Button variant="primary" disabled={!canEdit} onClick={async () => { try { await patch(`/projects/${project.id}`, { ...f, tags: f.tags.split(",").map((t: string) => t.trim()).filter(Boolean) }); toast("ok", "Project updated"); onChange(); } catch (e: any) { toast("err", e.message); } }}>Save details</Button>
        <Button icon={<LuDownload size={15} />} onClick={() => download(`/projects/${project.id}/export`).catch((e) => toast("err", e.message))}>Export project (.zip)</Button></div></div></Panel>
    <Panel title={<span className="row"><LuGitBranch size={14} />Versions</span>} actions={canEdit && <div className="row"><input className="input" style={{ width: 220, height: 30 }} placeholder="Version label" value={label} onChange={(e) => setLabel(e.target.value)} />
      <Button size="sm" variant="primary" onClick={async () => { try { const r = await post(`/projects/${project.id}/versions`, { label }); toast("ok", `Saved version ${r.version}`); setLabel(""); versions.reload(); } catch (e: any) { toast("err", e.message); } }}>Save version</Button></div>} flush>
      <ErrorNotice error={versions.error} onRetry={versions.reload} />{versions.loading ? <div style={{ padding: 16 }}><SkeletonRows /></div> : !versionsList.length ? <Empty title={versions.error ? "Versions could not be loaded" : "No saved versions"}>{versions.error ? <Button onClick={versions.reload}>Retry</Button> : "A version snapshots all files and circuits so you can restore them later."}</Empty> :
        <table className="table"><thead><tr><th>Version</th><th>Label</th><th className="num">Files</th><th className="num">Circuits</th><th>Author</th><th>Created</th><th /></tr></thead>
          <tbody>{versionsList.map((v: any) => <tr key={v.id}><td className="num">v{v.version}</td><td>{v.label}</td><td className="num">{v.file_count}</td><td className="num">{v.circuit_count}</td><td>{v.author}</td><td className="meta">{fmtDate(v.created_at)}</td>
            <td>{canEdit && <Button size="sm" icon={<LuRotateCcw size={13} />} onClick={() => setRestore(v)}>Restore</Button>}</td></tr>)}</tbody></table>}</Panel>
    <Panel title={<span className="row"><LuUserPlus size={14} />Collaborators</span>}><div className="stack lg">
      {project.members.length ? <table className="table"><tbody>{project.members.map((m: any) => <tr key={m.id}><td>{m.display_name}</td><td className="muted">{m.email}</td><td><Badge>{m.role_id}</Badge></td>
        <td className="meta">{m.expires_at ? `expires ${fmtDate(m.expires_at)}` : "no expiry"}</td><td>{canShare && <Button size="sm" variant="ghost" onClick={async () => { await del(`/projects/${project.id}/members/${m.id}`); onChange(); }}>Remove</Button>}</td></tr>)}</tbody></table>
        : <span className="muted">Only workspace members (per visibility) can access this project.</span>}
      {canShare && <div className="row wrap"><input className="input" style={{ width: 260 }} placeholder="Colleague's email" value={share.email} onChange={(e) => setShare({ ...share, email: e.target.value })} aria-label="Collaborator email" />
        <select className="select" style={{ width: 140 }} value={share.role} onChange={(e) => setShare({ ...share, role: e.target.value })} aria-label="Role"><option value="viewer">Viewer</option><option value="developer">Developer</option><option value="researcher">Researcher</option></select>
        <input className="input" style={{ width: 120 }} placeholder="Expires (days)" value={share.expires_in_days} onChange={(e) => setShare({ ...share, expires_in_days: e.target.value.replace(/\D/g, "") })} aria-label="Expiry in days" />
        <Button onClick={async () => { try { await post(`/projects/${project.id}/members`, { email: share.email, role: share.role, expires_in_days: share.expires_in_days ? Number(share.expires_in_days) : undefined }); toast("ok", "Project shared"); setShare({ email: "", role: "viewer", expires_in_days: "" }); onChange(); } catch (e: any) { toast("err", e.message); } }}>Share</Button></div>}
    </div></Panel>
    {project.my_permissions.includes("project.delete") && <Panel title="Danger zone"><div className="row wrap">
      {project.archived_at ? <Button icon={<LuRotateCcw size={15} />} onClick={async () => { await post(`/projects/${project.id}/restore`); onChange(); }}>Restore from archive</Button>
        : <Button onClick={async () => { await post(`/projects/${project.id}/archive`); toast("ok", "Archived"); onChange(); }}>Archive project</Button>}
      <Button variant="danger" icon={<LuTrash2 size={15} />} onClick={() => setDelOpen(true)}>Delete project</Button></div></Panel>}
    {restore && <Confirm title={`Restore version ${restore.version}`} confirmLabel="Restore" onClose={() => setRestore(null)}
      message={<p>Files and circuits will be restored to <b>v{restore.version}</b> ({restore.label}). The current state is saved as a new version first, so this is reversible.</p>}
      onConfirm={async () => { const r = await post(`/projects/${project.id}/versions/${restore.version}/restore`); toast("ok", `Restored v${r.restored}; previous state saved as v${r.safety_version}`); versions.reload(); }} />}
    {delOpen && <Confirm title="Delete project" danger confirmLabel="Delete" onClose={() => setDelOpen(false)} message={<p>Delete <b>{project.name}</b>?</p>}
      onConfirm={async () => { await del(`/projects/${project.id}`); nav("/app/projects"); }} />}
  </div>;
}

export { Link, Seg };
