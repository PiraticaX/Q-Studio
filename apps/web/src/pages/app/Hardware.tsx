// Hardware explorer: provider catalogue with capability labels, and provider connection management
// (credentials are encrypted server-side and never returned to the browser).
import React, { useState } from "react";
import { LuPlus, LuRefreshCw, LuTrash2, LuKey, LuExternalLink, LuActivity } from "react-icons/lu";
import { del, get, post, fmtDate } from "../../lib/api";
import { useSession } from "../../lib/session";
import { KnowledgeButton } from "../../components/KnowledgePanel";
import { Badge, Button, Confirm, Empty, ErrorNotice, Field, Modal, Notice, Panel, Seg, SkeletonRows, useAsync, useToast } from "../../components/ui";

const TONE: any = { native: "ok", adapter: "info", experimental: "warn", read_only: undefined, unsupported: undefined };
const yn = (v: any) => v === true ? "yes" : v === false ? "no" : "unknown";

export function Hardware() {
  const s = useSession(); const toast = useToast();
  const cat = useAsync(() => get("/providers"), []);
  const conns = useAsync(() => s.workspace ? get(`/workspaces/${s.workspace.id}/provider-connections`) : Promise.resolve({ connections: [] }), [s.workspace?.id]);
  const [adding, setAdding] = useState<any>(null); const [backends, setBackends] = useState<Record<string, any>>({}); const [revoke, setRevoke] = useState<any>(null);
  return <div className="page">
    <div className="page-head"><div><h1>Hardware & providers</h1><p>Capabilities are labelled exactly as implemented. Local simulation is never presented as hardware execution.</p></div>
      <KnowledgeButton kind="provider" context={{}} /></div>
    <Notice>Hardware submission requires your own provider account and credentials. Adapters marked <b>adapter</b> are implemented against the provider's published API but have not yet been verified against a live account; treat results accordingly.</Notice>
    <div style={{ height: 16 }} />
    <Panel title="Connections in this workspace" flush>{conns.loading ? <div style={{ padding: 16 }}><SkeletonRows /></div> : !conns.data.connections.length ?
      <Empty icon={<LuKey size={28} />} title="No provider connections">Add a connection for a provider that has an adapter.</Empty> :
      <table className="table"><thead><tr><th>Label</th><th>Provider</th><th>Status</th><th>Last validated</th><th>Non-secret fields</th><th /></tr></thead>
        <tbody>{conns.data.connections.map((c: any) => <React.Fragment key={c.id}><tr>
          <td>{c.label}</td><td>{c.provider_id}</td><td><Badge tone={c.status === "valid" ? "ok" : c.status === "invalid" ? "err" : undefined}>{c.status}</Badge>{c.last_validation_error && <div className="meta">{c.last_validation_error}</div>}</td>
          <td className="meta">{fmtDate(c.last_validated_at)}</td><td className="mono meta">{JSON.stringify(c.public_fields)}</td>
          <td><div className="row end"><Button size="sm" icon={<LuRefreshCw size={13} />} onClick={async () => { try { const r = await post(`/provider-connections/${c.id}/validate`); toast(r.status === "valid" ? "ok" : "err", r.status === "valid" ? "Credentials valid" : r.error); conns.reload(); } catch (e: any) { toast("err", e.message); } }}>Test</Button>
            <Button size="sm" onClick={async () => { try { setBackends({ ...backends, [c.id]: backends[c.id] ? null : await get(`/provider-connections/${c.id}/backends`) }); } catch (e: any) { toast("err", e.message); } }}>Backends</Button>
            <Button size="sm" variant="ghost" icon={<LuTrash2 size={13} />} aria-label="Revoke" onClick={() => setRevoke(c)} /></div></td></tr>
          {c.external_id && <tr><td colSpan={6} className="meta">IAM trust policy ExternalId for this connection: <span className="mono">{c.external_id}</span> — Q-Studio assumes your role only with this value.</td></tr>}
          {backends[c.id] && <tr><td colSpan={6}><BackendExplorer conn={c} initial={backends[c.id]} /></td></tr>}
        </React.Fragment>)}</tbody></table>}</Panel>
    <div style={{ height: 16 }} />
    <Panel title="Provider directory" flush>{cat.loading ? <div style={{ padding: 16 }}><SkeletonRows /></div> : <ErrorNotice error={cat.error} />}
      {cat.data && <table className="table"><thead><tr><th>Provider</th><th>Paradigm</th><th>Support</th><th>Route</th><th>Mid-circuit</th><th>Cancel</th><th>State access</th><th /></tr></thead>
        <tbody>{cat.data.providers.map((p: any) => <tr key={p.id}><td><div style={{ fontWeight: 600 }}>{p.name}</div><div className="meta">{p.status_note}</div></td><td className="muted">{p.paradigm}</td>
          <td><Badge tone={TONE[p.support]}>{p.support}</Badge></td><td className="meta">{p.route}</td><td>{yn(p.capabilities.mid_circuit_measurement)}</td><td>{yn(p.capabilities.cancellation)}</td><td>{p.capabilities.state_access ? "simulator" : "counts only"}</td>
          <td><div className="row end">{p.docs_url && <a className="btn sm ghost" href={p.docs_url} target="_blank" rel="noreferrer"><LuExternalLink size={13} /></a>}
            {p.credential_fields.length > 0 && <Button size="sm" icon={<LuPlus size={13} />} onClick={() => setAdding(p)}>Connect</Button>}</div></td></tr>)}</tbody></table>}</Panel>
    <div style={{ height: 16 }} />
    <div className="grid c2"><RateCards /><Budgets /></div>
    {adding && <ConnectModal provider={adding} onClose={() => setAdding(null)} onDone={() => { setAdding(null); conns.reload(); }} />}
    {revoke && <Confirm title="Revoke connection" danger confirmLabel="Revoke" onClose={() => setRevoke(null)} message={<p>Revoke <b>{revoke.label}</b>? The encrypted secret is deleted. Jobs using it will fail.</p>}
      onConfirm={async () => { await del(`/provider-connections/${revoke.id}`); conns.reload(); }} />}
  </div>;
}

function ConnectModal({ provider, onClose, onDone }: { provider: any; onClose: () => void; onDone: () => void }) {
  const s = useSession(); const [label, setLabel] = useState(`${provider.name} account`); const [fields, setFields] = useState<Record<string, string>>({}); const [err, setErr] = useState<any>(null); const [busy, setBusy] = useState(false);
  return <Modal title={`Connect ${provider.name}`} onClose={onClose} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" loading={busy} onClick={async () => {
    setBusy(true); setErr(null); try { await post(`/workspaces/${s.workspace!.id}/provider-connections`, { provider_id: provider.id, label, fields }); onDone(); } catch (e) { setErr(e); } finally { setBusy(false); } }}>Save connection</Button></>}>
    <div className="stack lg"><Notice>Secret fields are encrypted with AES-256-GCM on the server, never shown again and never included in exports or logs.</Notice>
      <Field label="Label"><input className="input" value={label} onChange={(e) => setLabel(e.target.value)} /></Field>
      {provider.credential_fields.map((f: any) => <Field key={f.name} label={f.label} hint={f.secret === "true" ? "Secret" : undefined}>
        <input className="input mono" type={f.secret === "true" ? "password" : "text"} autoComplete="off" value={fields[f.name] || ""} onChange={(e) => setFields({ ...fields, [f.name]: e.target.value })} /></Field>)}
      <ErrorNotice error={err} /></div></Modal>;
}

function BackendExplorer({ conn, initial }: { conn: any; initial: any }) {
  const toast = useToast(); const [data, setData] = useState<any>(initial); const [busy, setBusy] = useState(false); const [open, setOpen] = useState<string | null>(null);
  const refresh = async () => { setBusy(true); try { await post(`/provider-connections/${conn.id}/backends/refresh`); setData(await get(`/provider-connections/${conn.id}/backends`)); } catch (e: any) { toast("err", e.message); } finally { setBusy(false); } };
  return <div className="stack">
    <div className="row"><span className="meta">{data.retrieved_at ? `Device list stored ${fmtDate(data.retrieved_at)}` : "No device list stored yet."}</span>{data.stale && <Badge tone="warn">stale</Badge>}
      <Button size="sm" icon={<LuRefreshCw size={13} />} loading={busy} onClick={refresh}>Refresh from provider</Button></div>
    {data.backends.length > 0 && <table className="table"><thead><tr><th>Backend</th><th>Type</th><th>Status</th><th className="num">Qubits</th><th /></tr></thead>
      <tbody>{data.backends.map((b: any) => <React.Fragment key={b.id}><tr><td><div>{b.name}</div><div className="mono meta">{b.id}</div></td><td>{b.simulator ? "provider simulator" : "hardware"}</td>
        <td>{b.status ?? <span className="meta">not reported</span>}</td><td className="num">{b.num_qubits ?? "—"}</td>
        <td><div className="row end"><Button size="sm" icon={<LuActivity size={13} />} onClick={() => setOpen(open === b.id ? null : b.id)}>Details</Button></div></td></tr>
        {open === b.id && <tr><td colSpan={5}><BackendDetail conn={conn} backend={b.id} /></td></tr>}</React.Fragment>)}</tbody></table>}
  </div>;
}

function BackendDetail({ conn, backend }: { conn: any; backend: string }) {
  const toast = useToast(); const d = useAsync(() => get(`/provider-connections/${conn.id}/backend`, { backend }), [conn.id, backend]); const [busy, setBusy] = useState("");
  const refresh = async (kind: string) => { setBusy(kind); try { await post(`/provider-connections/${conn.id}/backend/refresh`, { backend, kind }); d.reload(); } catch (e: any) { toast("err", e.message); } finally { setBusy(""); } };
  if (d.loading && !d.data) return <SkeletonRows n={2} />;
  if (d.error) return <ErrorNotice error={d.error} />;
  const det = d.data.details?.data; const cal = d.data.calibration?.data; const v = (x: any) => x == null ? <span className="meta">not reported</span> : String(x);
  return <div className="grid c2">
    <div className="stack"><div className="row"><b>Configuration</b><Button size="sm" loading={busy === "details"} onClick={() => refresh("details")}>Refresh</Button>
      <KnowledgeButton kind="provider" label="Explain" context={{ provider_id: conn.provider_id, backend, credential_id: conn.id }} /></div>
      {det ? <table className="table"><tbody>
        <tr><td>Qubits</td><td className="num">{v(det.num_qubits)}</td></tr><tr><td>Status</td><td>{v(det.status)}</td></tr>
        <tr><td>Queue length</td><td className="num">{v(det.queue_length)}</td></tr><tr><td>Max shots</td><td className="num">{v(det.max_shots)}</td></tr>
        <tr><td>Native gates</td><td className="mono meta">{det.native_gates ? det.native_gates.join(", ") : "not reported"}</td></tr>
        <tr><td>Retrieved</td><td className="meta">{fmtDate(d.data.details.retrieved_at)}{d.data.details.stale ? " (stale)" : ""}</td></tr></tbody></table> : <div className="meta">No configuration snapshot stored.</div>}</div>
    <div className="stack"><div className="row"><b>Calibration</b>{d.data.calibration_supported ? <Button size="sm" loading={busy === "calibration"} onClick={() => refresh("calibration")}>Take snapshot</Button> : <Badge>not available</Badge>}</div>
      {cal ? <>{cal.summary ? <table className="table"><tbody>
        {cal.summary.median_t1 != null && <tr><td>Median T1</td><td className="num">{cal.summary.median_t1.toPrecision(4)} {cal.summary.t_unit || ""}</td></tr>}
        {cal.summary.median_t2 != null && <tr><td>Median T2</td><td className="num">{cal.summary.median_t2.toPrecision(4)} {cal.summary.t_unit || ""}</td></tr>}
        {cal.summary.median_readout_error != null && <tr><td>Median readout error</td><td className="num">{cal.summary.median_readout_error.toExponential(2)}</td></tr>}
        {cal.summary.median_readout_fidelity != null && <tr><td>Median readout fidelity</td><td className="num">{cal.summary.median_readout_fidelity.toFixed(4)}</td></tr>}
        {cal.summary.median_two_qubit_fidelity != null && <tr><td>Median 2-qubit fidelity</td><td className="num">{cal.summary.median_two_qubit_fidelity.toFixed(4)}</td></tr>}
        {cal.summary.median_gate_error && Object.entries(cal.summary.median_gate_error).map(([g, e]: any) => e != null && <tr key={g}><td>Median {g} error</td><td className="num">{Number(e).toExponential(2)}</td></tr>)}
        </tbody></table> : <div className="meta">{cal.note || "No standardized calibration values were reported."}</div>}
        <div className="meta">Provider timestamp {cal.provider_timestamp || "not reported"} · retrieved {fmtDate(d.data.calibration.retrieved_at)} · {d.data.calibration_history.length} snapshot(s) stored. Values are shown exactly as reported; nothing is estimated.</div></>
        : <div className="meta">{d.data.calibration_supported ? "No calibration snapshot stored yet." : "This provider does not publish calibration data through its API."}</div>}</div>
  </div>;
}

function RateCards() {
  const s = useSession(); const toast = useToast();
  const cards = useAsync(() => s.workspace ? get(`/workspaces/${s.workspace.id}/rate-cards`) : Promise.resolve(null), [s.workspace?.id]);
  const [adding, setAdding] = useState(false);
  return <Panel title="Rate cards" flush actions={<Button size="sm" icon={<LuPlus size={13} />} onClick={() => setAdding(true)}>Add</Button>}>
    <div style={{ padding: "10px 12px" }} className="meta">Estimates use prices a workspace admin copies from the provider's published pricing. Without a rate card, no estimate is shown. Your provider bills you directly.</div>
    {cards.loading ? <div style={{ padding: 16 }}><SkeletonRows n={2} /></div> : <ErrorNotice error={cards.error} />}
    {cards.data && (!cards.data.rate_cards.length ? <Empty title="No rate cards">Add one to see cost estimates before submitting hardware jobs.</Empty> :
      <table className="table"><thead><tr><th>Provider / backend</th><th className="num">Per task</th><th className="num">Per shot</th><th className="num">Per second</th><th>Source</th><th /></tr></thead>
        <tbody>{cards.data.rate_cards.map((c: any) => <tr key={c.id}><td><div>{c.provider_id}</div><div className="mono meta">{c.backend_pattern}</div></td>
          <td className="num">{c.per_task} {c.currency}</td><td className="num">{c.per_shot}</td><td className="num">{c.per_second}</td>
          <td className="meta"><a className="link" href={c.source_url} target="_blank" rel="noreferrer">pricing</a> · from {c.effective_from}</td>
          <td><Button size="sm" variant="ghost" icon={<LuTrash2 size={13} />} aria-label="Archive rate card" onClick={async () => { try { await del(`/rate-cards/${c.id}`); cards.reload(); } catch (e: any) { toast("err", e.message); } }} /></td></tr>)}</tbody></table>)}
    {adding && <RateCardModal onClose={() => setAdding(false)} onDone={() => { setAdding(false); cards.reload(); }} />}
  </Panel>;
}

function RateCardModal({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const s = useSession(); const [f, setF] = useState<any>({ provider_id: "amazon_braket", backend_pattern: "*", currency: "USD", per_task: "0", per_shot: "0", per_second: "0", source_url: "", effective_from: new Date().toISOString().slice(0, 10), note: "" });
  const [err, setErr] = useState<any>(null); const [busy, setBusy] = useState(false); const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  return <Modal title="Add rate card" onClose={onClose} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" loading={busy} onClick={async () => {
    setBusy(true); setErr(null); try { await post(`/workspaces/${s.workspace!.id}/rate-cards`, f); onDone(); } catch (e) { setErr(e); } finally { setBusy(false); } }}>Save</Button></>}>
    <div className="stack lg"><Notice>Copy prices from the provider's published pricing page and keep the link: estimates cite it.</Notice>
      <div className="grid c2"><Field label="Provider"><select className="input" value={f.provider_id} onChange={set("provider_id")}><option value="amazon_braket">Amazon Braket</option><option value="ibm_quantum">IBM Quantum</option></select></Field>
        <Field label="Currency"><input className="input mono" value={f.currency} maxLength={3} onChange={(e) => setF({ ...f, currency: e.target.value.toUpperCase() })} /></Field></div>
      <Field label="Backend" hint="Exact backend ID, or * for every backend of this provider"><input className="input mono" value={f.backend_pattern} onChange={set("backend_pattern")} /></Field>
      <div className="grid c2"><Field label="Per task"><input className="input mono" value={f.per_task} onChange={set("per_task")} /></Field><Field label="Per shot"><input className="input mono" value={f.per_shot} onChange={set("per_shot")} /></Field></div>
      <div className="grid c2"><Field label="Per second of execution" hint="Time-based prices need an expected duration to estimate"><input className="input mono" value={f.per_second} onChange={set("per_second")} /></Field>
        <Field label="Effective from"><input className="input" type="date" value={f.effective_from} onChange={set("effective_from")} /></Field></div>
      <Field label="Pricing source (https)"><input className="input" value={f.source_url} onChange={set("source_url")} placeholder="https://" /></Field>
      <Field label="Note"><input className="input" value={f.note} onChange={set("note")} /></Field>
      <ErrorNotice error={err} /></div></Modal>;
}

function Budgets() {
  const s = useSession(); const toast = useToast();
  const b = useAsync(() => s.workspace ? get(`/workspaces/${s.workspace.id}/budgets`) : Promise.resolve(null), [s.workspace?.id]);
  const [adding, setAdding] = useState(false);
  return <Panel title="Hardware budgets" flush actions={<Button size="sm" icon={<LuPlus size={13} />} onClick={() => setAdding(true)}>Add</Button>}>
    <div style={{ padding: "10px 12px" }} className="meta">Hard limits block submission before anything reaches the provider. Committed spend is the sum of Q-Studio estimates, not your provider invoice.</div>
    {b.loading ? <div style={{ padding: 16 }}><SkeletonRows n={2} /></div> : <ErrorNotice error={b.error} />}
    {b.data && (!b.data.budgets.length ? <Empty title="No budgets">Hardware submissions are limited only by your provider account.</Empty> :
      <table className="table"><thead><tr><th>Budget</th><th>Scope</th><th className="num">Committed / limit</th><th>Mode</th><th /></tr></thead>
        <tbody>{b.data.budgets.map((x: any) => <tr key={x.id}><td>{x.name}<div className="meta">{x.period === "month" ? "per calendar month" : "all time"}</div></td><td>{x.project_name || "workspace"}</td>
          <td className="num">{Number(x.committed_estimate).toFixed(2)} / {Number(x.amount_limit).toFixed(2)} {x.currency}</td>
          <td><Badge tone={x.hard_limit ? "warn" : undefined}>{x.hard_limit ? "hard limit" : "warn only"}</Badge>{x.allow_unestimated && <div className="meta">allows unestimated jobs</div>}</td>
          <td><Button size="sm" variant="ghost" icon={<LuTrash2 size={13} />} aria-label="Archive budget" onClick={async () => { try { await del(`/budgets/${x.id}`); b.reload(); } catch (e: any) { toast("err", e.message); } }} /></td></tr>)}</tbody></table>)}
    {adding && <BudgetModal onClose={() => setAdding(false)} onDone={() => { setAdding(false); b.reload(); }} />}
  </Panel>;
}

function BudgetModal({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const s = useSession(); const projects = useAsync(() => s.workspace ? get("/projects", { workspace_id: s.workspace.id }) : Promise.resolve({ projects: [] }), [s.workspace?.id]);
  const [f, setF] = useState<any>({ name: "Monthly hardware", project_id: "", amount_limit: "100", currency: "USD", period: "month", hard_limit: true, allow_unestimated: false });
  const [err, setErr] = useState<any>(null); const [busy, setBusy] = useState(false);
  return <Modal title="Add budget" onClose={onClose} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" loading={busy} onClick={async () => {
    setBusy(true); setErr(null); try { await post(`/workspaces/${s.workspace!.id}/budgets`, { ...f, project_id: f.project_id || null }); onDone(); } catch (e) { setErr(e); } finally { setBusy(false); } }}>Save</Button></>}>
    <div className="stack lg">
      <Field label="Name"><input className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
      <Field label="Scope"><select className="input" value={f.project_id} onChange={(e) => setF({ ...f, project_id: e.target.value })}><option value="">Whole workspace</option>
        {(projects.data?.projects || []).map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
      <div className="grid c2"><Field label="Limit"><input className="input mono" value={f.amount_limit} onChange={(e) => setF({ ...f, amount_limit: e.target.value })} /></Field>
        <Field label="Currency"><input className="input mono" value={f.currency} maxLength={3} onChange={(e) => setF({ ...f, currency: e.target.value.toUpperCase() })} /></Field></div>
      <Seg label="Period" value={f.period} onChange={(v) => setF({ ...f, period: v })} options={[{ id: "month", label: "Per month" }, { id: "all_time", label: "All time" }]} />
      <label className="row"><input type="checkbox" checked={f.hard_limit} onChange={(e) => setF({ ...f, hard_limit: e.target.checked })} /> Block submissions that would exceed the limit</label>
      <label className="row"><input type="checkbox" checked={f.allow_unestimated} onChange={(e) => setF({ ...f, allow_unestimated: e.target.checked })} /> Allow jobs with no cost estimate</label>
      <ErrorNotice error={err} /></div></Modal>;
}
