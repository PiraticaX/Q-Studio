// AI Quantum Copilot. Appears operational only when the server reports a configured model.
// Shows exactly what context is sent; answers are labelled as AI-generated and never executed.
import React, { useEffect, useState } from "react";
import { LuBot, LuSend, LuTrash2 } from "react-icons/lu";
import { del, get, post } from "../../lib/api";
import { Link } from "../../lib/router";
import { useSession } from "../../lib/session";
import { Badge, Button, Empty, ErrorNotice, Field, Notice, Panel, SkeletonRows, useAsync } from "../../components/ui";

export function CopilotPage() {
  const s = useSession(); const status = useAsync(() => get("/copilot/status"), []);
  const projects = useAsync(() => s.workspace ? get("/projects", { workspace_id: s.workspace.id }) : Promise.resolve({ projects: [] }), [s.workspace?.id]);
  const [pid, setPid] = useState(""); const files = useAsync(() => pid ? get(`/projects/${pid}/files`) : Promise.resolve({ files: [] }), [pid]);
  const circuits = useAsync(() => pid ? get(`/projects/${pid}/circuits`) : Promise.resolve({ circuits: [] }), [pid]);
  const history = useAsync(() => pid && status.data?.configured ? get(`/projects/${pid}/copilot`) : Promise.resolve({ messages: [] }), [pid, status.data?.configured]);
  const [ctx, setCtx] = useState<{ file_path?: string; circuit_id?: string }>({}); const [msg, setMsg] = useState(""); const [busy, setBusy] = useState(false); const [err, setErr] = useState<any>(null);
  useEffect(() => { if (projects.data?.projects.length && !pid) setPid(projects.data.projects[0].id); }, [projects.data]);
  if (status.loading) return <div className="page"><SkeletonRows /></div>;
  const st = status.data;
  return <div className="page"><div className="page-head"><div><h1>Quantum Copilot</h1><p>Explanations, code suggestions and debugging help. Suggestions are proposals — never executed automatically.</p></div>
    {st.configured ? <Badge tone="ok">{st.provider} · {st.model}</Badge> : <Badge>not configured</Badge>}</div>
    {!st.configured ? <Panel><Empty icon={<LuBot size={28} />} title="The AI Copilot is not configured">{st.message} An administrator can enable it by setting the model provider credentials in the server environment; no AI features run without them.</Empty></Panel> :
      <div className="grid" style={{ gridTemplateColumns: "300px 1fr" }}>
        <Panel title="Context sent to the model"><div className="stack lg">
          {!st.consent && <Notice tone="warn">Enable “Allow sending selected project context” in <Link className="link" to="/app/settings/privacy">Settings → Privacy</Link> first.</Notice>}
          <Field label="Project"><select className="select" value={pid} onChange={(e) => { setPid(e.target.value); setCtx({}); }}>{projects.data?.projects.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
          <Field label="File (optional)"><select className="select" value={ctx.file_path || ""} onChange={(e) => setCtx({ ...ctx, file_path: e.target.value || undefined })}><option value="">none</option>{files.data?.files.map((f: any) => <option key={f.path}>{f.path}</option>)}</select></Field>
          <Field label="Circuit (optional)"><select className="select" value={ctx.circuit_id || ""} onChange={(e) => setCtx({ ...ctx, circuit_id: e.target.value || undefined })}><option value="">none</option>{circuits.data?.circuits.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>
          <div className="meta">Only the selected file and circuit plus your message and the recent conversation are sent.</div>
          <Button size="sm" variant="ghost" icon={<LuTrash2 size={13} />} onClick={async () => { await del(`/projects/${pid}/copilot`); history.reload(); }}>Delete conversation</Button></div></Panel>
        <Panel title="Conversation"><div className="stack lg">
          <div className="stack" style={{ maxHeight: 520, overflow: "auto" }}>{history.data?.messages.map((m: any) => <div key={m.id} className="card" style={{ borderLeft: m.role === "assistant" ? "3px solid var(--info)" : undefined }}>
            <div className="row between meta"><span>{m.role === "assistant" ? <><LuBot size={12} /> AI-generated suggestion · {m.model}</> : "You"}</span></div>
            <div style={{ whiteSpace: "pre-wrap", marginTop: 6 }}>{m.content}</div></div>)}
            {!history.data?.messages.length && <span className="muted">Ask about a circuit, an error, an algorithm or a result.</span>}</div>
          <textarea className="textarea" rows={4} value={msg} onChange={(e) => setMsg(e.target.value)} placeholder="e.g. Explain why the Bell state histogram has only 00 and 11." aria-label="Message" />
          <ErrorNotice error={err} />
          <div><Button variant="primary" icon={<LuSend size={14} />} loading={busy} disabled={!msg.trim() || !pid || !st.consent} onClick={async () => {
            setBusy(true); setErr(null); try { await post(`/projects/${pid}/copilot`, { message: msg, context: ctx }); setMsg(""); history.reload(); } catch (e) { setErr(e); } finally { setBusy(false); } }}>Send</Button></div></div></Panel>
      </div>}</div>;
}
