// Simulation lab (noise models, ideal-vs-noisy, parameter sweeps), visualisation index and run comparison.
import React, { useEffect, useMemo, useState } from "react";
import { LuPlay, LuGauge } from "react-icons/lu";
import { get, post, ago } from "../../lib/api";
import { Link, useNavigate, useSearch } from "../../lib/router";
import { useSession } from "../../lib/session";
import { Badge, Button, Empty, ErrorNotice, Field, Notice, Panel, Seg, SkeletonRows, StatusBadge, useAsync, useToast } from "../../components/ui";
import { BarChart, LineChart } from "../../viz/charts";
import { CircuitView } from "../../circuit/CircuitView";
import { fromQsir } from "../../circuit/model";

const CHANNELS: [string, string, number][] = [["depolarizing_1q", "1-qubit depolarising p", 0.2], ["depolarizing_2q", "2-qubit depolarising p", 0.3], ["bit_flip", "Bit flip p", 0.2],
  ["phase_flip", "Phase flip p", 0.2], ["amplitude_damping", "Amplitude damping γ", 0.3], ["phase_damping", "Phase damping λ", 0.3], ["readout_p01", "Readout P(1|0)", 0.2], ["readout_p10", "Readout P(0|1)", 0.2]];
const TERMINAL = ["succeeded", "failed", "cancelled", "timed_out", "unknown"];

async function waitAll(ids: string[], onTick?: (jobs: any[]) => void) {
  for (let k = 0; k < 600; k++) {
    const jobs = await Promise.all(ids.map((id) => get(`/jobs/${id}`).then((r) => r.job)));
    onTick?.(jobs);
    if (jobs.every((j) => TERMINAL.includes(j.status))) return jobs;
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error("Stopped waiting for results. Open the Experiment Registry to check the latest run status.");
}

export function SimulationLab() {
  const s = useSession(); const toast = useToast(); const nav = useNavigate();
  const projects = useAsync(() => s.workspace ? get("/projects", { workspace_id: s.workspace.id }) : Promise.resolve({ projects: [] }), [s.workspace?.id]);
  const [pid, setPid] = useState(""); const circuits = useAsync(() => pid ? get(`/projects/${pid}/circuits`) : Promise.resolve({ circuits: [] }), [pid]);
  const [cid, setCid] = useState(""); const circuit = circuits.data?.circuits.find((c: any) => c.id === cid);
  const [shots, setShots] = useState(2048); const [seed, setSeed] = useState("7"); const [noise, setNoise] = useState<Record<string, number>>({ depolarizing_2q: 0.02, readout_p01: 0.02, readout_p10: 0.03 });
  const [mode, setMode] = useState<"compare" | "sweep">("compare");
  const [sweep, setSweep] = useState({ symbol: "", from: 0, to: 3.14159, steps: 9, outcome: "" });
  const [jobs, setJobs] = useState<any[]>([]); const [sweepData, setSweepData] = useState<any[] | null>(null); const [busy, setBusy] = useState(false); const [err, setErr] = useState<any>(null);
  useEffect(() => { if (projects.data?.projects.length && !pid) setPid(projects.data.projects[0].id); }, [projects.data]);
  useEffect(() => { if (circuits.data?.circuits.length) setCid(circuits.data.circuits[0].id); else setCid(""); }, [circuits.data]);
  const symbols: string[] = circuit ? Array.from(new Set(circuit.qsir.operations.flatMap((o: any) => (o.params || []).filter((p: any) => typeof p === "string").flatMap((p: string) => p.match(/[A-Za-z_]\w*/g) || []).filter((x: string) => !["pi", "np"].includes(x))))) : [];

  const runCompare = async () => {
    setBusy(true); setErr(null); setSweepData(null);
    try {
      const base = { kind: "circuit", circuit_id: cid, shots, seed: seed ? Number(seed) : undefined, experiment_name: `Ideal vs noisy · ${circuit.name}` };
      const ideal = await post(`/projects/${pid}/jobs`, { ...base, backend: "statevector" });
      const noisy = await post(`/projects/${pid}/jobs`, { ...base, backend: "density_matrix", noise, experiment_id: ideal.job.experiment_id });
      const done = await waitAll([ideal.job.id, noisy.job.id], setJobs); setJobs(done);
      if (done.every((j) => j.status === "succeeded")) nav(`/app/compare?jobs=${ideal.job.id},${noisy.job.id}`); else toast("err", "One of the runs did not succeed");
    } catch (e) { setErr(e); } finally { setBusy(false); }
  };

  const runSweep = async () => {
    setBusy(true); setErr(null); setSweepData(null);
    try {
      const values = Array.from({ length: sweep.steps }, (_, i) => sweep.from + (sweep.to - sweep.from) * i / Math.max(1, sweep.steps - 1));
      let expId: string | undefined; const ids: string[] = [];
      for (const v of values) {
        const r = await post(`/projects/${pid}/jobs`, { kind: "circuit", circuit_id: cid, shots, seed: seed ? Number(seed) : undefined, backend: "statevector",
          parameter_bindings: { ...(circuit.qsir.parameters || {}), [sweep.symbol]: v }, experiment_id: expId, experiment_name: `Sweep ${sweep.symbol} · ${circuit.name}` });
        expId = r.job.experiment_id; ids.push(r.job.id);
      }
      const done = await waitAll(ids, setJobs); setJobs(done);
      const results = await Promise.all(done.map((j) => j.status === "succeeded" ? get(`/jobs/${j.id}/result`).then((r) => r.result.result) : null));
      setSweepData(values.map((v, i) => ({ v, r: results[i] })));
    } catch (e) { setErr(e); } finally { setBusy(false); }
  };

  const outcomes = useMemo(() => sweepData ? Array.from(new Set(sweepData.flatMap((d) => Object.keys(d.r?.probabilities || {})))).sort() : [], [sweepData]);
  const sel = sweep.outcome || outcomes[0];
  return <div className="page">
    <div className="page-head"><div><h1>Simulation lab</h1><p>Noise models, ideal-versus-noisy comparison and parameter sweeps on saved circuits.</p></div></div>
    <div className="grid" style={{ gridTemplateColumns: "340px 1fr" }}>
      <div className="stack lg">
        <Panel title="Circuit"><div className="stack lg">
          <Field label="Project"><select className="select" value={pid} onChange={(e) => setPid(e.target.value)}>{projects.data?.projects.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
          <Field label="Circuit"><select className="select" value={cid} onChange={(e) => setCid(e.target.value)}>{circuits.data?.circuits.map((c: any) => <option key={c.id} value={c.id}>{c.name} · {c.metrics.num_qubits}q</option>)}</select></Field>
          {!circuits.loading && !circuits.data?.circuits.length && <Notice>No circuits in this project. Create one in the designer or clone an algorithm.</Notice>}
          <div className="grid c2"><Field label="Shots"><input className="input mono" type="number" value={shots} onChange={(e) => setShots(Number(e.target.value))} /></Field>
            <Field label="Seed"><input className="input mono" value={seed} onChange={(e) => setSeed(e.target.value.replace(/\D/g, ""))} /></Field></div>
          <Seg value={mode} onChange={setMode} options={[{ id: "compare", label: "Ideal vs noisy" }, { id: "sweep", label: "Parameter sweep" }]} />
        </div></Panel>
        {mode === "compare" ? <Panel title="Noise model (synthetic)"><div className="stack">
          {CHANNELS.map(([k, label, max]) => <label key={k} className="field"><span className="row between label"><span>{label}</span><span className="mono">{(noise[k] || 0).toFixed(3)}</span></span>
            <input type="range" min={0} max={max} step={0.001} value={noise[k] || 0} onChange={(e) => setNoise({ ...noise, [k]: Number(e.target.value) })} style={{ accentColor: "var(--accent)" }} /></label>)}
          <div className="meta">Applied after every gate on each operand (density-matrix method, ≤ 12 qubits). Readout errors flip sampled bits. Labelled synthetic — not device-calibrated.</div>
          <Button variant="primary" icon={<LuPlay size={14} />} loading={busy} disabled={!cid} onClick={runCompare}>Run ideal and noisy</Button></div></Panel> :
          <Panel title="Sweep"><div className="stack">
            {!symbols.length ? <Notice>This circuit has no symbolic parameters. Use a symbol such as <code>theta</code> in a gate parameter in the designer.</Notice> : <>
              <Field label="Parameter"><select className="select" value={sweep.symbol} onChange={(e) => setSweep({ ...sweep, symbol: e.target.value })}><option value="">—</option>{symbols.map((x) => <option key={x}>{x}</option>)}</select></Field>
              <div className="grid c2"><Field label="From"><input className="input mono" type="number" step="any" value={sweep.from} onChange={(e) => setSweep({ ...sweep, from: Number(e.target.value) })} /></Field>
                <Field label="To"><input className="input mono" type="number" step="any" value={sweep.to} onChange={(e) => setSweep({ ...sweep, to: Number(e.target.value) })} /></Field></div>
              <Field label="Steps (≤ 25)"><input className="input mono" type="number" min={2} max={25} value={sweep.steps} onChange={(e) => setSweep({ ...sweep, steps: Math.max(2, Math.min(25, Number(e.target.value))) })} /></Field>
              <Button variant="primary" icon={<LuPlay size={14} />} loading={busy} disabled={!sweep.symbol || !cid} onClick={runSweep}>Run sweep ({sweep.steps} jobs)</Button></>}</div></Panel>}
        <ErrorNotice error={err} />
      </div>
      <div className="stack lg">
        {circuit && <Panel title={circuit.name}><div style={{ overflowX: "auto" }}><CircuitView c={fromQsir(circuit.qsir)} /></div></Panel>}
        {jobs.length > 0 && <Panel title="Submitted runs" flush><table className="table"><tbody>{jobs.map((j) => <tr key={j.id} className="clickable" onClick={() => nav(`/app/projects/${j.project_id}/jobs/${j.id}`)}>
          <td className="mono">{j.id.slice(0, 8)}</td><td><StatusBadge status={j.status} /></td><td>{j.backend}</td><td className="meta">{JSON.stringify(j.config?.parameter_bindings || {})}</td></tr>)}</tbody></table></Panel>}
        {sweepData && <Panel title="Sweep result" actions={<select className="select" style={{ width: 160, height: 30 }} value={sel} onChange={(e) => setSweep({ ...sweep, outcome: e.target.value })} aria-label="Outcome">{outcomes.map((o) => <option key={o}>{o}</option>)}</select>}>
          <LineChart title={`P(${sel}) vs ${sweep.symbol}`} xLabel={`${sweep.symbol} (rad)`} yLabel="Probability" name="parameter-sweep"
            series={[{ name: `exact P(${sel})`, primary: true, points: sweepData.filter((d) => d.r).map((d) => ({ x: d.v, y: d.r.probabilities?.[sel] || 0 })) },
              { name: `sampled frequency`, points: sweepData.filter((d) => d.r?.counts).map((d) => ({ x: d.v, y: (d.r.counts[sel] || 0) / d.r.shots })) }]} /></Panel>}
      </div></div></div>;
}

export function VisualisationIndex() {
  const s = useSession(); const nav = useNavigate();
  const { data, loading, error } = useAsync(() => s.workspace ? get("/dashboard", { workspace_id: s.workspace.id }) : Promise.resolve(null), [s.workspace?.id]);
  return <div className="page"><div className="page-head"><div><h1>Visualisation studio</h1><p>Open a completed run to explore Bloch spheres, the Q-sphere, statevectors, density matrices and entanglement metrics.</p></div></div>
    <ErrorNotice error={error} />
    <Panel title="Recent runs" flush>{loading ? <div style={{ padding: 16 }}><SkeletonRows /></div> : !data?.recent_jobs.length ? <Empty title="No runs yet">Run a program or circuit first.</Empty> :
      <table className="table"><tbody>{data.recent_jobs.map((j: any) => <tr key={j.id} className="clickable" onClick={() => nav(`/app/projects/${j.project_id}/jobs/${j.id}`)}>
        <td><StatusBadge status={j.status} /></td><td>{j.project_name}</td><td className="meta">{j.kind} · {j.backend}</td><td className="meta">{ago(j.created_at)}</td></tr>)}</tbody></table>}</Panel>
    <div style={{ height: 16 }} /><Notice>Hardware executions provide measurement statistics only. Q-Studio never reconstructs Bloch vectors or statevectors from hardware counts.</Notice>
  </div>;
}

export function Compare() {
  const q = useSearch(); const ids = (q.get("jobs") || "").split(",").filter(Boolean);
  const { data, error, loading } = useAsync(() => ids.length >= 2 ? get("/compare", { jobs: ids.join(",") }) : Promise.resolve(null), [q.get("jobs")]);
  if (ids.length < 2) return <div className="page"><div className="page-head"><div><h1>Benchmarks & comparison</h1><p>Compare runs side by side with matched axes and distribution distances.</p></div></div>
    <Panel><Empty icon={<LuGauge size={28} />} title="Select runs to compare">Open a project's Runs tab, tick two or more runs and choose Compare — or use the Simulation lab's ideal-vs-noisy mode.</Empty></Panel></div>;
  return <div className="page"><div className="page-head"><div><h1>Run comparison</h1><p>{ids.length} runs</p></div></div>
    <ErrorNotice error={error} />{loading ? <SkeletonRows n={6} /> : data && <div className="stack lg">
      <Panel title="Runs" flush><table className="table"><thead><tr><th>Run</th><th>Status</th><th>Execution</th><th>Backend</th><th>Noise</th><th className="num">Shots</th><th className="num">Seed</th><th className="num">Depth</th><th className="num">2q gates</th><th className="num">Runtime</th><th>Distribution</th></tr></thead>
        <tbody>{data.jobs.map((j: any) => <tr key={j.job_id}><td className="mono">{String(j.job_id).slice(0, 8)}</td><td><StatusBadge status={j.status} /></td>
          <td><Badge tone={j.run_class.startsWith("hardware") ? "accent" : j.run_class === "noisy_simulation" ? "info" : undefined}>{j.run_class_label}</Badge></td><td className="mono meta">{j.backend}</td><td>{j.noise ? <Badge tone="info">synthetic</Badge> : j.run_class.startsWith("hardware") ? "physical" : "ideal"}</td>
          <td className="num">{j.shots_observed != null && j.shots_observed !== j.shots ? `${j.shots_observed} / ${j.shots}` : j.shots}</td><td className="num">{j.seed ?? "—"}</td><td className="num">{j.metrics?.depth ?? "—"}</td><td className="num">{j.metrics?.two_qubit_gates ?? "—"}</td>
          <td className="num">{j.runtime_ms != null ? `${Number(j.runtime_ms).toFixed(1)} ms` : "—"}</td><td className="meta">{j.available ? j.distribution_source : "no stored result"}</td></tr>)}</tbody></table>
        {data.not_included?.length > 0 && <div className="meta" style={{ padding: "8px 12px" }}>Not in this comparison: {data.not_included.join(", ")}.</div>}</Panel>
      <Panel title="Distribution distances" flush><table className="table"><thead><tr><th>A</th><th>B</th><th className="num">Total variation distance</th><th className="num">Hellinger fidelity</th><th className="num">Hellinger distance</th><th>Validity</th></tr></thead>
        <tbody>{data.pairs.map((p: any, i: number) => <tr key={i}><td className="mono">{String(p.a).slice(0, 8)}</td><td className="mono">{String(p.b).slice(0, 8)}</td>
          <td className="num">{p.valid ? p.total_variation_distance.toFixed(5) : "—"}</td><td className="num">{p.valid ? p.hellinger_fidelity.toFixed(5) : "—"}</td><td className="num">{p.valid && p.hellinger_distance != null ? p.hellinger_distance.toFixed(5) : "—"}</td>
          <td>{p.valid ? <Badge tone="ok" title={p.sampling_note}>comparable</Badge> : <Badge tone="warn" title={p.reason}>not comparable</Badge>}{!p.valid && <div className="meta">{p.reason}</div>}</td></tr>)}</tbody></table>
        <div className="meta" style={{ padding: "8px 12px" }}>{data.methodology}</div></Panel>
      {data.jobs.length === 2 && <Panel title="Outcome distributions (matched axes)"><BarChart name="comparison" primaryLabel={`run ${String(data.jobs[0].job_id).slice(0, 8)}`} secondaryLabel={`run ${String(data.jobs[1].job_id).slice(0, 8)}`}
        data={Array.from(new Set([...Object.keys(data.jobs[0].distribution), ...Object.keys(data.jobs[1].distribution)])).sort().slice(0, 64).map((k) => ({ label: k, value: data.jobs[0].distribution[k] || 0, secondary: data.jobs[1].distribution[k] || 0 }))} yLabel="Probability" /></Panel>}
      {data.jobs.length > 2 && <Panel title="Outcome distributions"><LineChart name="comparison" xLabel="Outcome index" yLabel="Probability"
        series={data.jobs.map((j: any, i: number) => { const keys = Array.from(new Set<string>(data.jobs.flatMap((x: any) => Object.keys(x.distribution)))).sort();
          return { name: String(j.job_id).slice(0, 8), primary: i === 0, points: keys.map((k, xi) => ({ x: xi, y: j.distribution[k] || 0 })) }; })} /></Panel>}
    </div>}</div>;
}

export { Link };
