// Quantum algorithm library: catalogue, mathematical background (KaTeX), configurable parameters,
// circuit preview, generated code, simulation in a project and cloning into a new project.
import React, { useEffect, useState } from "react";
import katex from "katex";
import { LuPlay, LuCopy, LuBookOpen } from "react-icons/lu";
import { desktop } from "../../lib/desktop";
import { get, post } from "../../lib/api";
import { Link, useNavigate } from "../../lib/router";
import { useSession } from "../../lib/session";
import { Badge, Button, ErrorNotice, Field, Notice, Panel, SkeletonRows, StatusBadge, useAsync, useToast } from "../../components/ui";
import { CircuitView } from "../../circuit/CircuitView";
import { fromQsir } from "../../circuit/model";
import { CodeEditor } from "../../components/CodeEditor";

const ESOL = "esol_solubility";
const NIKKEI225 = "portfolio_nikkei225";

function Tex({ src }: { src: string }) {
  const html = katex.renderToString(src, { throwOnError: false, displayMode: true });
  return <div dangerouslySetInnerHTML={{ __html: html }} style={{ overflowX: "auto" }} />;
}

export function Algorithms() {
  const { data, error, loading } = useAsync(() => get("/algorithms"), []); const nav = useNavigate();
  const cats = data ? Array.from(new Set(data.algorithms.map((a: any) => a.category))) as string[] : [];
  return <div className="page"><div className="page-head"><div><h1>Algorithm library</h1><p>Algorithms with configurable circuits, simulations and research benchmarks.</p></div></div>
    <ErrorNotice error={error} />{loading ? <SkeletonRows n={6} /> : cats.map((c) => <section key={c} style={{ marginBottom: 28 }}>
      <h2 style={{ marginBottom: 12 }}>{c}</h2>
      <div className="grid c3">{data.algorithms.filter((a: any) => a.category === c).map((a: any) => <div key={a.id} className="card hover stack" role="link" tabIndex={0}
        onClick={() => nav(`/app/algorithms/${a.id}`)} onKeyDown={(e) => e.key === "Enter" && nav(`/app/algorithms/${a.id}`)}>
        <div className="row between"><b>{a.name}</b>{a.execution_kind && <Badge tone="info">{a.execution_kind}</Badge>}</div><p className="muted">{a.summary}</p></div>)}</div></section>)}</div>;
}

export function AlgorithmDetail({ id }: { id: string }) {
  const s = useSession(); const nav = useNavigate(); const toast = useToast();
  const { data, error, loading } = useAsync(() => get("/algorithms"), []);
  const portfolio = id === NIKKEI225;
  const esol = id === ESOL;
  const classical = ["classical_neural_network", "simulated_annealing", "portfolio_optimization"].includes(id);
  const a = data?.algorithms.find((x: any) => x.id === id);
  const [params, setParams] = useState<Record<string, any>>({}); const [built, setBuilt] = useState<any>(null); const [buildErr, setBuildErr] = useState<any>(null);
  const [benchmark, setBenchmark] = useState<{ name: string; text: string } | null>(null);
  const [fileError, setFileError] = useState("");
  const [reading, setReading] = useState(false);
  const projects = useAsync(() => s.workspace ? get("/projects", { workspace_id: s.workspace.id }) : Promise.resolve({ projects: [] }), [s.workspace?.id]);
  const [pid, setPid] = useState(""); const [job, setJob] = useState<any>(null); const [busy, setBusy] = useState(false);
  const projectFiles = useAsync(() => (portfolio || esol) && pid ? get(`/projects/${pid}/files`) : Promise.resolve(null), [pid, portfolio, esol]);
  const savedBenchmark = projectFiles.data?.files.find((f: { path: string }) => f.path === "data/port5.txt");
  const hasEsolFiles = ["data/esol.csv", "data/molecules.json"].every(path =>
    projectFiles.data?.files.some((f: { path: string }) => f.path === path));
  useEffect(() => { if (a) setParams(Object.fromEntries(a.params.map((p: any) => [p.name, p.default]))); }, [a?.id]);
  useEffect(() => { if (projects.data?.projects.length && !pid) setPid(projects.data.projects[0].id); }, [projects.data]);
  useEffect(() => { if (!a || portfolio || esol) return; const t = setTimeout(() => post(`/algorithms/${id}/build`, { params }).then((r) => { setBuilt(r); setBuildErr(null); }, setBuildErr), 300); return () => clearTimeout(t); }, [params, a?.id]);
  if (loading) return <div className="page"><SkeletonRows n={6} /></div>; if (error) return <div className="page"><ErrorNotice error={error} /></div>; if (!a) return <div className="page"><h1>Unknown algorithm</h1></div>;
  const run = async () => {
    setBusy(true);
    try { const r = await post(`/projects/${pid}/jobs`, { kind: "algorithm", algorithm_id: id, algorithm_params: portfolio ? (benchmark ? { benchmark: benchmark.text } : {}) : params,
      portfolio_data_path: portfolio && !benchmark ? savedBenchmark?.path : undefined, shots: esol ? 0 : portfolio ? 4096 : 2048, seed: esol || portfolio ? 42 : undefined, backend: "statevector", experiment_name: `${a.name}` });
      if (portfolio || esol) {
        nav(`/app/projects/${pid}/jobs/${r.job.id}`);
        return;
      }
      setJob(r.job); toast("info", a.variational ? "Optimisation submitted — this can take several seconds" : "Simulation submitted");
      const poll = async () => { const j = (await get(`/jobs/${r.job.id}`)).job; setJob(j); if (!["succeeded", "failed", "cancelled", "timed_out"].includes(j.status)) setTimeout(poll, 600); }; poll();
    } catch (e: any) { toast("err", e.message); } finally { setBusy(false); }
  };
  return <div className="page">
    <div className="page-head"><div><div className="meta"><Link to="/app/algorithms">Algorithm library</Link> / {a.category}</div><h1 style={{ marginTop: 4 }}>{a.name}</h1><p>{a.summary}</p></div>
      <div className="row"><Badge tone="warn">{a.scope}</Badge></div></div>
    <div className="grid" style={{ gridTemplateColumns: "minmax(0, 1.4fr) minmax(320px, 1fr)" }}>
      <div className="stack lg">
        <Panel title={<span className="row"><LuBookOpen size={14} />Background</span>}><div className="stack"><p style={{ lineHeight: 1.7 }}>{a.explanation}</p>{a.math.map((m: string, i: number) => <Tex key={i} src={m} />)}
          {a.limitations.length > 0 && <Notice tone="warn"><b>Limitations</b><ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>{a.limitations.map((l: string) => <li key={l}>{l}</li>)}</ul></Notice>}</div></Panel>
        {esol ? <Panel title="Benchmark design"><div className="stack">
          <p>Compare quantum-fidelity and classical RBF kernel ridge regression on measured water solubility. Training and test molecules belong to different families under the benchmark grouping.</p>
          <p className="meta">The run uses the six-qubit ideal simulator and exact state overlaps.</p>
        </div></Panel> : portfolio ? <Panel title="Benchmark design"><p>225-asset universe; the starting portfolio holds 30 equal-weight assets. The quantum shortlist encodes up to three candidate swaps in a 12-qubit circuit — it is not a 30-qubit simulation.</p>
          <p>The 12-qubit circuit, trade shortlist and classical comparison appear in the completed run.</p>
          {desktop ? <p className="meta">Download the file in your browser, then load it here. <code style={{ overflowWrap: "anywhere" }}>https://people.brunel.ac.uk/~mastjjb/jeb/orlib/files/port5.txt</code></p> :
            <a className="link" href="https://people.brunel.ac.uk/~mastjjb/jeb/orlib/files/port5.txt" target="_blank" rel="noreferrer">OR-Library port5.txt</a>}
        </Panel> : <Panel title={classical ? "Classical workflow (circuit preview is not the computation)" : "Circuit"} actions={built && <><Badge>{built.metrics.num_qubits} qubits</Badge><Badge>depth {built.metrics.depth}</Badge><Badge>{built.metrics.size} ops</Badge></>}>
          <ErrorNotice error={buildErr} />{built ? <div style={{ overflowX: "auto", maxHeight: 460 }}>{built.metrics.size <= 400 ? <CircuitView c={fromQsir(built.circuit)} /> :
            <Notice>{built.metrics.size} operations — too large to draw legibly here. Clone the algorithm to inspect it in the designer.</Notice>}</div> : <SkeletonRows />}</Panel>}
        {classical && <Notice>This algorithm executes its complete classical training or optimisation loop. The generated circuit is a compatibility preview; copying it does not reproduce the workflow. Use Run workflow below.</Notice>}
        {built && a.preview_only && !classical && <Notice>The generated source previews one circuit. Training, kernel fitting and optimisation are performed by the complete algorithm workflow, not by running this source alone.</Notice>}
        {built && !classical && <Panel title="Qiskit source (generated)"><div style={{ height: 300, display: "flex", border: "1px solid var(--border)", borderRadius: 6, overflow: "hidden" }}>
          <CodeEditor value={built.code.code} onChange={() => undefined} readOnly /></div></Panel>}
      </div>
      <div className="stack lg">
        {esol ? <Panel title="Molecule data"><div className="stack">
          <ErrorNotice error={projectFiles.error} />
          {hasEsolFiles && !projectFiles.loading ? <p>Using <code>data/esol.csv</code> and <code>data/molecules.json</code> in the selected project.</p> :
            <p>Import the ESOL project archive, then select that project below.</p>}
        </div></Panel> : portfolio ? <Panel title="Market data"><div className="stack">
          {savedBenchmark && !benchmark && <p>Using <code>data/port5.txt</code> from the selected project.</p>}
          <ErrorNotice error={projectFiles.error} />
          <Field label="OR-Library port5.txt" hint={savedBenchmark ? "Optional file override for this run." : "Save the benchmark as data/port5.txt in this project to reuse it."} htmlFor="nikkei225-file"><input id="nikkei225-file" className="input" type="file" accept=".txt,text/plain" disabled={reading || busy} onChange={async (e) => {
            const file = e.currentTarget.files?.[0];
            setBenchmark(null); setFileError("");
            if (!file) return;
            if (file.size > 500000) { setFileError("Choose an OR-Library file under 500 KB."); return; }
            setReading(true);
            try { setBenchmark({ name: file.name, text: await file.text() }); }
            catch { setFileError("The file could not be read."); }
            finally { setReading(false); }
          }} /></Field>
          {fileError && <Notice tone="err">{fileError}</Notice>}
          {benchmark && <p className="meta">{benchmark.name} selected. Q-Studio verifies the file when you submit.</p>}
          <p className="meta">Run settings are 4,096 shots, seed 42, and ideal Statevector.</p>
        </div></Panel> : <Panel title="Parameters"><div className="stack lg">{a.params.map((p: any) => <Field key={p.name} label={p.label} hint={p.min != null ? `${p.min} – ${p.max}` : p.kind === "bitstring" ? "binary string, bit 0 right-most" : undefined}>
          {p.kind === "choice" ? <select className="select" value={String(params[p.name])} onChange={(e) => setParams({ ...params, [p.name]: p.choices.find((c: any) => String(c) === e.target.value) })}>
            {p.choices.map((c: any) => <option key={String(c)} value={String(c)}>{String(c)}</option>)}</select> :
            <input className="input mono" value={params[p.name] ?? ""} type={["bitstring", "text"].includes(p.kind) ? "text" : "number"} step="any" onChange={(e) => setParams({ ...params, [p.name]: ["bitstring", "text"].includes(p.kind) ? e.target.value : Number(e.target.value) })} />}</Field>)}</div></Panel>}
        <Panel title="Run"><div className="stack lg">
          <Field label="Project for results"><select className="select" value={pid} onChange={(e) => setPid(e.target.value)}>{projects.data?.projects.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
          {!projects.data?.projects.length && <Notice>Create or clone a project to store results.</Notice>}
          <div className="row"><Button variant="primary" icon={<LuPlay size={14} />} loading={busy} disabled={!pid || (esol ? !hasEsolFiles || projectFiles.loading : portfolio ? (!benchmark && (!savedBenchmark || projectFiles.loading)) || reading : !!buildErr)} onClick={run}>{esol ? "Run benchmark" : classical ? "Run workflow" : portfolio || a.variational ? "Run optimisation" : "Simulate"}</Button>
            {!portfolio && !esol && <Button icon={<LuCopy size={14} />} onClick={async () => { try { const r = await post(`/algorithms/${id}/clone`, { workspace_id: s.workspace!.id, params }); toast("ok", "Project created"); nav(`/app/projects/${r.project_id}`); } catch (e: any) { toast("err", e.message); } }}>Clone into new project</Button>}</div>
          {job && <div className="row"><StatusBadge status={job.status} />{job.status === "succeeded" && <Link className="link" to={`/app/projects/${job.project_id}/jobs/${job.id}`}>View results</Link>}
            {job.error_message && <span className="meta">{job.error_message}</span>}</div>}</div></Panel>
      </div></div></div>;
}
