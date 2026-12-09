// Project list with create, import, search, pin, archive/restore and duplicate.
import React, { useEffect, useState } from "react";
import { LuPlus, LuUpload, LuSearch, LuStar, LuArchive, LuRotateCcw, LuCopy, LuTrash2, LuFolder } from "react-icons/lu";
import { del, get, patch, post, ago } from "../../lib/api";
import { useNavigate, useSearch } from "../../lib/router";
import { useSession } from "../../lib/session";
import { Badge, Button, Confirm, Empty, ErrorNotice, Field, Modal, Panel, Seg, SkeletonRows, useAsync, useToast } from "../../components/ui";

export function NewProjectModal({ onClose, template: initialTemplate }: { onClose: () => void; template?: string }) {
  const s = useSession(); const nav = useNavigate(); const toast = useToast();
  const [f, setF] = useState({ name: "", description: "", template: initialTemplate || "qiskit", visibility: "workspace", tags: "" });
  const [busy, setBusy] = useState(false); const [err, setErr] = useState<any>(null);
  return <Modal title="Create project" onClose={onClose} footer={<><Button onClick={onClose}>Cancel</Button>
    <Button variant="primary" loading={busy} onClick={async () => {
      setBusy(true); setErr(null);
      try {
        const r = await post("/projects", { workspace_id: s.workspace!.id, name: f.name, description: f.description, template: f.template, visibility: f.visibility, tags: f.tags.split(",").map((t) => t.trim()).filter(Boolean) });
        toast("ok", `Project “${r.project.name}” created`); onClose(); nav(`/app/projects/${r.project.id}`);
      } catch (e) { setErr(e); } finally { setBusy(false); }
    }}>Create</Button></>}>
    <div className="stack lg">
      <Field label="Name" htmlFor="pname"><input id="pname" className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="e.g. Teleportation study" /></Field>
      <Field label="Template"><div className="grid c3">{[["qiskit", "Qiskit"], ["pennylane", "PennyLane"], ["cirq", "Cirq"], ["openqasm", "OpenQASM"], ["python", "Python / NumPy"], ["blank", "Blank"]].map(([id, label]) =>
        <button key={id} type="button" className={`card hover`} style={{ padding: 12, textAlign: "left", borderColor: f.template === id ? "var(--accent)" : undefined }} aria-pressed={f.template === id} onClick={() => setF({ ...f, template: id })}>
          <div style={{ fontWeight: 600 }}>{label}</div><div className="meta">{id === "blank" ? "README only" : "Starter program"}</div></button>)}</div></Field>
      <Field label="Description (Markdown)"><textarea className="textarea" value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
      <div className="grid c2">
        <Field label="Visibility"><select className="select" value={f.visibility} onChange={(e) => setF({ ...f, visibility: e.target.value })}>
          <option value="workspace">Workspace members</option><option value="private">Private (owner + shared)</option><option value="organisation">Organisation</option></select></Field>
        <Field label="Tags" hint="Comma separated"><input className="input" value={f.tags} onChange={(e) => setF({ ...f, tags: e.target.value })} /></Field></div>
      <ErrorNotice error={err} /></div></Modal>;
}

function ImportModal({ onClose, onDone }: { onClose: () => void; onDone: (id: string) => void }) {
  const s = useSession(); const [file, setFile] = useState<File | null>(null); const [busy, setBusy] = useState(false); const [err, setErr] = useState<any>(null); const [res, setRes] = useState<any>(null);
  return <Modal title="Import project archive" onClose={onClose} footer={res ? <Button variant="primary" onClick={() => onDone(res.project_id)}>Open project</Button> : <><Button onClick={onClose}>Cancel</Button>
    <Button variant="primary" loading={busy} disabled={!file} onClick={async () => {
      setBusy(true); setErr(null);
      try { const buf = new Uint8Array(await file!.arrayBuffer()); let bin = ""; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
        setRes(await post("/projects/import", { workspace_id: s.workspace!.id, archive_base64: btoa(bin) })); } catch (e) { setErr(e); } finally { setBusy(false); }
    }}>Import</Button></>}>
    <div className="stack lg"><p className="muted">Import a <code>.qstudio.zip</code> exported from Q-Studio, or any ZIP with source files. Paths are validated; traversal, symbolic links and disallowed file types are rejected. Nothing is executed during import.</p>
      <input type="file" accept=".zip" onChange={(e) => setFile(e.target.files?.[0] || null)} aria-label="Archive file" />
      <ErrorNotice error={err} />
      {res && <div className="stack"><div className="notice ok">Imported {res.imported_files} file(s) and {res.imported_circuits} circuit(s).</div>
        {res.rejected.length > 0 && <div className="notice warn"><div><b>{res.rejected.length} entr{res.rejected.length === 1 ? "y was" : "ies were"} rejected:</b>
          <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>{res.rejected.slice(0, 20).map((r: any) => <li key={r.entry}><code>{r.entry}</code> — {r.reason}</li>)}</ul></div></div>}</div>}
    </div></Modal>;
}

export function Projects() {
  const s = useSession(); const nav = useNavigate(); const q = useSearch(); const toast = useToast();
  const [state, setState] = useState<"active" | "archived">("active"); const [search, setSearch] = useState("");
  const [creating, setCreating] = useState(q.get("new") === "1"); const [importing, setImporting] = useState(false); const [confirm, setConfirm] = useState<any>(null);
  const { data, error, loading, reload } = useAsync(() => s.workspace ? get("/projects", { workspace_id: s.workspace.id, state, q: search, limit: 200 }) : Promise.resolve({ projects: [] }), [s.workspace?.id, state, search]);
  useEffect(() => { if (q.get("new") === "1") setCreating(true); }, [q.get("new")]);
  const act = async (fn: () => Promise<any>, msg: string) => { try { await fn(); toast("ok", msg); reload(); } catch (e: any) { toast("err", e.message); } };
  return <div className="page">
    <div className="page-head"><div><h1>Projects</h1><p>{s.workspace?.name}</p></div>
      <div className="row"><Button icon={<LuUpload size={15} />} onClick={() => setImporting(true)}>Import</Button><Button variant="primary" icon={<LuPlus size={15} />} onClick={() => setCreating(true)}>New project</Button></div></div>
    {q.get("hint") && <div className="notice info" style={{ marginBottom: 16 }}>Open a project to use the {q.get("hint") === "editor" ? "code editor" : "circuit designer"}.</div>}
    <div className="row wrap" style={{ marginBottom: 16 }}>
      <div className="row" style={{ position: "relative" }}><LuSearch size={14} style={{ position: "absolute", left: 10, color: "var(--text-muted)" }} />
        <input className="input" style={{ paddingLeft: 30, width: 280 }} placeholder="Search name, description or tag" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search projects" /></div>
      <Seg value={state} onChange={setState} label="Project state" options={[{ id: "active", label: "Active" }, { id: "archived", label: "Archived" }]} /></div>
    <ErrorNotice error={error} onRetry={reload} />
    <Panel flush>{loading ? <div style={{ padding: 16 }}><SkeletonRows n={5} /></div> : !data?.projects.length ?
      <Empty icon={<LuFolder size={28} />} title={state === "archived" ? "No archived projects" : search ? "No matching projects" : "No projects yet"}
        action={state === "active" && !search ? <Button variant="primary" onClick={() => setCreating(true)}>Create project</Button> : undefined} /> :
      <table className="table"><thead><tr><th>Name</th><th>Framework</th><th>Tags</th><th>Owner</th><th>Last run</th><th>Updated</th><th /></tr></thead>
        <tbody>{data.projects.map((p: any) => <tr key={p.id} className="clickable" onClick={() => nav(`/app/projects/${p.id}`)}>
          <td><div style={{ fontWeight: 600 }}>{p.pinned && <LuStar size={12} className="accent" />} {p.name}</div><div className="meta truncate" style={{ maxWidth: 340 }}>{p.description}</div></td>
          <td><Badge>{p.framework}</Badge></td><td><div className="row wrap">{p.tags.map((t: string) => <Badge key={t}>{t}</Badge>)}</div></td>
          <td className="muted">{p.owner_name}</td><td className="meta">{ago(p.last_run_at)}</td><td className="meta">{ago(p.updated_at)}</td>
          <td onClick={(e) => e.stopPropagation()}><div className="row end">
            {state === "active" ? <>
              <Button size="sm" variant="ghost" icon={<LuStar size={14} />} aria-label={p.pinned ? "Unpin" : "Pin"} title={p.pinned ? "Unpin" : "Pin"} onClick={() => act(() => patch(`/projects/${p.id}`, { pinned: !p.pinned }), p.pinned ? "Unpinned" : "Pinned")} />
              <Button size="sm" variant="ghost" icon={<LuCopy size={14} />} aria-label="Duplicate" title="Duplicate" onClick={() => act(() => post(`/projects/${p.id}/duplicate`, {}), "Project duplicated")} />
              <Button size="sm" variant="ghost" icon={<LuArchive size={14} />} aria-label="Archive" title="Archive" onClick={() => act(() => post(`/projects/${p.id}/archive`), "Project archived")} /></> : <>
              <Button size="sm" icon={<LuRotateCcw size={14} />} onClick={() => act(() => post(`/projects/${p.id}/restore`), "Project restored")}>Restore</Button>
              <Button size="sm" variant="danger" icon={<LuTrash2 size={14} />} onClick={() => setConfirm(p)}>Delete</Button></>}
          </div></td></tr>)}</tbody></table>}</Panel>
    {creating && <NewProjectModal template={q.get("template") || undefined} onClose={() => setCreating(false)} />}
    {importing && <ImportModal onClose={() => setImporting(false)} onDone={(id) => nav(`/app/projects/${id}`)} />}
    {confirm && <Confirm title="Delete project" danger confirmLabel="Delete project" onClose={() => setConfirm(null)}
      message={<p>Delete <b>{confirm.name}</b>? The project, its files, circuits and results become inaccessible. This action is recorded in the audit log.</p>}
      onConfirm={async () => { await del(`/projects/${confirm.id}`); toast("ok", "Project deleted"); reload(); }} />}
  </div>;
}
