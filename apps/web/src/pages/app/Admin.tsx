// Workspace administration (members, roles, invitations, organisations, audit) and plan & billing.
import React, { useState } from "react";
import { LuUserPlus, LuPlus } from "react-icons/lu";
import { del, get, patch, post, fmtDate, bytes } from "../../lib/api";
import { useSession } from "../../lib/session";
import { Badge, Button, Confirm, Empty, ErrorNotice, Field, Modal, Notice, Panel, SkeletonRows, Tabs, useAsync, useToast } from "../../components/ui";

const ROLES = ["owner", "admin", "researcher", "developer", "viewer", "billing_admin"];

export function WorkspaceAdmin() {
  const s = useSession(); const toast = useToast(); const [tab, setTab] = useState("members");
  const ws = useAsync(() => s.workspace ? get(`/workspaces/${s.workspace.id}`) : Promise.resolve(null), [s.workspace?.id]);
  const audit = useAsync(() => tab === "audit" && s.workspace ? get("/audit", { workspace_id: s.workspace.id, limit: 200 }) : Promise.resolve(null), [tab, s.workspace?.id]);
  const orgs = useAsync(() => get("/organisations"), []);
  const [invite, setInvite] = useState({ email: "", role: "developer" }); const [inviteErr, setInviteErr] = useState<any>(null);
  const [newWs, setNewWs] = useState(false); const [newOrg, setNewOrg] = useState(false); const [remove, setRemove] = useState<any>(null);
  const isAdmin = ["owner", "admin"].includes(ws.data?.workspace.my_role);
  return <div className="page">
    <div className="page-head"><div><h1>Workspace</h1><p>{ws.data?.workspace.name} · {ws.data?.organisation.name} · your role: {ws.data?.workspace.my_role}</p></div>
      <div className="row"><Button icon={<LuPlus size={15} />} onClick={() => setNewOrg(true)}>New organisation</Button><Button variant="primary" icon={<LuPlus size={15} />} onClick={() => setNewWs(true)}>New workspace</Button></div></div>
    <Tabs value={tab} onChange={setTab} tabs={[{ id: "members", label: "Members" }, { id: "organisations", label: "Organisations" }, { id: "audit", label: "Audit history" }]} />
    <div style={{ marginTop: 20 }}>
      {tab === "members" && (ws.loading ? <SkeletonRows /> : ws.data && <div className="stack xl">
        {ws.data.workspace.kind === "personal" && <Notice>This is your personal workspace. Create a team workspace (in a team organisation) to collaborate.</Notice>}
        <Panel title="Members" flush><table className="table"><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Joined</th><th /></tr></thead>
          <tbody>{ws.data.members.map((m: any) => <tr key={m.id}><td>{m.display_name}</td><td className="muted">{m.email}</td>
            <td>{isAdmin && m.id !== s.user.id ? <select className="select" style={{ width: 150, height: 30 }} value={m.role_id} aria-label={`Role for ${m.email}`} onChange={async (e) => { try { await patch(`/workspaces/${s.workspace!.id}/members/${m.id}`, { role: e.target.value }); toast("ok", "Role updated"); ws.reload(); } catch (x: any) { toast("err", x.message); } }}>
              {ROLES.map((r) => <option key={r}>{r}</option>)}</select> : <Badge>{m.role_id}</Badge>}</td>
            <td className="meta">{fmtDate(m.created_at)}</td><td>{(isAdmin || m.id === s.user.id) && <Button size="sm" variant="ghost" onClick={() => setRemove(m)}>{m.id === s.user.id ? "Leave" : "Remove"}</Button>}</td></tr>)}</tbody></table></Panel>
        {isAdmin && ws.data.workspace.kind !== "personal" && <Panel title={<span className="row"><LuUserPlus size={14} />Invite</span>}><div className="stack lg">
          <div className="row wrap"><input className="input" style={{ width: 280 }} placeholder="colleague@institution.edu" value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} aria-label="Email" />
            <select className="select" style={{ width: 160 }} value={invite.role} onChange={(e) => setInvite({ ...invite, role: e.target.value })} aria-label="Role">{ROLES.filter((r) => r !== "owner").map((r) => <option key={r}>{r}</option>)}</select>
            <Button variant="primary" onClick={async () => { setInviteErr(null); try { await post(`/workspaces/${s.workspace!.id}/invitations`, invite); toast("ok", "Invitation sent"); setInvite({ email: "", role: "developer" }); ws.reload(); } catch (e) { setInviteErr(e); } }}>Send invitation</Button></div>
          <ErrorNotice error={inviteErr} />
          {ws.data.invitations.length > 0 && <table className="table"><thead><tr><th>Pending</th><th>Role</th><th>Expires</th><th /></tr></thead><tbody>{ws.data.invitations.map((i: any) =>
            <tr key={i.id}><td>{i.email}</td><td><Badge>{i.role_id}</Badge></td><td className="meta">{fmtDate(i.expires_at)}</td><td><Button size="sm" variant="ghost" onClick={async () => { await del(`/workspaces/${s.workspace!.id}/invitations/${i.id}`); ws.reload(); }}>Revoke</Button></td></tr>)}</tbody></table>}
        </div></Panel>}
        <Panel title="Workspace usage"><table className="table"><tbody><tr><td>Plan</td><td><Badge tone="accent">{ws.data.plan.name}</Badge></td></tr>
          <tr><td>Projects</td><td className="num">{ws.data.usage.projects}</td></tr><tr><td>Jobs today</td><td className="num">{ws.data.usage.jobs_today}</td></tr>
          <tr><td>Storage (project files)</td><td className="num">{bytes(ws.data.usage.storage_bytes)}</td></tr><tr><td>Seats used</td><td className="num">{ws.data.usage.seats_used}</td></tr></tbody></table></Panel>
      </div>)}
      {tab === "organisations" && (orgs.loading ? <SkeletonRows /> : <Panel flush><table className="table"><thead><tr><th>Organisation</th><th>Kind</th><th>Your role</th><th>Plan</th><th>Created</th></tr></thead>
        <tbody>{orgs.data.organisations.map((o: any) => <tr key={o.id}><td>{o.name}</td><td>{o.kind}</td><td><Badge>{o.my_role}</Badge></td><td>{o.plan.name}</td><td className="meta">{fmtDate(o.created_at)}</td></tr>)}</tbody></table></Panel>)}
      {tab === "audit" && (audit.loading ? <SkeletonRows /> : audit.data && <Panel flush>{!audit.data.events.length ? <Empty title="No audit events visible to you" /> :
        <table className="table"><thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th><th>Outcome</th><th>IP</th></tr></thead>
          <tbody>{audit.data.events.map((e: any) => <tr key={e.id}><td className="meta" style={{ whiteSpace: "nowrap" }}>{fmtDate(e.ts)}</td><td>{e.actor_name || "system"}</td><td className="mono">{e.action}</td>
            <td className="meta">{e.target_type} {e.target_id ? String(e.target_id).slice(0, 8) : ""}</td><td><Badge tone={e.outcome === "success" ? "ok" : "err"}>{e.outcome}</Badge></td><td className="mono meta">{e.ip}</td></tr>)}</tbody></table>}</Panel>)}
    </div>
    {newWs && <NewWorkspace orgs={orgs.data?.organisations || []} onClose={() => setNewWs(false)} />}
    {newOrg && <NewOrg onClose={() => setNewOrg(false)} onDone={() => { orgs.reload(); s.refresh(); }} />}
    {remove && <Confirm title={remove.id === s.user.id ? "Leave workspace" : "Remove member"} danger confirmLabel="Confirm" onClose={() => setRemove(null)}
      message={<p>{remove.id === s.user.id ? "You will lose access to this workspace." : `Remove ${remove.display_name} from this workspace?`}</p>}
      onConfirm={async () => { await del(`/workspaces/${s.workspace!.id}/members/${remove.id}`); if (remove.id === s.user.id) { await s.refresh(); } else ws.reload(); }} />}
  </div>;
}

function NewWorkspace({ orgs, onClose }: { orgs: any[]; onClose: () => void }) {
  const s = useSession(); const admin = orgs.filter((o) => ["owner", "admin"].includes(o.my_role)); const [f, setF] = useState({ organisation_id: admin[0]?.id || "", name: "", description: "" }); const [err, setErr] = useState<any>(null);
  return <Modal title="New workspace" onClose={onClose} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" onClick={async () => { setErr(null); try { const r = await post("/workspaces", f); await s.refresh(); s.setWorkspace(r.workspace.id); onClose(); } catch (e) { setErr(e); } }}>Create</Button></>}>
    <div className="stack lg"><Field label="Organisation"><select className="select" value={f.organisation_id} onChange={(e) => setF({ ...f, organisation_id: e.target.value })}>{admin.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</select></Field>
      <Field label="Name"><input className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
      <Field label="Description"><textarea className="textarea" value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field><ErrorNotice error={err} /></div></Modal>;
}

function NewOrg({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ name: "", kind: "team", domain: "" }); const [err, setErr] = useState<any>(null);
  return <Modal title="New organisation" onClose={onClose} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" onClick={async () => { setErr(null); try { await post("/organisations", { ...f, domain: f.domain || undefined }); onDone(); onClose(); } catch (e) { setErr(e); } }}>Create</Button></>}>
    <div className="stack lg"><Field label="Name"><input className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
      <Field label="Type"><select className="select" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}><option value="team">Team</option><option value="institution">University / institution</option><option value="enterprise">Enterprise</option></select></Field>
      <Field label="Email domain (optional)"><input className="input" value={f.domain} onChange={(e) => setF({ ...f, domain: e.target.value })} /></Field>
      <Notice>A new organisation starts on the Community plan with a “General” workspace.</Notice><ErrorNotice error={err} /></div></Modal>;
}

export function Billing() {
  const s = useSession(); const toast = useToast();
  const orgId = s.workspace?.organisation_id;
  const b = useAsync(() => orgId ? get(`/organisations/${orgId}/billing`) : Promise.resolve(null), [orgId]);
  const plans = useAsync(() => get("/plans"), []);
  const [busy, setBusy] = useState<string | null>(null);
  return <div className="page"><div className="page-head"><div><h1>Plan & billing</h1><p>{b.data?.organisation.name}</p></div></div>
    {b.error?.code === "forbidden" || b.error?.status === 404 ? <Notice>Only organisation owners, administrators and billing admins can view billing.</Notice> : <ErrorNotice error={b.error} />}
    {b.loading ? <SkeletonRows n={6} /> : b.data && <div className="stack xl">
      {!b.data.payment_provider.configured && <Notice tone="warn">Online payments are not configured for this deployment. Paid plans cannot be activated here; no plan is ever marked as paid without confirmation from a payment provider.</Notice>}
      <div className="grid c3">
        <div className="card stat"><span className="k">Current plan</span><span className="v">{b.data.plan.plan_name}</span><span className="meta">status {b.data.plan.status}{b.data.plan.cancel_at_period_end ? " · downgrade scheduled" : ""}</span></div>
        <div className="card stat"><span className="k">Simulation time this month</span><span className="v">{(b.data.usage.month.simulation_seconds || 0).toFixed(1)} s</span><span className="meta">{b.data.usage.month.jobs || 0} jobs</span></div>
        <div className="card stat"><span className="k">Seats used</span><span className="v">{b.data.usage.seats_used} / {b.data.plan.entitlements.seats ?? "∞"}</span><span className="meta">storage {bytes(b.data.usage.storage_bytes)}</span></div></div>
      <Panel title="Change plan" flush>{plans.data && <table className="table"><thead><tr><th>Plan</th><th>Price</th><th className="num">Projects</th><th className="num">SV qubits</th><th className="num">Jobs/day</th><th>Hardware</th><th /></tr></thead>
        <tbody>{plans.data.plans.map((p: any) => <tr key={p.id} className={p.id === b.data.plan.plan_id ? "selected" : ""}><td><b>{p.name}</b><div className="meta">{p.description}</div></td>
          <td>{p.price_monthly_cents === 0 ? "Free" : p.price_monthly_cents == null ? "Contact sales" : `${(p.price_monthly_cents / 100).toFixed(2)} ${p.currency}/mo`}</td>
          <td className="num">{p.entitlements.max_projects ?? "∞"}</td><td className="num">{p.entitlements.max_statevector_qubits}</td><td className="num">{p.entitlements.jobs_per_day ?? "∞"}</td><td>{p.entitlements.hardware_jobs ? "yes" : "—"}</td>
          <td>{p.id === b.data.plan.plan_id ? <Badge tone="accent">current</Badge> : <Button size="sm" loading={busy === p.id} onClick={async () => {
            setBusy(p.id); try { const r = await post(`/organisations/${orgId}/billing/change-plan`, { plan_id: p.id });
              if (r.redirect_url) window.location.href = r.redirect_url; else { toast(r.status === "contact_sales" ? "info" : "ok", r.message || `Plan changed to ${p.name}`); b.reload(); } }
            catch (e: any) { toast("err", e.message); } finally { setBusy(null); } }}>{p.sort_order < (plans.data.plans.find((x: any) => x.id === b.data.plan.plan_id)?.sort_order || 0) ? "Downgrade" : "Upgrade"}</Button>}</td></tr>)}</tbody></table>}</Panel>
      <Panel title="Billing history" flush>{!b.data.invoices.length ? <Empty title="No invoices">Invoices appear here when a payment provider records them.</Empty> :
        <table className="table"><tbody>{b.data.invoices.map((i: any) => <tr key={i.id}><td>{fmtDate(i.issued_at)}</td><td>{i.payment_provider}</td><td className="num">{(i.amount_cents / 100).toFixed(2)} {i.currency}</td><td><Badge tone={i.status === "paid" ? "ok" : undefined}>{i.status}</Badge></td></tr>)}</tbody></table>}</Panel>
      <Panel title="Subscription history" flush><table className="table"><tbody>{b.data.subscription_history.map((h: any, k: number) => <tr key={k}><td>{h.plan_id}</td><td>{h.status}</td><td>{h.payment_provider}</td><td className="meta">{fmtDate(h.created_at)}</td></tr>)}</tbody></table></Panel>
      <Notice>External quantum hardware usage is billed by the provider to your own provider account and is not included here.</Notice>
    </div>}</div>;
}
