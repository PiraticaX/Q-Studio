// Knowledge Copilot: verified guidance from Q-Studio knowledge and the user's selected work.
// Fully local — no external AI provider, model, embeddings or external search. The former external-model
// conversations remain readable (legacy, read-only).
import React, { useEffect, useState } from "react";
import { LuLibrary } from "react-icons/lu";
import { get } from "../../lib/api";
import { useSearch } from "../../lib/router";
import { useSession } from "../../lib/session";
import { Badge, Field, Notice, Panel, SkeletonRows, useAsync, Tabs } from "../../components/ui";
import { CHIPS, KContext, KnowledgeView, LocalChat } from "../../components/KnowledgePanel";

export function CopilotPage() {
  const s = useSession(); const search = useSearch();
  const status = useAsync(() => get("/knowledge-copilot/status"), []);
  const projects = useAsync(() => s.workspace ? get("/projects", { workspace_id: s.workspace.id }) : Promise.resolve({ projects: [] }), [s.workspace?.id]);
  const [pid, setPid] = useState(""); const [kind, setKind] = useState<"none" | "circuit" | "job" | "file">("none"); const [ref, setRef] = useState("");
  const circuits = useAsync(() => pid ? get(`/projects/${pid}/circuits`) : Promise.resolve({ circuits: [] }), [pid]);
  const jobs = useAsync(() => pid ? get(`/projects/${pid}/jobs`, { limit: 50 }) : Promise.resolve({ jobs: [] }), [pid]);
  const files = useAsync(() => pid ? get(`/projects/${pid}/files`) : Promise.resolve({ files: [] }), [pid]);
  const [tab, setTab] = useState<"ask" | "legacy">("ask");
  useEffect(() => { setRef(""); }, [kind, pid]);
  const job = kind === "job" ? jobs.data?.jobs.find((j: any) => j.id === ref) : null;
  const context: KContext = !ref ? {} : kind === "circuit" ? { circuit_id: ref } : kind === "job" ? { job_id: ref } : kind === "file" ? { file_id: ref } : {};
  const chipKinds = !ref ? ["none"] : kind === "job" ? (job?.status === "succeeded" ? ["result", "job"] : ["job"]) : [kind];
  const chips = chipKinds.flatMap((k) => CHIPS[k]);
  const article = new URLSearchParams(search).get("article");
  if (status.loading) return <div className="page"><SkeletonRows /></div>;
  const st = status.data;
  return <div className="page">
    <div className="page-head"><div><h1>Knowledge Copilot</h1><p>Verified guidance from Q-Studio knowledge and your selected work.</p></div>
      <Badge tone="ok"><LuLibrary size={12} /> Local knowledge only</Badge></div>
    <Notice>{st?.notice} It cannot run code, submit or retry jobs, or change settings. General questions are handled locally by the imported instruction model; verified Q-Studio answers still show their sources.</Notice>
    {st?.articles === 0 && <Notice tone="warn">The documentation index is empty. Ask your administrator to verify the knowledge bundle and rebuild the index.</Notice>}
    <div style={{ height: 16 }} />
    {st?.legacy_conversations > 0 && <><Tabs value={tab} onChange={setTab} tabs={[{ id: "ask", label: "Ask" }, { id: "legacy", label: `Legacy conversations (${st.legacy_conversations})` }]} /><div style={{ height: 12 }} /></>}
    {tab === "legacy" ? <LegacyConversations projects={projects.data?.projects || []} /> :
      <div className="grid" style={{ gridTemplateColumns: "minmax(240px, 300px) minmax(0, 1fr)" }}>
        <Panel title="Selected work"><div className="stack lg">
          <Field label="Project" htmlFor="kc-project"><select id="kc-project" className="select" value={pid} onChange={(e) => setPid(e.target.value)}>
            <option value="">None — documentation only</option>{projects.data?.projects.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
          {pid && <Field label="Context type" htmlFor="kc-kind"><select id="kc-kind" className="select" value={kind} onChange={(e) => setKind(e.target.value as any)}>
            <option value="none">None</option><option value="circuit">Circuit</option><option value="job">Run</option><option value="file">Source file</option></select></Field>}
          {pid && kind === "circuit" && <Field label="Circuit" htmlFor="kc-ref"><select id="kc-ref" className="select" value={ref} onChange={(e) => setRef(e.target.value)}>
            <option value="">Select…</option>{circuits.data?.circuits.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>}
          {pid && kind === "job" && <Field label="Run" htmlFor="kc-ref"><select id="kc-ref" className="select" value={ref} onChange={(e) => setRef(e.target.value)}>
            <option value="">Select…</option>{jobs.data?.jobs.map((j: any) => <option key={j.id} value={j.id}>{j.id.slice(0, 8)} · {j.status} · {j.backend}</option>)}</select></Field>}
          {pid && kind === "file" && <Field label="Source file" htmlFor="kc-ref"><select id="kc-ref" className="select" value={ref} onChange={(e) => setRef(e.target.value)}>
            <option value="">Select…</option>{files.data?.files.filter((f: any) => /\.(py|qasm)$/.test(f.path)).map((f: any) => <option key={f.id} value={f.id}>{f.path}</option>)}</select></Field>}
          <div className="meta">Only identifiers are sent to the Q-Studio server, which checks your access before reading anything. Source files are parsed statically and never executed.</div>
          <div className="meta">{st?.articles} verified articles{st?.last_indexed ? ` · indexed ${new Date(st.last_indexed.finished_at).toLocaleString()}` : ""}</div>
        </div></Panel>
        <div className="stack lg"><LocalChat /><Panel title="Verified Q-Studio knowledge"><KnowledgeView context={context} chips={chips} workspaceId={s.workspace?.id} initialArticle={article} /></Panel></div>
      </div>}
  </div>;
}

function LegacyConversations({ projects }: { projects: any[] }) {
  const [pid, setPid] = useState(projects[0]?.id || "");
  const h = useAsync(() => pid ? get(`/projects/${pid}/copilot`) : Promise.resolve({ messages: [] }), [pid]);
  return <Panel title="Legacy conversations (read-only)"><div className="stack lg">
    <Notice tone="warn">These messages were produced by the former external AI integration, which has been removed. They are kept read-only, are visible only to you, and are not used by Knowledge Copilot. Treat their content as unverified.</Notice>
    <Field label="Project" htmlFor="kc-legacy-project"><select id="kc-legacy-project" className="select" value={pid} onChange={(e) => setPid(e.target.value)}>{projects.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
    {h.loading ? <SkeletonRows /> : !h.data?.messages.length ? <span className="muted">No legacy messages in this project.</span> :
      <table className="table"><tbody>{h.data.messages.map((m: any) => <tr key={m.id}><td className="meta">{m.role === "assistant" ? `legacy (${m.provider || "external"})` : "you"}</td>
        <td style={{ whiteSpace: "pre-wrap" }}>{m.content}</td></tr>)}</tbody></table>}</div></Panel>;
}
