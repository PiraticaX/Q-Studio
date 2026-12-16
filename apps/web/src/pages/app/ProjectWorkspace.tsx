// Project workspace: IDE (explorer, tabbed editor, run configuration, console, live circuit preview)
// plus project tabs for circuits, runs, experiments, plots, datasets, activity and settings.
import { desktop } from "../../lib/desktop";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { isValidSmiles } from "../../components/MoleculeViewer";
import { LuFile, LuFilePlus, LuFolder, LuPlay, LuSave, LuSquare, LuTrash2, LuPencil, LuX, LuTerminal, LuTriangleAlert, LuWaypoints, LuDownload, LuCpu, LuUpload } from "react-icons/lu";
import { del, download, get, post, put, ago, bytes, fmtDate } from "../../lib/api";
import { Link, useNavigate } from "../../lib/router";
import { followDocument, followRun } from "../../lib/copilotSession";
import { useSession } from "../../lib/session";
import { Badge, Button, Confirm, Empty, ErrorNotice, FidelityBadge, Field, Modal, Notice, Panel, SkeletonRows, Spinner, StatusBadge, Tabs, useAsync, useToast, Kbd } from "../../components/ui";
import { CodeEditor, Diagnostic } from "../../components/CodeEditor";
import { CircuitView } from "../../circuit/CircuitView";
import { fromQsir } from "../../circuit/model";
import { Histogram } from "../../viz/quantum";
import { RunsTab, ExperimentsTab, PlotsTab, DataTab, ActivityTab, ProjectSettingsTab, CircuitsTab } from "./ProjectTabs";

const LANG: Record<string, string> = { py: "python", qasm: "openqasm", json: "json", md: "markdown", ipynb: "json" };
const ext = (p: string) => p.split(".").pop()?.toLowerCase() || "";
const TERMINAL = ["succeeded", "failed", "cancelled", "timed_out", "unknown"];

type OpenFile = { path: string; content: string; saved: string; revision: number; state: "saved" | "saving" | "dirty" | "conflict" | "error"; error?: string };

export function ProjectWorkspace({ projectId, tab }: { projectId: string; tab: string }) {
  const nav = useNavigate();
  const { data, error, loading, reload } = useAsync(() => get(`/projects/${projectId}`), [projectId]);
  useEffect(() => { try { localStorage.setItem("qs-last-project", projectId); } catch { /* */ } }, [projectId]);
  if (loading) return <div className="page"><SkeletonRows n={6} /></div>;
  if (error) return <div className="page"><ErrorNotice error={error} onRetry={reload} /></div>;
  const p = data.project;
  const tabs = [{ id: "code", label: "Code" }, { id: "circuits", label: "Circuits" }, { id: "runs", label: "Runs" }, { id: "experiments", label: "Experiments" },
    { id: "plots", label: "Plots" }, { id: "data", label: "Datasets" }, { id: "activity", label: "Activity" }, { id: "settings", label: "Settings" }];
  return <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
    <div className="row between" style={{ padding: "8px 16px", borderBottom: "1px solid var(--border)", background: "var(--panel)" }}>
      <div className="row"><Link to="/app/projects" className="meta">Projects</Link><span className="meta">/</span><b>{p.name}</b><Badge>{p.framework}</Badge>
        {p.archived_at && <Badge tone="warn">Archived — read only</Badge>}<Badge>{p.my_role}</Badge></div>
      <div style={{ minWidth: 0 }}><Tabs tabs={tabs as any} value={tab as any} onChange={(t) => nav(`/app/projects/${projectId}/${t}`)} /></div>
    </div>
    <div style={{ flex: 1, minHeight: 0, overflow: tab === "code" ? "hidden" : "auto" }}>
      {tab === "code" && <IDE project={p} />}
      {tab === "circuits" && <div className="page"><CircuitsTab project={p} /></div>}
      {tab === "runs" && <div className="page"><RunsTab project={p} /></div>}
      {tab === "experiments" && <div className="page"><ExperimentsTab project={p} /></div>}
      {tab === "plots" && <div className="page"><PlotsTab project={p} /></div>}
      {tab === "data" && <div className="page"><DataTab project={p} /></div>}
      {tab === "activity" && <div className="page"><ActivityTab project={p} /></div>}
      {tab === "settings" && <div className="page"><ProjectSettingsTab project={p} onChange={reload} /></div>}
    </div></div>;
}

function buildTree(files: any[]) {
  const dirs = new Map<string, any[]>();
  for (const f of files) { const i = f.path.lastIndexOf("/"); const d = i >= 0 ? f.path.slice(0, i) : ""; dirs.set(d, [...(dirs.get(d) || []), f]); }
  return Array.from(dirs.entries()).sort(([a], [b]) => a.localeCompare(b));
}

const NOISE: Record<string, any> = {
  none: null, light: { depolarizing_1q: 0.001, depolarizing_2q: 0.01, readout_p01: 0.01, readout_p10: 0.02 },
  moderate: { depolarizing_1q: 0.005, depolarizing_2q: 0.03, amplitude_damping: 0.005, readout_p01: 0.02, readout_p10: 0.04 },
};

function IDE({ project }: { project: any }) {
  const toast = useToast(); const nav = useNavigate(); const s = useSession();
  const canEdit = project.my_permissions.includes("project.edit") && !project.archived_at;
  const canRun = project.my_permissions.includes("job.run") && !project.archived_at;
  const { data: filesData, reload: reloadFiles } = useAsync(() => get(`/projects/${project.id}/files`), [project.id]);
  const [open, setOpen] = useState<OpenFile[]>([]); const [active, setActive] = useState<string | null>(null);
  const [conv, setConv] = useState<any>(null); const [diag, setDiag] = useState<Diagnostic[]>([]);
  const [structurePaths, setStructurePaths] = useState<string[]>([]);
  useEffect(() => setStructurePaths([]), [project.id]);
  const structureFiles: {path: string}[] = (filesData?.files || []).filter((f: {path: string}) => /\.(xyz|smi|smiles)$/i.test(f.path));
  const [cfg, setCfg] = useState({ backend: "statevector", shots: s.preferences?.default_shots || 1024, seed: "", noise: "none" });
  const [job, setJob] = useState<any>(null); const [logs, setLogs] = useState<any[]>([]); const [result, setResult] = useState<any>(null); const [runErr, setRunErr] = useState<any>(null);
  const [bottom, setBottom] = useState<"console" | "problems" | "environment">("console");
  const [newFile, setNewFile] = useState(false); const [renaming, setRenaming] = useState<string | null>(null); const [deleting, setDeleting] = useState<string | null>(null);
  const esRef = useRef<EventSource | null>(null);
  const cur = open.find((f) => f.path === active) || null;
  useEffect(() => {
    const key = `${s.user?.id || 'local'}:${s.workspace?.id || 'default'}`;
    if (job) followRun(key, {j:job,res:result,logs});
    else if (cur) followDocument(key, `${project.name} · ${cur.path} (editor, not an executed result)`, cur.content);
  }, [job,result,logs,cur?.content,cur?.path,project.id,s.user?.id,s.workspace?.id]);
  const lang = cur ? LANG[ext(cur.path)] || "plaintext" : "python";
  const fw = lang === "openqasm" ? "openqasm" : (cur?.content.includes("pennylane") ? "pennylane" : cur?.content.includes("cirq") ? "cirq" : cur?.content.includes("qiskit") ? "qiskit" : project.framework);

  const openFile = useCallback(async (path: string) => {
    if (open.some((f) => f.path === path)) { setActive(path); return; }
    try { const r = await get(`/projects/${project.id}/file`, { path });
      if (r.file.encoding !== "utf-8") { toast("info", "Binary file: download it from the explorer to view."); return; }
      setOpen((o) => [...o, { path, content: r.file.content, saved: r.file.content, revision: r.file.revision, state: "saved" }]); setActive(path);
    } catch (e: any) { toast("err", e.message); }
  }, [open, project.id]);

  useEffect(() => { // open the main file on first load
    if (filesData && !open.length) { const main = filesData.files.find((f: any) => /^src\/main\.(py|qasm)$/.test(f.path)) || filesData.files[0]; if (main) openFile(main.path); }
  }, [filesData]);

  const save = useCallback(async (path?: string) => {
    const f = open.find((x) => x.path === (path || active)); if (!f || f.content === f.saved || !canEdit) return;
    setOpen((o) => o.map((x) => x.path === f.path ? { ...x, state: "saving" } : x));
    try {
      const r = await put(`/projects/${project.id}/file`, { path: f.path, content: f.content, base_revision: f.revision });
      setOpen((o) => o.map((x) => x.path === f.path ? { ...x, saved: f.content, revision: r.file.revision, state: x.content === f.content ? "saved" : "dirty" } : x));
    } catch (e: any) {
      setOpen((o) => o.map((x) => x.path === f.path ? { ...x, state: e.code === "revision_conflict" ? "conflict" : "error", error: e.message } : x));
      toast("err", e.message);
    }
  }, [open, active, canEdit]);

  // Autosave (debounced) and live static analysis of the active file.
  useEffect(() => {
    if (!cur) return;
    const t1 = cur.content !== cur.saved && cur.state !== "conflict" ? setTimeout(() => save(cur.path), 1500) : null;
    const t2 = ["python", "openqasm"].includes(lang) ? setTimeout(async () => {
      try { const r = await post("/convert/code-to-circuit", { source: cur.content, framework: lang === "openqasm" ? "openqasm" : undefined });
        setConv(r); setDiag([...r.unsupported.map((u: any) => ({ line: u.line, message: `${u.construct}: ${u.reason}` })), ...r.warnings.filter((w: any) => w.line).map((w: any) => ({ line: w.line, message: w.message }))]);
      } catch { /* analysis is advisory */ }
    }, 700) : null;
    return () => { t1 && clearTimeout(t1); t2 && clearTimeout(t2); };
  }, [cur?.content, cur?.path]);

  useEffect(() => () => esRef.current?.close(), []);

  const follow = (jobId: string) => {
    esRef.current?.close(); setLogs([]);
    const es = new EventSource(`/api/v1/jobs/${jobId}/events`); esRef.current = es;
    es.addEventListener("log", (e: any) => setLogs((l) => [...l, JSON.parse(e.data)].slice(-2000)));
    es.addEventListener("status", (e: any) => setJob((j: any) => ({ ...j, ...JSON.parse(e.data) })));
    es.addEventListener("done", async (e: any) => {
      es.close(); const st = JSON.parse(e.data).status;
      const full = await get(`/jobs/${jobId}`); setJob(full.job);
      if (st === "succeeded") { const r = await get(`/jobs/${jobId}/result`); setResult(r.result); toast("ok", "Run completed"); }
      else toast(st === "cancelled" ? "warn" : "err", full.job.error_message || `Run ${st}`);
    });
    es.onerror = () => { /* the browser retries automatically; terminal state is fetched on 'done' */ };
  };

  const run = async (native = false) => {
    if (!cur || !canRun) return;
    await save(cur.path); setRunErr(null); setResult(null); setBottom("console");
    try {
      for (const path of structurePaths.filter(path => /\.(smi|smiles)$/i.test(path))) {
        const { file } = await get(`/projects/${project.id}/file`, {path});
        if (!isValidSmiles(file.content.trim())) throw new Error(`Invalid SMILES in ${path}. Save one valid molecular graph before linking it.`);
      }
      const r = await post(`/projects/${project.id}/jobs`, {
        kind: native ? "native" : "source", source_path: cur.path, framework: lang === "openqasm" ? "openqasm" : native ? (fw === "openqasm" ? undefined : fw) : undefined,
        structure_paths: structurePaths.filter(path => structureFiles.some(f => f.path === path)),
        backend: NOISE[cfg.noise] ? "density_matrix" : cfg.backend, shots: Number(cfg.shots), seed: cfg.seed === "" ? undefined : Number(cfg.seed), noise: NOISE[cfg.noise] || undefined,
      });
      setJob(r.job); follow(r.job.id);
    } catch (e: any) { setRunErr(e); if (e.details?.unsupported) setBottom("problems"); }
  };

  const libraryWorkflow = /^algorithm:/.test(project.template || "") && filesData?.files.some((f:any)=>f.path === "qstudio.algorithm.json");
  const runLibraryWorkflow = async () => {
    setRunErr(null);setResult(null);setBottom("console");
    try {
      const edited = open.find(f=>f.path === "qstudio.algorithm.json");
      if (edited?.state === "dirty") await save(edited.path);
      const {file} = await get(`/projects/${project.id}/file`, {path:"qstudio.algorithm.json"});
      const workflow = JSON.parse(file.content);
      if (workflow.schema !== "qstudio.algorithm/1" || `algorithm:${workflow.algorithm_id}` !== project.template) throw new Error("Invalid library workflow configuration");
      const {job} = await post(`/projects/${project.id}/jobs`, {kind:"algorithm",algorithm_id:workflow.algorithm_id,algorithm_params:workflow.params,backend:"statevector",shots:Number(cfg.shots),seed:cfg.seed === "" ? undefined:Number(cfg.seed),experiment_name:project.name});
      setJob(job);follow(job.id);
    } catch(error) {setRunErr(error);}
  };

  const status = cur ? { saved: "Saved", saving: "Saving…", dirty: "Unsaved changes", conflict: "Conflict — reload to merge", error: "Save failed" }[cur.state] : "";
  const tree = useMemo(() => buildTree(filesData?.files || []), [filesData]);
  const circuitDoc = conv?.circuit ? fromQsir(conv.circuit) : null;
  const r = result?.result;

  return <div className="ide">
    <aside className="explorer" aria-label="File explorer">
      <div className="row between" style={{ padding: "8px 10px", borderBottom: "1px solid var(--border)" }}><span className="label">EXPLORER</span>
        {canEdit && <div className="row" style={{ gap: 2 }}><Button size="sm" variant="ghost" icon={<LuFilePlus size={14} />} aria-label="New file" onClick={() => setNewFile(true)} />
          <label className="btn sm ghost icon" aria-label="Upload file" title="Upload file"><LuUpload size={14} /><input type="file" hidden onChange={async (e) => {
            const fl = e.target.files?.[0]; if (!fl) return; const text = await fl.text();
            try { await put(`/projects/${project.id}/file`, { path: fl.name, content: text }); reloadFiles(); toast("ok", `Uploaded ${fl.name}`); } catch (x: any) { toast("err", x.message); } e.target.value = ""; }} /></label></div>}</div>
      {!filesData ? <div style={{ padding: 10 }}><SkeletonRows n={4} /></div> : tree.map(([dir, files]) => <div key={dir}>
        {dir && <div className="tree-item" style={{ color: "var(--text-muted)" }}><LuFolder size={14} />{dir}</div>}
        {files.map((f: any) => <div key={f.path} className={`tree-item ${active === f.path ? "active" : ""}`} style={{ paddingLeft: dir ? 26 : 10 }} role="button" tabIndex={0}
          onClick={() => openFile(f.path)} onKeyDown={(e) => e.key === "Enter" && openFile(f.path)} title={`${f.path} · ${bytes(f.size_bytes)} · rev ${f.revision}`}>
          <LuFile size={13} /><span className="grow truncate">{f.path.split("/").pop()}</span>
          {canEdit && <span className="row" style={{ gap: 0 }} onClick={(e) => e.stopPropagation()}>
            <button className="btn sm ghost icon" style={{ width: 22, height: 22 }} aria-label={`Rename ${f.path}`} onClick={() => setRenaming(f.path)}><LuPencil size={11} /></button>
            <button className="btn sm ghost icon" style={{ width: 22, height: 22 }} aria-label={`Delete ${f.path}`} onClick={() => setDeleting(f.path)}><LuTrash2 size={11} /></button></span>}
        </div>)}</div>)}
    </aside>

    <section className="editor-area">
      <div className="filetabs" role="tablist">{open.map((f) => <div key={f.path} role="tab" aria-selected={f.path === active} className={`filetab ${f.path === active ? "active" : ""}`} onClick={() => setActive(f.path)}>
        {f.path.split("/").pop()}{f.content !== f.saved && <span className="dirty" aria-label="unsaved" />}
        <button className="btn ghost icon" style={{ width: 18, height: 18 }} aria-label={`Close ${f.path}`} onClick={(e) => { e.stopPropagation(); if (f.content !== f.saved) save(f.path);
          setOpen((o) => o.filter((x) => x.path !== f.path)); if (active === f.path) setActive(open.find((x) => x.path !== f.path)?.path || null); }}><LuX size={11} /></button></div>)}</div>
      <div className="row wrap" style={{ padding: "6px 10px", borderBottom: "1px solid var(--border)", background: "var(--panel)", gap: 8 }}>
        <Button size="sm" variant="primary" icon={<LuPlay size={13} />} disabled={!cur || !canRun || (job && !TERMINAL.includes(job.status))} onClick={() => run(false)} title="Static extraction → Q-Studio simulator (Ctrl+Enter)">{libraryWorkflow ? "Run source preview" : "Run"}</Button>
        {libraryWorkflow && <Button size="sm" variant="primary" disabled={!canRun || (job && !TERMINAL.includes(job.status))} onClick={runLibraryWorkflow}>Run library workflow</Button>}
        {!desktop && <Button size="sm" icon={<LuTerminal size={13} />} disabled={!cur || !canRun || lang !== "python" || (job && !TERMINAL.includes(job.status))} onClick={() => run(true)} title="Execute the Python file in the sandbox (requires the SDK in the worker image)">Run natively</Button>}
        {job && !TERMINAL.includes(job.status) && <Button size="sm" variant="danger" icon={<LuSquare size={12} />} onClick={() => post(`/jobs/${job.id}/cancel`).catch((e) => toast("err", e.message))}>Cancel</Button>}
        <select className="select" style={{ width: 150, height: 28 }} aria-label="Simulator backend" value={cfg.backend} onChange={(e) => setCfg({ ...cfg, backend: e.target.value })} disabled={!!NOISE[cfg.noise]}>
          <option value="statevector">Statevector</option><option value="density_matrix">Density matrix</option></select>
        <label className="row meta">Shots<input className="input mono" style={{ width: 84, height: 28 }} type="number" min={0} max={1000000} value={cfg.shots} onChange={(e) => setCfg({ ...cfg, shots: e.target.value as any })} /></label>
        <label className="row meta">Seed<input className="input mono" style={{ width: 84, height: 28 }} placeholder="random" value={cfg.seed} onChange={(e) => setCfg({ ...cfg, seed: e.target.value.replace(/\D/g, "") })} /></label>
        <label className="row meta">Noise<select className="select" style={{ width: 150, height: 28 }} value={cfg.noise} onChange={(e) => setCfg({ ...cfg, noise: e.target.value })}>
          <option value="none">Ideal</option><option value="light">Light (synthetic)</option><option value="moderate">Moderate (synthetic)</option></select></label>
        <span className="grow" />
        {conv && <FidelityBadge fidelity={conv.fidelity} />}
        <span className="meta">{status}</span>
        {cur?.state === "conflict" && <Button size="sm" onClick={async () => { const r = await get(`/projects/${project.id}/file`, { path: cur.path });
          setOpen((o) => o.map((x) => x.path === cur.path ? { ...x, revision: r.file.revision, saved: r.file.content, state: "dirty" } : x)); toast("info", "Remote revision loaded; your edits are kept. Save to overwrite."); }}>Resolve</Button>}
        <Button size="sm" variant="ghost" icon={<LuSave size={13} />} disabled={!cur || cur.content === cur.saved || !canEdit} onClick={() => save()}>Save</Button>
      </div>
      {!!structureFiles.length && <details style={{padding: "6px 10px"}}><summary>Link molecule files to this run</summary>
        <div className="row wrap">{structureFiles.map(f => <label key={f.path}><input type="checkbox" checked={structurePaths.includes(f.path)}
          disabled={structurePaths.length >= 8 && !structurePaths.includes(f.path)}
          onChange={e => setStructurePaths(prior => e.target.checked ? [...prior, f.path] : prior.filter(p => p !== f.path))} /> {f.path}</label>)}</div>
      </details>}
      {cur ? <CodeEditor key={cur.path} value={cur.content} language={lang} framework={fw} diagnostics={diag} fontSize={s.preferences?.editor_font_size || 13} readOnly={!canEdit}
        onChange={(v) => setOpen((o) => o.map((x) => x.path === cur.path ? { ...x, content: v, state: x.state === "conflict" ? "conflict" : "dirty" } : x))}
        onSave={() => save()} onRun={() => run(false)} ariaLabel={`Editing ${cur.path}`} />
        : <Empty icon={<LuFile size={28} />} title="No file open">Select a file in the explorer or create one. <Kbd>Ctrl S</Kbd> saves, <Kbd>Ctrl Enter</Kbd> runs.</Empty>}
    </section>

    <section className="bottom" aria-label="Output panel">
      <div className="row" style={{ borderBottom: "1px solid var(--border)", paddingRight: 8 }}>
        <Tabs value={bottom} onChange={setBottom} tabs={[{ id: "console", label: <span className="row"><LuTerminal size={13} />Console</span> },
          { id: "problems", label: <span className="row"><LuTriangleAlert size={13} />Problems {diag.length + (conv?.unsupported?.length ? 0 : 0) > 0 && <Badge tone="warn">{diag.length}</Badge>}</span> },
          { id: "environment", label: "Environment" }]} />
        <span className="grow" />{job && <><StatusBadge status={job.status} /><span className="meta">{job.runtime_ms != null ? `${Number(job.runtime_ms).toFixed(1)} ms` : ""}</span>
          <Link className="link meta" to={`/app/projects/${project.id}/jobs/${job.id}`}>Open results</Link></>}
      </div>
      {bottom === "console" && <div className="console" role="log" aria-live="polite">
        {runErr && <div className="stderr">{runErr.message}{runErr.details?.unsupported?.map((u: any, i: number) => <div key={i}>  line {u.line}: {u.construct} — {u.reason}</div>)}</div>}
        {!job && !runErr && <span className="system">Ready. Press Run (Ctrl+Enter) to simulate the active file.</span>}
        {job && <div className="system">job {job.id} · {job.provider_id}/{job.backend} · {job.status}</div>}
        {logs.map((l) => <div key={l.id} className={l.stream}>{l.line}</div>)}
        {job?.error_message && TERMINAL.includes(job.status) && <div className="stderr">{job.error_message}</div>}
      </div>}
      {bottom === "problems" && <div className="console">{conv ? <>
        <div className="system">Static analysis: fidelity {conv.fidelity} ({conv.framework})</div>
        {conv.unsupported.map((u: any, i: number) => <div key={i} className="stderr">line {u.line ?? "?"}: {u.construct} — {u.reason}</div>)}
        {conv.warnings.map((w: any, i: number) => <div key={"w" + i}>warning{w.line ? ` line ${w.line}` : ""}: {w.message}</div>)}
        {conv.assumptions.map((a: string, i: number) => <div key={"a" + i} className="system">note: {a}</div>)}
        {!conv.unsupported.length && !conv.warnings.length && <div className="system">No problems detected.</div>}</> : <span className="system">Open a Python or OpenQASM file to analyse it.</span>}</div>}
      {bottom === "environment" && <div className="console">{job?.environment && Object.keys(job.environment).length ? <pre style={{ margin: 0 }}>{JSON.stringify(job.environment, null, 2)}</pre> :
        <span className="system">Environment details (Python, NumPy, SciPy, installed SDK versions) are captured with each completed run.</span>}</div>}
    </section>

    <aside className="right" aria-label="Circuit preview and results">
      <Panel title={<span className="row"><LuWaypoints size={14} />Circuit preview</span>} actions={circuitDoc && canEdit ? <Button size="sm" onClick={async () => {
        try { const rr = await post(`/projects/${project.id}/circuits`, { name: (cur?.path.split("/").pop() || "circuit").replace(/\.\w+$/, ""), qsir: conv.circuit }); toast("ok", "Circuit saved"); nav(`/app/circuits/${rr.circuit.id}`); }
        catch (e: any) { toast("err", e.message); } }}>Save and open in Designer</Button> : undefined}>
        {conv?.circuit ? <div className="stack"><div style={{ overflowX: "auto" }}><CircuitView c={circuitDoc!} /></div>
          <div className="row wrap"><FidelityBadge fidelity={conv.fidelity} /><Badge>{conv.metrics?.num_qubits} qubits</Badge><Badge>depth {conv.metrics?.depth}</Badge><Badge>{conv.metrics?.size} ops</Badge></div>
          {conv.unsupported.length > 0 && <Notice tone="warn">{conv.unsupported.length} construct(s) could not be represented; the preview is partial and your source is unchanged.</Notice>}</div>
          : <span className="muted">{conv ? "No statically identifiable circuit in this file." : "Open a quantum program to preview its circuit."}</span>}
      </Panel>
      <div style={{ height: 12 }} />
      <Panel title={<span className="row"><LuCpu size={14} />Latest result</span>}>
        {job && !TERMINAL.includes(job.status) ? <Spinner label={`Job ${job.status}…`} /> : r ? <div className="stack">
          <div className="row wrap"><Badge>{r.method}</Badge><Badge>{r.shots} shots</Badge><Badge>seed {r.seed}</Badge></div>
          {r.counts && <Histogram counts={r.counts} probabilities={r.probabilities} maxBars={16} />}
          {result?.result?.observables && <table className="table"><tbody>{result.result.observables.map((o: any, i: number) => <tr key={i}><td className="mono">⟨{o.observable}⟩</td><td className="num">{o.value?.toFixed(6)}</td></tr>)}</tbody></table>}
          <Link className="btn sm" to={`/app/projects/${project.id}/jobs/${job.id}`}>Open visualisation studio</Link></div>
          : result && result.native ? <Notice>Native run finished — see the console output.</Notice> : <span className="muted">Run the active file to see results here.</span>}
      </Panel>
    </aside>

    {newFile && <NameModal title="New file" initial="src/" hint="Allowed: .py .qasm .md .json .csv .txt .toml .yaml .xyz .smi .smiles" onClose={() => setNewFile(false)} onSubmit={async (path) => {
      await put(`/projects/${project.id}/file`, { path, content: path.endsWith(".qasm") ? 'OPENQASM 2.0;\ninclude "qelib1.inc";\n' : "" }); reloadFiles(); openFile(path); }} />}
    {renaming && <NameModal title="Rename file" initial={renaming} onClose={() => setRenaming(null)} onSubmit={async (np) => {
      await post(`/projects/${project.id}/file/rename`, { new_path: np }, { path: renaming }); setOpen((o) => o.filter((x) => x.path !== renaming)); reloadFiles(); }} />}
    {deleting && <Confirm title="Delete file" danger confirmLabel="Delete" onClose={() => setDeleting(null)} message={<p>Delete <code>{deleting}</code>? It remains recoverable through project versions.</p>}
      onConfirm={async () => { await del(`/projects/${project.id}/file`, { path: deleting }); setOpen((o) => o.filter((x) => x.path !== deleting)); reloadFiles(); }} />}
  </div>;
}

export function NameModal({ title, initial, hint, onClose, onSubmit }: { title: string; initial: string; hint?: string; onClose: () => void; onSubmit: (v: string) => Promise<void> }) {
  const [v, setV] = useState(initial); const [busy, setBusy] = useState(false); const [err, setErr] = useState<any>(null);
  const go = async () => { setBusy(true); setErr(null); try { await onSubmit(v.trim()); onClose(); } catch (e) { setErr(e); } finally { setBusy(false); } };
  return <Modal title={title} onClose={onClose} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" loading={busy} onClick={go}>Save</Button></>}>
    <div className="stack"><Field label="Path / name" hint={hint}><input className="input mono" value={v} onChange={(e) => setV(e.target.value)} onKeyDown={(e) => e.key === "Enter" && go()} /></Field><ErrorNotice error={err} /></div></Modal>;
}

export { download, ago, fmtDate };
