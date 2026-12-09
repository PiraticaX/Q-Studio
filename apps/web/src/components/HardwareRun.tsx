// Hardware submission dialog: connection → backend → shots → preflight (estimate, budgets,
// snapshot freshness) → explicit confirmation. Q-Studio never submits hardware jobs without it.
import React, { useEffect, useState } from "react";
import { LuRefreshCw } from "react-icons/lu";
import { get, post, fmtDate } from "../lib/api";
import { useNavigate } from "../lib/router";
import { useSession } from "../lib/session";
import { Badge, Button, Empty, ErrorNotice, Field, Modal, Notice, Spinner, useAsync } from "./ui";

export function HardwareRunModal({ projectId, qsir, name, onClose }: { projectId: string; qsir: any; name: string; onClose: () => void }) {
  const s = useSession(); const nav = useNavigate();
  const conns = useAsync(() => s.workspace ? get(`/workspaces/${s.workspace.id}/provider-connections`) : Promise.resolve({ connections: [] }), [s.workspace?.id]);
  const [connId, setConnId] = useState(""); const [backend, setBackend] = useState(""); const [shots, setShots] = useState(1000);
  const [backends, setBackends] = useState<any>(null); const [busy, setBusy] = useState(false); const [err, setErr] = useState<any>(null);
  const [pre, setPre] = useState<any>(null); const [ack, setAck] = useState(false); const [refreshing, setRefreshing] = useState(false);
  const usable = (conns.data?.connections || []).filter((c: any) => c.provider_id !== "qstudio_local");
  const conn = usable.find((c: any) => c.id === connId);
  const hasMeasure = (qsir?.operations || []).some((o: any) => o.gate === "measure");

  useEffect(() => { if (!connId && usable.length) setConnId(usable[0].id); }, [usable.length]);
  useEffect(() => { setBackends(null); setBackend(""); if (connId) get(`/provider-connections/${connId}/backends`).then(setBackends, setErr); }, [connId]);
  useEffect(() => {
    setPre(null); setAck(false);
    if (!conn || !backend || shots < 1) return;
    const t = setTimeout(() => post(`/projects/${projectId}/hardware/estimate`, { provider_id: conn.provider_id, backend, shots, credential_id: conn.id }).then(setPre, setErr), 250);
    return () => clearTimeout(t);
  }, [connId, backend, shots]);

  const refresh = async () => { setRefreshing(true); setErr(null); try { await post(`/provider-connections/${connId}/backends/refresh`); setBackends(await get(`/provider-connections/${connId}/backends`)); } catch (e) { setErr(e); } finally { setRefreshing(false); } };
  const submit = async () => {
    setBusy(true); setErr(null);
    try { const r = await post(`/projects/${projectId}/jobs`, { kind: "circuit", qsir, provider_id: conn.provider_id, backend, shots, credential_id: conn.id, confirm_hardware: true, experiment_name: `Hardware · ${name}` });
      nav(`/app/projects/${projectId}/jobs/${r.job.id}`); }
    catch (e) { setErr(e); } finally { setBusy(false); }
  };
  const blocked = pre && !pre.budget.allowed;

  return <Modal wide title="Run on hardware" onClose={onClose} footer={<><Button onClick={onClose}>Cancel</Button>
    <Button variant="primary" loading={busy} disabled={!pre || !ack || blocked || !pre.can_submit || !hasMeasure} onClick={submit}>Submit to provider</Button></>}>
    <div className="stack lg">
      {!hasMeasure && <Notice tone="warn">Hardware returns measurement outcomes only. Add measurements to this circuit first.</Notice>}
      {conns.loading ? <Spinner /> : !usable.length ? <Empty title="No provider connection">Connect IBM Quantum or Amazon Braket in Hardware & providers, then return here.</Empty> : <>
        <div className="grid c2">
          <Field label="Provider connection"><select className="input" value={connId} onChange={(e) => setConnId(e.target.value)}>
            {usable.map((c: any) => <option key={c.id} value={c.id}>{c.label} · {c.provider_id}{c.status !== "valid" ? ` (${c.status})` : ""}</option>)}</select></Field>
          <Field label="Shots"><input className="input mono" type="number" min={1} value={shots} onChange={(e) => setShots(Math.max(0, Number(e.target.value) || 0))} /></Field></div>
        <Field label="Backend" hint={backends?.retrieved_at ? `Device list from ${fmtDate(backends.retrieved_at)}${backends.stale ? " — stale" : ""}` : "No device list stored yet"}>
          <div className="row"><select className="input" value={backend} onChange={(e) => setBackend(e.target.value)} style={{ flex: 1 }}>
            <option value="">Select a backend…</option>
            {(backends?.backends || []).map((b: any) => <option key={b.id} value={b.id}>{b.name}{b.simulator ? " (provider simulator)" : ""}{b.status ? ` · ${b.status}` : ""}{b.num_qubits ? ` · ${b.num_qubits} qubits` : ""}</option>)}</select>
            <Button icon={<LuRefreshCw size={13} />} loading={refreshing} onClick={refresh}>Refresh</Button></div></Field>
      </>}
      {pre && <div className="stack">
        <table className="table"><tbody>
          <tr><td>Adapter</td><td>{pre.provider.name} <Badge tone="info">{pre.provider.support}</Badge>{!pre.provider.verified_live && <span className="meta"> · not yet verified against a live account</span>}</td></tr>
          <tr><td>Cost estimate</td><td>{pre.estimate.amount != null ? <><b>{pre.estimate.amount} {pre.estimate.currency}</b> <span className="meta">({pre.estimate.basis.replace("_", " ")})</span></> :
            <span className="meta">No estimate available. {pre.estimate.details?.reason} {pre.estimate.details?.next_action}</span>}</td></tr>
          <tr><td>Backend snapshot</td><td className="meta">{pre.backend_snapshot ? `${fmtDate(pre.backend_snapshot.retrieved_at)}${pre.backend_snapshot.stale ? " (stale — refresh before relying on it)" : ""}` : "none stored"}</td></tr>
          <tr><td>Calibration snapshot</td><td className="meta">{pre.calibration_snapshot ? fmtDate(pre.calibration_snapshot.retrieved_at) : "none stored (optional)"}</td></tr></tbody></table>
        {pre.budget.budgets.map((b: any) => <Notice key={b.id} tone={b.problem ? (b.hard_limit ? "err" : "warn") : "ok"}>
          <b>{b.name}</b> ({b.scope}, {b.period.replace("_", " ")}): committed {b.committed_estimate}{b.after_submission ? ` → ${b.after_submission}` : ""} of {b.limit} {b.currency}{b.problem ? ` — ${b.problem.message}` : ""}</Notice>)}
        <div className="meta">{pre.estimate.disclaimer}</div>
        {!pre.can_submit && <Notice tone="warn">Your role cannot submit hardware jobs.</Notice>}
        <label className="row" style={{ alignItems: "flex-start" }}><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} disabled={blocked} />
          <span>I understand this job runs under my provider account, may incur provider charges, and will not be retried automatically.</span></label>
      </div>}
      <ErrorNotice error={err} />
    </div></Modal>;
}
