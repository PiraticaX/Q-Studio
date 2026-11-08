// Quantum algorithm library: catalogue, mathematical background (KaTeX), configurable parameters,
// circuit preview, generated code, simulation in a project and cloning into a new project.
import React, { useEffect, useState } from "react";
import katex from "katex";
import { LuPlay, LuCopy, LuBookOpen } from "react-icons/lu";
import { get, post } from "../../lib/api";
import { Link, useNavigate } from "../../lib/router";
import { useSession } from "../../lib/session";
import { Badge, Button, ErrorNotice, Field, Notice, Panel, SkeletonRows, StatusBadge, useAsync, useToast } from "../../components/ui";
import { CircuitView } from "../../circuit/CircuitView";
import { fromQsir } from "../../circuit/model";
import { CodeEditor } from "../../components/CodeEditor";

function Tex({ src }: { src: string }) {
  const html = katex.renderToString(src, { throwOnError: false, displayMode: true });
  return <div dangerouslySetInnerHTML={{ __html: html }} style={{ overflowX: "auto" }} />;
}

export function Algorithms() {
  const { data, error, loading } = useAsync(() => get("/algorithms"), []); const nav = useNavigate();
  const cats = data ? Array.from(new Set(data.algorithms.map((a: any) => a.category))) as string[] : [];
  return <div className="page"><div className="page-head"><div><h1>Algorithm library</h1><p>Working implementations with explanations, parameters, circuits and simulation. All are small-scale educational demonstrations.</p></div></div>
    <ErrorNotice error={error} />{loading ? <SkeletonRows n={6} /> : cats.map((c) => <section key={c} style={{ marginBottom: 28 }}>
      <h2 style={{ marginBottom: 12 }}>{c}</h2>
      <div className="grid c3">{data.algorithms.filter((a: any) => a.category === c).map((a: any) => <div key={a.id} className="card hover stack" role="link" tabIndex={0}
        onClick={() => nav(`/app/algorithms/${a.id}`)} onKeyDown={(e) => e.key === "Enter" && nav(`/app/algorithms/${a.id}`)}>
        <div className="row between"><b>{a.name}</b>{a.variational && <Badge tone="info">variational</Badge>}</div><p className="muted">{a.summary}</p></div>)}</div></section>)}</div>;
}

export function AlgorithmDetail({ id }: { id: string }) {
  const s = useSession(); const nav = useNavigate(); const toast = useToast();
  const { data, error, loading } = useAsync(() => get("/algorithms"), []);
  const a = data?.algorithms.find((x: any) => x.id === id);
  const [params, setParams] = useState<Record<string, any>>({}); const [built, setBuilt] = useState<any>(null); const [buildErr, setBuildErr] = useState<any>(null);
  const projects = useAsync(() => s.workspace ? get("/projects", { workspace_id: s.workspace.id }) : Promise.resolve({ projects: [] }), [s.workspace?.id]);
  const [pid, setPid] = useState(""); const [job, setJob] = useState<any>(null); const [busy, setBusy] = useState(false);
  useEffect(() => { if (a) setParams(Object.fromEntries(a.params.map((p: any) => [p.name, p.default]))); }, [a?.id]);
  useEffect(() => { if (projects.data?.projects.length && !pid) setPid(projects.data.projects[0].id); }, [projects.data]);
  useEffect(() => { if (!a) return; const t = setTimeout(() => post(`/algorithms/${id}/build`, { params }).then((r) => { setBuilt(r); setBuildErr(null); }, setBuildErr), 300); return () => clearTimeout(t); }, [params, a?.id]);
  if (loading) return <div className="page"><SkeletonRows n={6} /></div>; if (error) return <div className="page"><ErrorNotice error={error} /></div>; if (!a) return <div className="page"><h1>Unknown algorithm</h1></div>;
  const run = async () => {
    setBusy(true);
    try { const r = await post(`/projects/${pid}/jobs`, { kind: "algorithm", algorithm_id: id, algorithm_params: params, shots: 2048, backend: "statevector", experiment_name: `${a.name}` });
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
        <Panel title="Circuit" actions={built && <><Badge>{built.metrics.num_qubits} qubits</Badge><Badge>depth {built.metrics.depth}</Badge><Badge>{built.metrics.size} ops</Badge></>}>
          <ErrorNotice error={buildErr} />{built ? <div style={{ overflowX: "auto", maxHeight: 460 }}>{built.metrics.size <= 400 ? <CircuitView c={fromQsir(built.circuit)} /> :
            <Notice>{built.metrics.size} operations — too large to draw legibly here. Clone the algorithm to inspect it in the designer.</Notice>}</div> : <SkeletonRows />}</Panel>
        {built && <Panel title="Qiskit source (generated)"><div style={{ height: 300, display: "flex", border: "1px solid var(--border)", borderRadius: 6, overflow: "hidden" }}>
          <CodeEditor value={built.code.code} onChange={() => undefined} readOnly /></div></Panel>}
      </div>
      <div className="stack lg">
        <Panel title="Parameters"><div className="stack lg">{a.params.map((p: any) => <Field key={p.name} label={p.label} hint={p.min != null ? `${p.min} – ${p.max}` : p.kind === "bitstring" ? "binary string, bit 0 right-most" : undefined}>
          {p.kind === "choice" ? <select className="select" value={String(params[p.name])} onChange={(e) => setParams({ ...params, [p.name]: p.choices.find((c: any) => String(c) === e.target.value) })}>
            {p.choices.map((c: any) => <option key={String(c)} value={String(c)}>{String(c)}</option>)}</select> :
            <input className="input mono" value={params[p.name] ?? ""} type={p.kind === "bitstring" ? "text" : "number"} step="any" onChange={(e) => setParams({ ...params, [p.name]: p.kind === "bitstring" ? e.target.value : Number(e.target.value) })} />}</Field>)}</div></Panel>
        <Panel title="Run"><div className="stack lg">
          <Field label="Project for results"><select className="select" value={pid} onChange={(e) => setPid(e.target.value)}>{projects.data?.projects.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
          {!projects.data?.projects.length && <Notice>Create or clone a project to store results.</Notice>}
          <div className="row"><Button variant="primary" icon={<LuPlay size={14} />} loading={busy} disabled={!pid || !!buildErr} onClick={run}>{a.variational ? "Run optimisation" : "Simulate"}</Button>
            <Button icon={<LuCopy size={14} />} onClick={async () => { try { const r = await post(`/algorithms/${id}/clone`, { workspace_id: s.workspace!.id, params }); toast("ok", "Project created"); nav(`/app/projects/${r.project_id}`); } catch (e: any) { toast("err", e.message); } }}>Clone into new project</Button></div>
          {job && <div className="row"><StatusBadge status={job.status} />{job.status === "succeeded" && <Link className="link" to={`/app/projects/${job.project_id}/jobs/${job.id}`}>View results</Link>}
            {job.error_message && <span className="meta">{job.error_message}</span>}</div>}</div></Panel>
      </div></div></div>;
}
