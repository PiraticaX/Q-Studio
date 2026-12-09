// Visualisation studio for one execution: outcomes, circuit, Bloch / Q-sphere / statevector /
// density matrix, entanglement metrics, optimisation curves, logs and provenance.
import React, { useEffect, useState } from "react";
import { LuDownload, LuRotateCcw, LuSquare, LuDatabase, LuFileText } from "react-icons/lu";
import { download, get, post, fmtDate } from "../../lib/api";
import { Link, useNavigate } from "../../lib/router";
import { Badge, Button, Confirm, Empty, ErrorNotice, FidelityBadge, Notice, Panel, SkeletonRows, Spinner, StatusBadge, Tabs, useAsync, useInterval, useToast } from "../../components/ui";
import { BlochSphere, DensityView, Histogram, QSphere, StatevectorTable } from "../../viz/quantum";
import { BarChart, LineChart, Heatmap } from "../../viz/charts";
import { CircuitView } from "../../circuit/CircuitView";
import { KnowledgeButton } from "../../components/KnowledgePanel";
import { fromQsir } from "../../circuit/model";

const TERMINAL = ["succeeded", "failed", "cancelled", "timed_out", "unknown"];
const RESULT_STATE: Record<string, string> = { none: "not applicable", pending: "pending", collected: "collected", retrieval_failed: "failed — retry available" };
const EVENT_LABEL: Record<string, string> = {
  backend_selected: "backend selected", estimate_created: "estimate", budget_checked: "budget checked", budget_rejected: "budget rejected",
  provider_submitted: "accepted by provider", submission_rejected: "submission rejected", submission_unknown: "submission outcome unknown",
  provider_progress: "provider status", result_collection_started: "collecting results", result_collected: "results collected",
  result_retrieval_failed: "result retrieval failed", collection_retry_requested: "retrieval retry requested", cancel_requested: "cancel requested",
  cancel_failed: "cancel failed",
};

export function JobResults({ projectId, jobId }: { projectId: string; jobId: string }) {
  const toast = useToast(); const nav = useNavigate();
  const job = useAsync(() => get(`/jobs/${jobId}`), [jobId]);
  const [res, setRes] = useState<any>(null); const [resErr, setResErr] = useState<any>(null);
  const [tab, setTab] = useState("overview"); const [confirmRerun, setConfirmRerun] = useState(false); const [retrying, setRetrying] = useState(false);
  const done = job.data && TERMINAL.includes(job.data.job.status);
  useInterval(() => job.reload(), job.data && !done ? 800 : null);
  useEffect(() => { if (job.data?.job.status === "succeeded" && !res) get(`/jobs/${jobId}/result`).then((r) => setRes(r.result), setResErr); }, [job.data?.job.status]);
  const logs = useAsync(() => get(`/jobs/${jobId}/logs`), [jobId, done]);
  if (job.loading && !job.data) return <div className="page"><SkeletonRows n={6} /></div>;
  if (job.error) return <div className="page"><ErrorNotice error={job.error} /></div>;
  const j = job.data.job; const r = res?.result; const variational = res?.variational;
  const hw = !!j.hardware;
  const rerun = async (confirm_hardware = false) => { const x = await post(`/jobs/${jobId}/rerun`, { confirm_hardware }); nav(`/app/projects/${projectId}/jobs/${x.job.id}`); };
  const retryCollection = async () => { setRetrying(true); try { await post(`/jobs/${jobId}/collect`); toast("ok", "Result retrieval requested"); job.reload(); } catch (e: any) { toast("err", e.message); } finally { setRetrying(false); } };
  const exp = async (format: string) => { try { await download(`/jobs/${jobId}/export`, { format }); } catch (e: any) { toast("err", e.message); } };
  const tabs: { id: string; label: string }[] = [{ id: "overview", label: "Overview" }];
  if (res?.circuit) tabs.push({ id: "circuit", label: "Circuit" });
  if (r?.state_available && r?.qubit_states?.length) tabs.push({ id: "bloch", label: "Bloch sphere" });
  if (r?.qsphere) tabs.push({ id: "qsphere", label: "Q-sphere" });
  if (r?.statevector) tabs.push({ id: "statevector", label: "Statevector" });
  if (r?.density_matrix) tabs.push({ id: "density", label: "Density matrix" });
  if (r?.entanglement && r.num_qubits >= 2 && r.state_available) tabs.push({ id: "entanglement", label: "Entanglement" });
  if (variational) tabs.push({ id: "optimisation", label: variational.dataset ? "Training" : "Optimisation" });
  tabs.push({ id: "logs", label: "Logs" }, { id: "provenance", label: "Provenance" });

  return <div className="page">
    <div className="page-head"><div>
      <div className="row meta"><Link to={`/app/projects/${projectId}/runs`}>{j.project.name}</Link><span>/</span><span>Runs</span></div>
      <h1 className="row" style={{ marginTop: 4 }}>Run <span className="mono" style={{ fontSize: 18 }}>{j.id.slice(0, 8)}</span><StatusBadge status={j.status} />{hw && <Badge tone="accent">hardware</Badge>}</h1>
      <p>{j.kind}{j.framework ? ` · ${j.framework}` : ""} · {j.provider_id === "qstudio_local" ? "Q-Studio simulator" : j.provider_id} / {j.backend} · {j.shots} shots · submitted {fmtDate(j.created_at)}
        {j.experiment && <> · experiment <b>{j.experiment.name}</b></>}</p></div>
      <div className="row wrap">
        {!done && <Button variant="danger" icon={<LuSquare size={13} />} onClick={() => post(`/jobs/${jobId}/cancel`).then(job.reload, (e) => toast("err", e.message))}>Cancel</Button>}
        {done && <Button icon={<LuRotateCcw size={14} />} onClick={async () => { if (hw) { setConfirmRerun(true); return; } try { await rerun(); } catch (e: any) { toast("err", e.message); } }}>Rerun</Button>}
        {j.status === "succeeded" && <>
          <Button icon={<LuDatabase size={14} />} onClick={async () => { try { await post(`/projects/${projectId}/datasets/from-job`, { job_id: jobId }); toast("ok", "Saved as dataset"); } catch (e: any) { toast("err", e.message); } }}>Save as dataset</Button>
          <ExportButtons r={r} exp={exp} /></>}
        <Button icon={<LuFileText size={14} />} onClick={() => exp("logs")}>Logs</Button>
        <KnowledgeButton kind={j.status === "succeeded" ? ["result", "job"] : ["job"]} context={{ job_id: j.id }} /></div></div>

    {!done && <Panel><Spinner label={hw ? `Job ${j.status}${j.raw_status ? ` · provider reports ${j.raw_status}` : ""}… status is checked periodically; you can leave this page` : `Job ${j.status}… live status updates every second`} /></Panel>}
    {j.result_state === "retrieval_failed" && j.status === "unknown" && <div style={{ marginBottom: 12 }}><Notice tone="warn"><div className="stack">
      <div><b>Results not retrieved.</b> The provider reports <span className="mono">{j.raw_status || "completion"}</span> for job <span className="mono">{j.provider_job_id}</span>, but Q-Studio could not retrieve and validate the results. The job is not marked successful.</div>
      <div className="meta">Retrying only re-reads results from the provider. The circuit is not resubmitted, so no new provider charges are created.</div>
      {j.can_retry_collection ? <div><Button variant="primary" loading={retrying} onClick={retryCollection}>Retry result retrieval</Button></div> : <div className="meta">Your role cannot retry hardware result retrieval; ask a researcher or admin.</div>}</div></Notice></div>}
    {j.status !== "succeeded" && done && <Notice tone={j.status === "cancelled" ? "warn" : "err"}><b>{j.status.replace("_", " ")}</b>{j.error_code ? ` (${j.error_code})` : ""}: {j.error_message}
      {j.conversion?.unsupported?.length > 0 && <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>{j.conversion.unsupported.map((u: any, i: number) => <li key={i}>line {u.line}: {u.construct} — {u.reason}</li>)}</ul>}</Notice>}
    <ErrorNotice error={resErr} />
    {done && <div className="stack lg" style={{ marginTop: 16 }}>
      <Tabs value={tab} onChange={setTab} tabs={tabs} />
      {tab === "overview" && <Overview j={j} res={res} />}
      {tab === "circuit" && res?.circuit && <Panel title={res.circuit.name}><div style={{ overflowX: "auto" }}><CircuitView c={fromQsir(res.circuit)} exportName={`circuit-${j.id.slice(0, 8)}`} /></div></Panel>}
      {tab === "bloch" && <Panel><BlochSphere states={r.qubit_states} />{r.dynamic_circuit && <Notice>Dynamic circuit — no single final state.</Notice>}</Panel>}
      {tab === "qsphere" && <Panel><QSphere data={r.qsphere} n={r.num_qubits} /></Panel>}
      {tab === "statevector" && <Panel title="Statevector explorer"><StatevectorTable sv={r.statevector} n={r.num_qubits} /></Panel>}
      {tab === "density" && <Panel title="Density matrix">{r.method === "statevector" && <div style={{ marginBottom: 8 }}><Notice>Pure-state simulation: ρ = |ψ⟩⟨ψ|.</Notice></div>}<DensityView rho={r.density_matrix} diagnostics={r.density_diagnostics} n={r.num_qubits} /></Panel>}
      {tab === "entanglement" && <Entanglement r={r} />}
      {tab === "optimisation" && <Optimisation v={variational} />}
      {tab === "logs" && <Panel title="Execution log"><div className="console" style={{ maxHeight: 520, borderRadius: 6 }}>{logs.data?.logs.length ? logs.data.logs.map((l: any) => <div key={l.id} className={l.stream}>{l.line}</div>) : <span className="system">No log output.</span>}</div></Panel>}
      {tab === "provenance" && <Provenance j={j} res={res} />}
    </div>}
    {confirmRerun && <Confirm title="Re-run on hardware" confirmLabel="Submit to provider" onClose={() => setConfirmRerun(false)}
      message={<div className="stack"><p>This submits a <b>new</b> job to <b>{j.provider_id}</b> / <span className="mono">{j.backend}</span> with {j.shots} shots. Your provider may charge your account for it.</p>
        {j.estimate && <p className="meta">Previous estimate: {j.estimate.amount != null ? `${j.estimate.amount} ${j.estimate.currency}` : "not available"}. Budgets are checked again on submission.</p>}</div>}
      onConfirm={() => rerun(true)} />}
  </div>;
}

function ExportButtons({ r, exp }: { r: any; exp: (f: string) => void }) {
  const [open, setOpen] = useState(false);
  return <div style={{ position: "relative" }}><Button icon={<LuDownload size={14} />} onClick={() => setOpen(!open)}>Export</Button>
    {open && <div className="menu" style={{ right: 0, top: 40 }} onMouseLeave={() => setOpen(false)}>
      <button onClick={() => exp("json")}>Full result (JSON)</button>
      {r?.counts && <button onClick={() => exp("csv")}>Counts (CSV)</button>}
      {r?.statevector && <button onClick={() => exp("statevector_csv")}>Statevector (CSV)</button>}
      <button onClick={() => exp("pdf")}>Scientific report (PDF)</button></div>}</div>;
}

function Overview({ j, res }: { j: any; res: any }) {
  const r = res?.result;
  if (res?.native) return <Panel title="Native execution"><Notice>The program ran natively in the sandbox. Its output is in the Logs tab. Q-Studio does not infer circuits or states from arbitrary native programs.</Notice></Panel>;
  if (!r && !res?.variational) return <Empty title="No result payload" />;
  return <div className="grid" style={{ gridTemplateColumns: "minmax(0, 2fr) minmax(280px, 1fr)" }}>
    <div className="stack lg">
      {r && <Panel title="Measurement outcomes"><Histogram counts={r.counts} probabilities={r.probabilities || r.provider_probabilities} probabilitySource={r.provider_probabilities ? "provider" : "simulator"} /></Panel>}
      {res?.analysis && <Panel title="Algorithm analysis"><Analysis a={res.analysis} /></Panel>}
      {r?.observables && <Panel title="Expectation values"><table className="table"><thead><tr><th>Observable</th><th>Kind</th><th className="num">Value</th><th>Source line</th></tr></thead>
        <tbody>{r.observables.map((o: any, i: number) => <tr key={i}><td className="mono">{o.observable}</td><td>{o.kind}</td><td className="num">{o.value != null ? o.value.toFixed(8) : "—"}</td><td className="num">{o.line ?? ""}</td></tr>)}</tbody></table>
        <div className="meta">Exact values from the simulator state (not estimated from shots).</div></Panel>}
      {!r && res?.variational && <Panel title="Variational result"><Analysis a={Object.fromEntries(Object.entries(res.variational).filter(([k]) => !["history", "circuit", "dataset", "counts", "hamiltonian", "weights"].includes(k)))} /></Panel>}
    </div>
    <div className="stack lg">
      {r && r.schema === "qstudio.result/1" && <HardwareSummary j={j} r={r} />}
      {r && r.schema !== "qstudio.result/1" && <Panel title="Run summary"><table className="table"><tbody>
        <tr><td>Method</td><td>{r.method}</td></tr><tr><td>Qubits / clbits</td><td className="num">{r.num_qubits} / {r.num_clbits}</td></tr>
        <tr><td>Shots</td><td className="num">{r.shots}</td></tr><tr><td>Seed</td><td className="num">{r.seed}</td></tr>
        <tr><td>Depth</td><td className="num">{r.metrics.depth}</td></tr><tr><td>Operations</td><td className="num">{r.metrics.size}</td></tr>
        <tr><td>Two-qubit gates</td><td className="num">{r.metrics.two_qubit_gates}</td></tr><tr><td>Simulation time</td><td className="num">{r.runtime_ms.toFixed(2)} ms</td></tr>
        <tr><td>Noise</td><td>{r.noise ? <Badge tone="info">synthetic</Badge> : "ideal"}</td></tr>
        <tr><td>State views</td><td>{r.state_available ? <Badge tone="ok">available</Badge> : <Badge>unavailable</Badge>}</td></tr></tbody></table>
        <div className="meta" style={{ marginTop: 8 }}>{r.state_note}</div></Panel>}
      {res?.conversion && <Panel title="Code → circuit conversion"><div className="stack"><div className="row"><FidelityBadge fidelity={res.conversion.fidelity} /><Badge>{res.conversion.framework}</Badge></div>
        {res.conversion.assumptions.map((a: string, i: number) => <div key={i} className="meta">• {a}</div>)}
        {res.conversion.unsupported.map((u: any, i: number) => <div key={i} className="notice warn">line {u.line}: {u.construct}</div>)}</div></Panel>}
      {r?.warnings?.length > 0 && <Panel title="Warnings">{r.warnings.map((w: any, i: number) => <div key={i} className="meta">• {w.message}</div>)}</Panel>}
    </div></div>;
}

function HardwareSummary({ j, r }: { j: any; r: any }) {
  return <Panel title="Provider result"><table className="table"><tbody>
    <tr><td>Executed on</td><td>{r.source === "hardware" ? <Badge tone="accent">quantum hardware</Badge> : <Badge tone="info">provider simulator</Badge>}</td></tr>
    <tr><td>Provider / backend</td><td className="mono meta">{r.provider_id} / {r.backend}</td></tr>
    <tr><td>Provider job</td><td className="mono meta">{r.provider_job_id}</td></tr>
    <tr><td>Provider status</td><td className="mono">{r.raw_status}</td></tr>
    <tr><td>Shots requested / observed</td><td className="num">{r.shots} / {r.shots_observed ?? "—"}</td></tr>
    <tr><td>Classical bits</td><td className="num">{r.num_clbits ?? "—"}</td></tr>
    <tr><td>Retrieved</td><td className="meta">{fmtDate(r.retrieved_at)}</td></tr>
    <tr><td>State views</td><td><Badge>not available on hardware</Badge></td></tr></tbody></table>
    <div className="meta" style={{ marginTop: 8 }}>Bit order: {r.bit_order}. Mapping: {r.mapping}. Hardware returns measurement outcomes only; Q-Studio does not derive statevectors or Bloch vectors from counts.</div>
    {j.estimate && <div className="meta" style={{ marginTop: 8 }}>Cost estimate: {j.estimate.amount != null ? `${j.estimate.amount} ${j.estimate.currency} (${j.estimate.basis.replace("_", " ")})` : "not available"}. Your provider bills you directly.</div>}</Panel>;
}

function Analysis({ a }: { a: any }) {
  if (a.rows) return <div className="stack"><div className="row"><b>Factors found:</b>{a.factors.length ? a.factors.map((f: number) => <Badge key={f} tone="accent">{f}</Badge>) : <Badge>none</Badge>}</div>
    <table className="table"><thead><tr><th>Measured</th><th className="num">Count</th><th className="num">Phase</th><th>Fraction</th><th className="num">Order r</th><th>Factors</th></tr></thead>
      <tbody>{a.rows.map((row: any) => <tr key={row.measured}><td className="mono">{row.measured}</td><td className="num">{row.count}</td><td className="num">{row.phase.toFixed(4)}</td><td className="mono">{row.fraction}</td><td className="num">{row.order_guess}</td><td>{row.factors.join(", ") || "—"}</td></tr>)}</tbody></table>
    <Notice>{a.note}</Notice></div>;
  return <table className="table"><tbody>{Object.entries(a).map(([k, v]) => <tr key={k}><td>{k.replace(/_/g, " ")}</td>
    <td className="num">{typeof v === "number" ? Number(v).toPrecision(8) : typeof v === "object" ? JSON.stringify(v) : String(v)}</td></tr>)}</tbody></table>;
}

function Entanglement({ r }: { r: any }) {
  const e = r.entanglement; const n = r.num_qubits;
  const mi = e.mutual_information ? Array.from({ length: n }, (_, a) => Array.from({ length: n }, (_, b) => a === b ? 0 : (e.mutual_information.find((m: any) => (m.pair[0] === a && m.pair[1] === b) || (m.pair[0] === b && m.pair[1] === a))?.mutual_information_bits || 0))) : null;
  return <div className="grid c2">
    <Panel title="Bipartite measures"><div className="stack">
      <div className="row"><Badge tone={e.global_state_pure ? "ok" : "info"}>{e.global_state_pure ? "pure global state" : "mixed global state"}</Badge></div>
      {e.single_qubit_entanglement_entropy ? <BarChart title="Entanglement entropy S(q | rest)" yLabel="bits" yMax={1} name="entanglement-entropy"
        data={e.single_qubit_entanglement_entropy.map((x: any) => ({ label: x.partition.split(" ")[0], value: x.entropy_bits }))} /> : null}
      <div className="meta">{e.entropy_note}</div>
      {e.concurrence !== undefined && <table className="table"><tbody><tr><td>Concurrence (Wootters)</td><td className="num">{e.concurrence.toFixed(6)}</td></tr>
        <tr><td>Negativity</td><td className="num">{e.negativity.toFixed(6)}</td></tr><tr><td>PPT minimum eigenvalue</td><td className="num">{e.ppt_min_eigenvalue.toFixed(6)}</td></tr>
        <tr><td>PPT criterion</td><td>{e.ppt_entangled ? <Badge tone="accent">entangled (NPT)</Badge> : <Badge>separable (PPT, exact for 2 qubits)</Badge>}</td></tr></tbody></table>}
    </div></Panel>
    {mi && <Panel title="Mutual information I(A:B)"><Heatmap matrix={mi} rowLabels={mi.map((_, i) => `q${i}`)} colLabels={mi.map((_, i) => `q${i}`)} cell={n <= 4 ? 44 : 30} name="mutual-information" />
      <div className="meta">Mutual information measures total (classical + quantum) correlations; it is not by itself an entanglement measure.</div></Panel>}
  </div>;
}

function Optimisation({ v }: { v: any }) {
  if (v.dataset) {
    const h = v.history;
    return <div className="stack lg"><div className="grid c2">
      <Panel><LineChart title="Training loss (MSE)" xLabel="Epoch" yLabel="Loss" series={[{ name: "loss", primary: true, points: h.map((x: any) => ({ x: x.epoch, y: x.loss })) }]} /></Panel>
      <Panel><LineChart title="Accuracy" xLabel="Epoch" yLabel="Accuracy" series={[{ name: "train", points: h.map((x: any) => ({ x: x.epoch, y: x.train_accuracy })) }, { name: "test", primary: true, points: h.map((x: any) => ({ x: x.epoch, y: x.test_accuracy })) }]} /></Panel></div>
      <div className="grid c2"><Panel><LineChart title="Dataset" scatter xLabel="x₀" yLabel="x₁" series={[
        { name: "class +1 (train)", points: v.dataset.points.filter((p: any) => p.y === 1 && p.split === "train").map((p: any) => ({ x: p.x[0], y: p.x[1] })) },
        { name: "class −1 (train)", points: v.dataset.points.filter((p: any) => p.y === -1 && p.split === "train").map((p: any) => ({ x: p.x[0], y: p.x[1] })) },
        { name: "test", primary: true, points: v.dataset.points.filter((p: any) => p.split === "test").map((p: any) => ({ x: p.x[0], y: p.x[1] })) }]} /></Panel>
        <Panel title="Test confusion matrix"><Heatmap matrix={[[v.confusion_matrix_test.tp, v.confusion_matrix_test.fn], [v.confusion_matrix_test.fp, v.confusion_matrix_test.tn]]} rowLabels={["actual +1", "actual −1"]} colLabels={["pred +1", "pred −1"]} format="d" cell={60} />
          <div className="meta">{v.note} Gradient: {v.gradient_method}; optimiser: {v.optimizer}.</div></Panel></div></div>;
  }
  const key = v.history[0]?.energy !== undefined ? "energy" : "expected_cut";
  return <div className="stack lg"><Panel><LineChart title="Optimiser convergence" xLabel="Objective evaluation" yLabel={key === "energy" ? "Energy (Hartree)" : "Expected cut"}
    series={[{ name: key, primary: true, points: v.history.map((x: any) => ({ x: x.iteration, y: x[key] })) }]}
    refLine={key === "energy" ? { y: v.exact_ground_energy, label: `exact ${v.exact_ground_energy.toFixed(6)}` } : { y: v.max_cut, label: `max cut ${v.max_cut}` }} /></Panel>
    {v.note && <Notice>{v.note}</Notice>}
    {v.counts && <Panel title="Sampled cuts at optimal parameters"><Histogram counts={v.counts} /></Panel>}</div>;
}

function Provenance({ j, res }: { j: any; res: any }) {
  return <div className="grid c2">
    <Panel title="Reproducibility record"><table className="table"><tbody>
      <tr><td>Job ID</td><td className="mono">{j.id}</td></tr><tr><td>Source file</td><td className="mono">{j.source_file_path || "—"}</td></tr>
      <tr><td>Source hash</td><td className="mono meta">{j.source_hash || "—"}</td></tr><tr><td>Circuit hash</td><td className="mono meta">{j.circuit_hash || "—"}</td></tr>
      <tr><td>Seed</td><td className="num">{res?.result?.seed ?? j.seed ?? "—"}</td></tr><tr><td>Shots</td><td className="num">{j.shots}</td></tr>
      <tr><td>Configuration</td><td className="mono meta">{JSON.stringify(j.config)}</td></tr><tr><td>Parent run</td><td className="mono">{j.parent_job_id || "—"}</td></tr>
      <tr><td>Worker</td><td className="mono">{j.worker_id || "—"}</td></tr><tr><td>Attempts</td><td className="num">{j.attempts}</td></tr></tbody></table></Panel>
    <Panel title="Environment & isolation"><pre className="console" style={{ margin: 0, borderRadius: 6 }}>{JSON.stringify({ environment: j.environment, resources: j.resources }, null, 2)}</pre></Panel>
    {j.hardware && <Panel title="Provider execution"><table className="table"><tbody>
      <tr><td>Provider job</td><td className="mono meta">{j.provider_job_id || "not submitted"}</td></tr>
      <tr><td>Submitted to provider</td><td className="meta">{fmtDate(j.submitted_at)}</td></tr>
      <tr><td>Provider status</td><td className="mono">{j.raw_status || "—"}</td></tr>
      <tr><td>Result retrieval</td><td>{RESULT_STATE[j.result_state] || j.result_state}</td></tr>
      <tr><td>Estimate</td><td className="meta">{j.estimate ? (j.estimate.amount != null ? `${j.estimate.amount} ${j.estimate.currency} · ${j.estimate.basis.replace("_", " ")}` : "not available") : "—"}</td></tr></tbody></table>
      {j.collection_attempts?.length > 0 && <table className="table" style={{ marginTop: 8 }}><thead><tr><th className="num">Attempt</th><th>Trigger</th><th>Outcome</th><th>Detail</th></tr></thead>
        <tbody>{j.collection_attempts.map((a: any) => <tr key={a.attempt}><td className="num">{a.attempt}</td><td>{a.trigger_kind === "user_retry" ? "user retry" : "automatic"}</td>
          <td><Badge tone={a.outcome === "succeeded" ? "ok" : a.outcome === "failed" ? "err" : undefined}>{a.outcome.replace("_", " ")}</Badge></td><td className="meta">{a.error_message || fmtDate(a.finished_at)}</td></tr>)}</tbody></table>}</Panel>}
    <Panel title="Lifecycle events"><table className="table"><tbody>{j.events.map((e: any, i: number) => <tr key={i}><td className="meta">{fmtDate(e.ts)}</td><td>{EVENT_LABEL[e.event_type] || e.event_type}</td><td>{e.status ? <StatusBadge status={e.status} /> : null}</td><td className="meta">{e.raw_status ? <span className="mono">[{e.raw_status}] </span> : null}{e.message}</td></tr>)}</tbody></table></Panel>
  </div>;
}
