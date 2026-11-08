// Hardware explorer: provider catalogue with capability labels, and provider connection management
// (credentials are encrypted server-side and never returned to the browser).
import React, { useState } from "react";
import { LuPlus, LuRefreshCw, LuTrash2, LuKey, LuExternalLink } from "react-icons/lu";
import { del, get, post, fmtDate } from "../../lib/api";
import { useSession } from "../../lib/session";
import { Badge, Button, Confirm, Empty, ErrorNotice, Field, Modal, Notice, Panel, SkeletonRows, useAsync, useToast } from "../../components/ui";

const TONE: any = { native: "ok", adapter: "info", experimental: "warn", read_only: undefined, unsupported: undefined };
const yn = (v: any) => v === true ? "yes" : v === false ? "no" : "unknown";

export function Hardware() {
  const s = useSession(); const toast = useToast();
  const cat = useAsync(() => get("/providers"), []);
  const conns = useAsync(() => s.workspace ? get(`/workspaces/${s.workspace.id}/provider-connections`) : Promise.resolve({ connections: [] }), [s.workspace?.id]);
  const [adding, setAdding] = useState<any>(null); const [backends, setBackends] = useState<Record<string, any>>({}); const [revoke, setRevoke] = useState<any>(null);
  return <div className="page">
    <div className="page-head"><div><h1>Hardware & providers</h1><p>Capabilities are labelled exactly as implemented. Local simulation is never presented as hardware execution.</p></div></div>
    <Notice>Hardware submission requires your own provider account and credentials. Adapters marked <b>adapter</b> are implemented against the provider's published API but have not yet been verified against a live account; treat results accordingly.</Notice>
    <div style={{ height: 16 }} />
    <Panel title="Connections in this workspace" flush>{conns.loading ? <div style={{ padding: 16 }}><SkeletonRows /></div> : !conns.data.connections.length ?
      <Empty icon={<LuKey size={28} />} title="No provider connections">Add a connection for a provider that has an adapter.</Empty> :
      <table className="table"><thead><tr><th>Label</th><th>Provider</th><th>Status</th><th>Last validated</th><th>Non-secret fields</th><th /></tr></thead>
        <tbody>{conns.data.connections.map((c: any) => <React.Fragment key={c.id}><tr>
          <td>{c.label}</td><td>{c.provider_id}</td><td><Badge tone={c.status === "valid" ? "ok" : c.status === "invalid" ? "err" : undefined}>{c.status}</Badge>{c.last_validation_error && <div className="meta">{c.last_validation_error}</div>}</td>
          <td className="meta">{fmtDate(c.last_validated_at)}</td><td className="mono meta">{JSON.stringify(c.public_fields)}</td>
          <td><div className="row end"><Button size="sm" icon={<LuRefreshCw size={13} />} onClick={async () => { try { const r = await post(`/provider-connections/${c.id}/validate`); toast(r.status === "valid" ? "ok" : "err", r.status === "valid" ? "Credentials valid" : r.error); conns.reload(); } catch (e: any) { toast("err", e.message); } }}>Test</Button>
            <Button size="sm" onClick={async () => { try { setBackends({ ...backends, [c.id]: await get(`/provider-connections/${c.id}/backends`) }); } catch (e: any) { toast("err", e.message); } }}>Backends</Button>
            <Button size="sm" variant="ghost" icon={<LuTrash2 size={13} />} aria-label="Revoke" onClick={() => setRevoke(c)} /></div></td></tr>
          {backends[c.id] && <tr><td colSpan={6}><div className="meta">Retrieved {fmtDate(backends[c.id].retrieved_at)}</div><div className="row wrap">{backends[c.id].backends.map((b: any) => <Badge key={b.id}>{b.name}{b.simulator ? " (sim)" : ""}{b.status ? ` · ${b.status}` : ""}</Badge>)}</div></td></tr>}
        </React.Fragment>)}</tbody></table>}</Panel>
    <div style={{ height: 16 }} />
    <Panel title="Provider directory" flush>{cat.loading ? <div style={{ padding: 16 }}><SkeletonRows /></div> : <ErrorNotice error={cat.error} />}
      {cat.data && <table className="table"><thead><tr><th>Provider</th><th>Paradigm</th><th>Support</th><th>Route</th><th>Mid-circuit</th><th>Cancel</th><th>State access</th><th /></tr></thead>
        <tbody>{cat.data.providers.map((p: any) => <tr key={p.id}><td><div style={{ fontWeight: 600 }}>{p.name}</div><div className="meta">{p.status_note}</div></td><td className="muted">{p.paradigm}</td>
          <td><Badge tone={TONE[p.support]}>{p.support}</Badge></td><td className="meta">{p.route}</td><td>{yn(p.capabilities.mid_circuit_measurement)}</td><td>{yn(p.capabilities.cancellation)}</td><td>{p.capabilities.state_access ? "simulator" : "counts only"}</td>
          <td><div className="row end">{p.docs_url && <a className="btn sm ghost" href={p.docs_url} target="_blank" rel="noreferrer"><LuExternalLink size={13} /></a>}
            {p.credential_fields.length > 0 && <Button size="sm" icon={<LuPlus size={13} />} onClick={() => setAdding(p)}>Connect</Button>}</div></td></tr>)}</tbody></table>}</Panel>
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
