// Visual circuit designer: palette (click or drag), multi-qubit placement with explicit control/target,
// inspector with validated parameters and classical conditions, undo/redo, server validation,
// versioned save, code generation with fidelity, export and simulation.
import React, { useCallback, useEffect, useMemo, useState } from "react";
import { LuUndo2, LuRedo2, LuSave, LuPlay, LuTrash2, LuPlus, LuMinus, LuCopy, LuCode, LuDownload, LuChevronLeft, LuChevronRight, LuHistory } from "react-icons/lu";
import { download, get, post, put } from "../../lib/api";
import { Link, useNavigate } from "../../lib/router";
import { Badge, Button, ErrorNotice, FidelityBadge, Field, Kbd, Modal, Notice, Panel, Seg, SkeletonRows, Spinner, StatusBadge, Tabs, useAsync, useToast } from "../../components/ui";
import { CircuitView } from "../../circuit/CircuitView";
import { CircuitDoc, GateInfo, PALETTE, compact, evalParam, freeSymbols, fromQsir, newId, occupied, toQsir, fmtParam, Op } from "../../circuit/model";
import { CodeEditor } from "../../components/CodeEditor";
import { Histogram, BlochSphere } from "../../viz/quantum";
import { HardwareRunModal } from "../../components/HardwareRun";
import { useSession } from "../../lib/session";
import { followDocument, followRun } from "../../lib/copilotSession";
import { desktop } from "../../lib/desktop";
import { KnowledgeButton } from "../../components/KnowledgePanel";

const CONTROLS: Record<string, number> = { cx: 1, cy: 1, cz: 1, ch: 1, crx: 1, cry: 1, crz: 1, cp: 1, ccx: 2, cswap: 1 };
const TERMINAL = ["succeeded", "failed", "cancelled", "timed_out", "unknown"];

function useHistory(initial: CircuitDoc | null) {
  const [stack, setStack] = useState<{ past: CircuitDoc[]; present: CircuitDoc | null; future: CircuitDoc[] }>({ past: [], present: initial, future: [] });
  return {
    c: stack.present, reset: (c: CircuitDoc) => setStack({ past: [], present: c, future: [] }),
    set: (fn: (c: CircuitDoc) => CircuitDoc) => setStack((s) => s.present ? { past: [...s.past.slice(-99), s.present], present: compact(fn(s.present)), future: [] } : s),
    undo: () => setStack((s) => s.past.length ? { past: s.past.slice(0, -1), present: s.past[s.past.length - 1], future: [s.present!, ...s.future] } : s),
    redo: () => setStack((s) => s.future.length ? { past: [...s.past, s.present!], present: s.future[0], future: s.future.slice(1) } : s),
    canUndo: stack.past.length > 0, canRedo: stack.future.length > 0, dirtyCount: stack.past.length,
  };
}

export function CircuitDesigner({ circuitId }: { circuitId: string }) {
  const toast = useToast(); const nav = useNavigate(); const session = useSession();
  const { data, error, loading, setData } = useAsync(() => get(`/circuits/${circuitId}`), [circuitId]);
  const gates = useAsync(() => get("/gates"), []);
  const h = useHistory(null);
  const [selected, setSelected] = useState<string | null>(null); const [tool, setTool] = useState<string | null>(null);
  const [pending, setPending] = useState<{ gate: string; qubits: number[]; col: number } | null>(null);
  const [validation, setValidation] = useState<any>(null); const [saving, setSaving] = useState(false); const [savedHash, setSavedHash] = useState<string | null>(null);
  const [right, setRight] = useState<"inspect" | "code" | "run">("inspect"); const [codeTarget, setCodeTarget] = useState("qiskit"); const [code, setCode] = useState<any>(null);
  const [job, setJob] = useState<any>(null); const [result, setResult] = useState<any>(null); const [runCfg, setRunCfg] = useState({ shots: 1024, seed: "", backend: "statevector" }); const [hwOpen, setHwOpen] = useState(false);
  const [history, setHistory] = useState(false);
  const gmap: Record<string, GateInfo> = useMemo(() => Object.fromEntries((gates.data?.gates || []).map((g: GateInfo) => [g.name, g])), [gates.data]);

  useEffect(() => { if (data?.circuit) { h.reset(fromQsir(data.circuit.qsir)); setSavedHash(data.circuit.content_hash); } }, [data?.circuit?.id]);
  const c = h.c; const canEdit = data?.circuit?.project?.my_role !== "viewer";
  useEffect(() => {
    const key = `${session.user?.id || 'local'}:${session.workspace?.id || 'default'}`;
    if (job) followRun(key, {j:job,res:result,logs:[]});
    else if (c) followDocument(key, `Circuit Designer · ${c.name} (draft)`, JSON.stringify(toQsir(c)));
  }, [c,job,result,session.user?.id,session.workspace?.id]);
  const op = c?.ops.find((o) => o.id === selected) || null;

  // Server-side validation (authoritative QSIR rules) after each change.
  useEffect(() => {
    if (!c) return; const t = setTimeout(() => post("/circuits/validate", { qsir: toQsir(c) }).then(setValidation).catch(() => undefined), 250); return () => clearTimeout(t);
  }, [c]);
  useEffect(() => { if (right === "code" && c) post("/convert/circuit-to-code", { qsir: toQsir(c), target: codeTarget }).then(setCode).catch((e) => setCode({ error: e.message })); }, [right, codeTarget, c]);

  const arity = (g: string) => gmap[g]?.num_qubits ?? 1;
  const defaults = (g: string) => Array.from({ length: gmap[g]?.num_params || 0 }, () => (g === "u" ? 0 : "pi/2") as any);

  const place = useCallback((g: string, col: number, q: number) => {
    if (!c || !canEdit) return;
    if (g === "barrier") { h.set((x) => ({ ...x, ops: [...x.ops.map((o) => o.col >= col ? { ...o, col: o.col + 1 } : o), { id: newId(), gate: "barrier", qubits: Array.from({ length: x.num_qubits }, (_, i) => i), col }] })); return; }
    const n = arity(g);
    if (n === 1) {
      const fresh: Op = { id: newId(), gate: g, qubits: [q], col, params: defaults(g) };
      if (g === "measure") { fresh.clbits = [Math.min(q, Math.max(0, c.num_clbits - 1))]; if (!c.num_clbits) { toast("warn", "Add a classical bit first (+ c)"); return; } }
      // Occupied cell: insert a new time slot at this column (later operations shift right).
      h.set((x) => ({ ...x, ops: occupied(x, col, [q], undefined, g === "measure") ? [...x.ops.map((o) => o.col >= col ? { ...o, col: o.col + 1 } : o), fresh] : [...x.ops, fresh] }));
      setSelected(fresh.id); return;
    }
    // multi-qubit: collect qubits one click at a time (controls first, then targets)
    const p = pending && pending.gate === g ? pending : { gate: g, qubits: [], col };
    if (p.qubits.includes(q)) { toast("warn", "Control and target must be different qubits"); return; }
    const qs = [...p.qubits, q];
    if (qs.length < n) { setPending({ ...p, qubits: qs }); return; }
    const fresh: Op = { id: newId(), gate: g, qubits: qs, col: p.col, params: defaults(g) };
    h.set((x) => ({ ...x, ops: occupied(x, p.col, qs) ? [...x.ops.map((o) => o.col >= p.col ? { ...o, col: o.col + 1 } : o), fresh] : [...x.ops, fresh] }));
    setPending(null); setSelected(fresh.id);
  }, [c, pending, gmap, canEdit]);

  const update = (patch: Partial<Op>) => op && h.set((x) => ({ ...x, ops: x.ops.map((o) => o.id === op.id ? { ...o, ...patch } : o) }));
  const remove = () => { if (!op) return; h.set((x) => ({ ...x, ops: x.ops.filter((o) => o.id !== op.id) })); setSelected(null); };
  const move = (dc: number, dq = 0) => { if (!op || !c) return; const nq = op.qubits.map((q) => q + dq); if (nq.some((q) => q < 0 || q >= c.num_qubits)) return;
    const ncol = Math.max(0, op.col + dc); if (occupied(c, ncol, nq, op.id)) { h.set((x) => ({ ...x, ops: x.ops.map((o) => o.id === op.id ? { ...o, col: ncol, qubits: nq } : o.col >= ncol && o.id !== op.id ? { ...o, col: o.col + 1 } : o) })); }
    else update({ col: ncol, qubits: nq }); };

  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input,textarea,select")) return; const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key.toLowerCase() === "z" && !e.shiftKey) { e.preventDefault(); h.undo(); }
      else if (mod && (e.key.toLowerCase() === "y" || (e.shiftKey && e.key.toLowerCase() === "z"))) { e.preventDefault(); h.redo(); }
      else if (mod && e.key.toLowerCase() === "s") { e.preventDefault(); save(); }
      else if (e.key === "Delete" || e.key === "Backspace") { if (op) { e.preventDefault(); remove(); } }
      else if (e.key === "Escape") { setPending(null); setTool(null); setSelected(null); }
      else if (op && e.key === "ArrowLeft") { e.preventDefault(); move(-1); } else if (op && e.key === "ArrowRight") { e.preventDefault(); move(1); }
      else if (op && e.key === "ArrowUp") { e.preventDefault(); move(0, -1); } else if (op && e.key === "ArrowDown") { e.preventDefault(); move(0, 1); }
    };
    window.addEventListener("keydown", on); return () => window.removeEventListener("keydown", on);
  });

  const save = async () => {
    if (!c || !data || !validation?.valid) { if (validation && !validation.valid) toast("err", "Fix validation errors before saving"); return; }
    setSaving(true);
    try { const r = await put(`/circuits/${circuitId}`, { qsir: toQsir(c), base_version: data.circuit.version, name: c.name, message: "Edited in designer" });
      setData({ circuit: { ...data.circuit, ...r.circuit, project: data.circuit.project } }); setSavedHash(r.circuit.content_hash); toast("ok", r.unchanged ? "No changes to save" : `Saved version ${r.circuit.version}`);
    } catch (e: any) { toast("err", e.message); } finally { setSaving(false); }
  };

  const run = async () => {
    if (!c || !data) return; setRight("run"); setResult(null);
    try { const r = await post(`/projects/${data.circuit.project_id}/jobs`, { kind: "circuit", qsir: toQsir(c), backend: runCfg.backend, shots: Number(runCfg.shots), seed: runCfg.seed ? Number(runCfg.seed) : undefined, experiment_name: `Designer · ${c.name}` });
      setJob(r.job);
      const poll = async () => { const j = (await get(`/jobs/${r.job.id}`)).job; setJob(j); if (TERMINAL.includes(j.status)) { if (j.status === "succeeded") setResult((await get(`/jobs/${r.job.id}/result`)).result); else toast("err", j.error_message || j.status); } else setTimeout(poll, 400); };
      poll();
    } catch (e: any) { toast("err", e.message); }
  };

  if (loading || gates.loading) return <div className="page"><SkeletonRows n={6} /></div>;
  if (error) return <div className="page"><ErrorNotice error={error} /></div>;
  if (!c) return null;
  const dirty = validation?.content_hash && savedHash && validation.content_hash !== savedHash;
  const params = Object.keys(c.parameters || {});
  const symbols = Array.from(new Set<string>(c.ops.flatMap((o) => (o.params || []).flatMap(freeSymbols))));
  const unbound = symbols.filter((s) => !(s in (c.parameters || {})));

  return <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
    <div className="row between wrap" style={{ padding: "8px 16px", borderBottom: "1px solid var(--border)", background: "var(--panel)", gap: 8 }}>
      <div className="row"><Link to={`/app/projects/${data.circuit.project_id}/circuits`} className="meta">{data.circuit.project.name}</Link><span className="meta">/</span>
        <input className="input" style={{ width: 220, height: 30, fontWeight: 600 }} value={c.name} aria-label="Circuit name" onChange={(e) => h.set((x) => ({ ...x, name: e.target.value }))} disabled={!canEdit} />
        <Badge>v{data.circuit.version}</Badge>{dirty && <Badge tone="warn">unsaved</Badge>}
        {validation && (validation.valid ? <Badge tone="ok">valid</Badge> : <Badge tone="err">invalid</Badge>)}</div>
      <div className="row">
        <Button size="sm" variant="ghost" icon={<LuUndo2 size={14} />} disabled={!h.canUndo} onClick={h.undo} aria-label="Undo (Ctrl+Z)" title="Undo (Ctrl+Z)" />
        <Button size="sm" variant="ghost" icon={<LuRedo2 size={14} />} disabled={!h.canRedo} onClick={h.redo} aria-label="Redo (Ctrl+Shift+Z)" title="Redo" />
        <Button size="sm" icon={<LuHistory size={14} />} onClick={() => setHistory(true)}>History</Button>
        <ExportMenu circuitId={circuitId} name={c.name} />
        <KnowledgeButton kind="circuit" label="Knowledge" context={{ circuit_id: circuitId, ...(selected && !dirty ? { selected_gate_index: (toQsir(c).operations as any[]).findIndex((o: any) => o.id === selected) } : {}) }} />
        <Button size="sm" icon={<LuPlay size={14} />} onClick={run}>Simulate</Button>
        <Button size="sm" variant="primary" icon={<LuSave size={14} />} loading={saving} disabled={!canEdit} onClick={save}>Save</Button></div>
    </div>
    <div className="designer" style={{ flex: 1, minHeight: 0 }}>
      <aside className="palette" aria-label="Gate palette">
        <div className="stack lg">
          <div className="stack"><span className="label">Register</span>
            <div className="row wrap">
              <Button size="sm" icon={<LuPlus size={12} />} onClick={() => h.set((x) => ({ ...x, num_qubits: Math.min(24, x.num_qubits + 1) }))}>q</Button>
              <Button size="sm" icon={<LuMinus size={12} />} onClick={() => { if (c.ops.some((o) => o.qubits.includes(c.num_qubits - 1))) toast("warn", `q${c.num_qubits - 1} is in use`); else if (c.num_qubits > 1) h.set((x) => ({ ...x, num_qubits: x.num_qubits - 1 })); }}>q</Button>
              <Button size="sm" icon={<LuPlus size={12} />} onClick={() => h.set((x) => ({ ...x, num_clbits: x.num_clbits + 1 }))}>c</Button>
              <Button size="sm" icon={<LuMinus size={12} />} onClick={() => { const b = c.num_clbits - 1; if (c.ops.some((o) => o.clbits?.includes(b) || o.condition?.clbits.includes(b))) toast("warn", `c[${b}] is in use`); else if (b >= 0) h.set((x) => ({ ...x, num_clbits: b })); }}>c</Button></div>
            <span className="meta">{c.num_qubits} qubits · {c.num_clbits} classical bits</span>
            <Button size="sm" onClick={() => h.set((x) => { const ms = Array.from({ length: x.num_qubits }, (_, q) => q); const col = Math.max(0, ...x.ops.map((o) => o.col + 1));
              return { ...x, num_clbits: Math.max(x.num_clbits, x.num_qubits), ops: [...x.ops, ...ms.map((q) => ({ id: newId(), gate: "measure", qubits: [q], clbits: [q], col: col + q }))] }; })}>Measure all</Button></div>
          {PALETTE.map((grp) => <div key={grp.title} className="stack"><span className="label">{grp.title}</span>
            <div className="gates">{grp.gates.filter((g) => gmap[g] || g === "barrier").map((g) => <button key={g} className="gate-btn" aria-pressed={tool === g} draggable
              title={`${gmap[g]?.description || g}${gmap[g]?.num_qubits > 1 ? ` — click ${gmap[g].num_controls ? "control(s) then target" : "each qubit"}` : ""}`}
              onDragStart={(e) => e.dataTransfer.setData("text/x-qstudio-gate", g)} onClick={() => { setTool(tool === g ? null : g); setPending(null); }}>{gmap[g]?.label || g}</button>)}</div></div>)}
          <div className="meta">Click a gate, then click a wire cell. Drag gates onto the canvas or drag placed gates to move them. <Kbd>Del</Kbd> removes, arrows move, <Kbd>Esc</Kbd> cancels.</div>
        </div></aside>
      <section className="canvas-wrap" onClick={() => !tool && setSelected(null)}>
        {pending && <div className="notice info" role="status" style={{ position: "absolute", right: 12, bottom: 12, zIndex: 4, maxWidth: 520 }}>Placing <b>{pending.gate.toUpperCase()}</b>: selected {pending.qubits.map((q, i) => `${i < (CONTROLS[pending.gate] || 0) ? "control" : "target"} q${q}`).join(", ")} — click the {pending.qubits.length < (CONTROLS[pending.gate] || 0) ? "next control" : "target"} qubit. <Kbd>Esc</Kbd> cancels.</div>}
        <div style={{ padding: 16 }} onClick={(e) => e.stopPropagation()}>
          <CircuitView c={c} interactive selected={selected} pending={pending}
            onCell={(col, q) => { if (tool) place(tool, pending?.col ?? col, q); else setSelected(null); }}
            onSelect={(id) => { setSelected(id); setRight("inspect"); }} onDropGate={(g, col, q) => place(g, col, q)}
            onMoveOp={(id, col, q) => h.set((x) => { const o = x.ops.find((k) => k.id === id)!; const dq = q - Math.min(...o.qubits); const nq = o.qubits.map((k) => k + dq);
              if (nq.some((k) => k < 0 || k >= x.num_qubits)) return x; const clash = occupied(x, col, nq, id);
              return { ...x, ops: x.ops.map((k) => k.id === id ? { ...k, col, qubits: nq } : clash && k.col >= col ? { ...k, col: k.col + 1 } : k) }; })} />
        </div>
        {validation && !validation.valid && <div style={{ padding: "0 16px" }}><Notice tone="err">{validation.error}</Notice></div>}
        {validation?.valid && <div className="row wrap" style={{ padding: "0 16px 16px" }}><Badge>depth {validation.metrics.depth}</Badge><Badge>{validation.metrics.size} ops</Badge>
          <Badge>{validation.metrics.two_qubit_gates} two-qubit</Badge><Badge>T-count {validation.metrics.t_count}</Badge>{validation.metrics.dynamic && <Badge tone="info">dynamic (mid-circuit / feed-forward)</Badge>}
          {validation.warnings.map((w: any, i: number) => <Badge key={i} tone="warn">{w.message}</Badge>)}</div>}
      </section>
      <aside className="inspector">
        <Tabs value={right} onChange={setRight} tabs={[{ id: "inspect", label: "Inspector" }, { id: "code", label: <span className="row"><LuCode size={13} />Code</span> }, { id: "run", label: "Results" }]} />
        <div style={{ padding: 16 }}>
          {right === "inspect" && (op ? <OpInspector op={op} c={c} info={gmap[op.gate]} update={update} remove={remove} move={move}
            duplicate={() => { const d = { ...op, id: newId(), col: op.col + 1 }; h.set((x) => ({ ...x, ops: [...x.ops.map((o) => o.col > op.col ? { ...o, col: o.col + 1 } : o), d] })); setSelected(d.id); }} /> :
            <div className="stack lg"><span className="muted">Select an operation to edit it.</span>
              <Panel title="Parameters">{symbols.length ? <div className="stack">{symbols.map((s) => <Field key={s} label={s} hint={unbound.includes(s) ? "Unbound — required before simulation" : undefined}>
                <input className="input mono" value={c.parameters[s] ?? ""} placeholder="value (radians)" onChange={(e) => { const v = evalParam(e.target.value); h.set((x) => {
                  const p = { ...x.parameters }; if (v === null) delete p[s]; else p[s] = v; return { ...x, parameters: p }; }); }} /></Field>)}</div>
                : <span className="meta">Use symbols such as <code>theta</code> in gate parameters to create circuit parameters.</span>}
                {params.filter((p) => !symbols.includes(p)).length > 0 && <div className="meta">Unused: {params.filter((p) => !symbols.includes(p)).join(", ")}</div>}</Panel></div>)}
          {right === "code" && <div className="stack">
            <select className="select" value={codeTarget} onChange={(e) => setCodeTarget(e.target.value)} aria-label="Target framework">
              {[["qiskit", "Qiskit"], ["cirq", "Cirq"], ["pennylane", "PennyLane"], ["openqasm2", "OpenQASM 2"], ["openqasm3", "OpenQASM 3"], ["qsir", "QSIR (JSON)"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
            {code?.error ? <Notice tone="err">{code.error}</Notice> : code ? <>
              <div className="row wrap"><FidelityBadge fidelity={code.fidelity} />{code.warnings.map((w: any, i: number) => <Badge key={i} tone="warn">{w.message}</Badge>)}</div>
              {code.assumptions.map((a: string, i: number) => <div key={i} className="meta">• {a}</div>)}
              <div style={{ height: 360, display: "flex", border: "1px solid var(--border)", borderRadius: 6, overflow: "hidden" }}>
                <CodeEditor value={code.code} onChange={() => undefined} readOnly language={code.language === "openqasm" ? "openqasm" : code.language === "json" ? "json" : "python"} /></div>
              <div className="row"><Button size="sm" icon={<LuCopy size={13} />} onClick={() => { navigator.clipboard.writeText(code.code); toast("ok", "Copied"); }}>Copy</Button>
                <Button size="sm" onClick={async () => { try { await put(`/projects/${data.circuit.project_id}/file`, { path: `circuits/${code.filename}`, content: code.code }); toast("ok", `Saved circuits/${code.filename}`); }
                  catch (e: any) { if (e.code === "revision_conflict") toast("warn", "File exists; open it in the editor to update"); else toast("err", e.message); } }}>Save to project</Button></div></> : <Spinner />}
          </div>}
          {right === "run" && <div className="stack lg">
            <div className="grid c2"><Field label="Shots"><input className="input mono" type="number" value={runCfg.shots} onChange={(e) => setRunCfg({ ...runCfg, shots: Number(e.target.value) })} /></Field>
              <Field label="Seed"><input className="input mono" placeholder="random" value={runCfg.seed} onChange={(e) => setRunCfg({ ...runCfg, seed: e.target.value.replace(/\D/g, "") })} /></Field></div>
            <Seg value={runCfg.backend} onChange={(v) => setRunCfg({ ...runCfg, backend: v })} options={[{ id: "statevector", label: "Statevector" }, { id: "density_matrix", label: "Density matrix" }]} />
            <Button variant="primary" icon={<LuPlay size={14} />} onClick={run} disabled={!!job && !TERMINAL.includes(job.status) || !!unbound.length}>Simulate</Button>
            {!desktop && <Button onClick={() => setHwOpen(true)} disabled={!!unbound.length || !validation?.valid}>Run on hardware…</Button>}
            {unbound.length > 0 && <Notice tone="warn">Bind parameters {unbound.join(", ")} first.</Notice>}
            {job && <div className="row"><StatusBadge status={job.status} />{job.runtime_ms != null && <span className="meta">{Number(job.runtime_ms).toFixed(1)} ms</span>}
              <Link className="link meta" to={`/app/projects/${data.circuit.project_id}/jobs/${job.id}`}>Full results</Link></div>}
            {job && !TERMINAL.includes(job.status) && <Spinner label="Simulating…" />}
            {result?.result && <>{result.result.counts && <Histogram counts={result.result.counts} probabilities={result.result.probabilities} maxBars={16} />}
              {result.result.qubit_states?.length > 0 && <BlochSphere states={result.result.qubit_states} size={240} />}</>}
          </div>}
        </div></aside>
    </div>
    {history && <VersionHistory circuitId={circuitId} onClose={() => setHistory(false)} onLoad={(q) => { h.set(() => fromQsir(q)); setHistory(false); toast("info", "Version loaded into the editor — save to make it current"); }} />}
    {hwOpen && <HardwareRunModal projectId={data.circuit.project_id} qsir={toQsir(c)} name={c.name} onClose={() => setHwOpen(false)} />}
  </div>;
}

function OpInspector({ op, c, info, update, remove, move, duplicate }: { op: Op; c: CircuitDoc; info?: GateInfo; update: (p: Partial<Op>) => void; remove: () => void; move: (dc: number, dq?: number) => void; duplicate: () => void }) {
  const nC = CONTROLS[op.gate] || 0;
  const setQubit = (i: number, q: number) => { const qs = [...op.qubits]; qs[i] = q; update({ qubits: qs }); };
  return <div className="stack lg">
    <div className="row between"><div><div style={{ fontWeight: 600, fontSize: 15 }}>{info?.label || op.gate.toUpperCase()} <span className="meta mono">{op.gate}</span></div><div className="meta">{info?.description}</div></div>
      <div className="row"><Button size="sm" variant="ghost" icon={<LuChevronLeft size={14} />} aria-label="Move left" onClick={() => move(-1)} /><Button size="sm" variant="ghost" icon={<LuChevronRight size={14} />} aria-label="Move right" onClick={() => move(1)} /></div></div>
    <div className="stack">{op.qubits.map((q, i) => <Field key={i} label={op.gate === "barrier" ? `Qubit ${i}` : i < nC ? `Control ${nC > 1 ? i + 1 : ""}` : op.qubits.length > 1 ? `Target ${i - nC + 1}` : "Qubit"}>
      <select className="select" value={q} onChange={(e) => setQubit(i, Number(e.target.value))}>{Array.from({ length: c.num_qubits }, (_, k) => <option key={k} value={k} disabled={op.qubits.includes(k) && k !== q}>q{k}</option>)}</select></Field>)}</div>
    {(info?.param_names || []).map((pn, i) => { const raw = op.params?.[i] ?? ""; const val = evalParam(raw as any, c.parameters); const syms = freeSymbols(raw as any);
      return <Field key={pn} label={`${pn} (radians)`} error={raw !== "" && val === null && !syms.length ? "Invalid expression" : null}
        hint={val !== null ? `= ${val.toFixed(6)} rad (${fmtParam(val)})` : syms.length ? `symbolic: ${syms.join(", ")}` : "e.g. pi/4, 0.5, theta"}>
        <input className="input mono" value={String(raw)} onChange={(e) => { const ps = [...(op.params || [])]; const t = e.target.value; ps[i] = /^-?\d*\.?\d+(e-?\d+)?$/.test(t.trim()) ? Number(t) : t; update({ params: ps }); }} /></Field>; })}
    {op.gate === "measure" && <Field label="Classical bit"><select className="select" value={op.clbits?.[0] ?? 0} onChange={(e) => update({ clbits: [Number(e.target.value)] })}>
      {Array.from({ length: c.num_clbits }, (_, k) => <option key={k} value={k}>c[{k}]</option>)}</select></Field>}
    {op.gate !== "barrier" && op.gate !== "measure" && c.num_clbits > 0 && <Field label="Classical condition" hint="Apply only if the selected classical bit equals the value (feed-forward)">
      <div className="row"><select className="select" value={op.condition ? op.condition.clbits[0] : ""} onChange={(e) => update({ condition: e.target.value === "" ? null : { clbits: [Number(e.target.value)], value: op.condition?.value ?? 1 } })}>
        <option value="">none</option>{Array.from({ length: c.num_clbits }, (_, k) => <option key={k} value={k}>c[{k}]</option>)}</select>
        {op.condition && <select className="select" style={{ width: 80 }} value={op.condition.value} onChange={(e) => update({ condition: { ...op.condition!, value: Number(e.target.value) } })}><option value={1}>= 1</option><option value={0}>= 0</option></select>}</div></Field>}
    {info?.matrix && <details><summary className="meta" style={{ cursor: "pointer" }}>Unitary matrix</summary><table className="table" style={{ marginTop: 6 }}><tbody>{info.matrix.map((row, i) => <tr key={i}>{row.map(([re, im], j) =>
      <td key={j} className="num">{Math.abs(re) < 1e-12 && Math.abs(im) < 1e-12 ? "0" : `${re ? re.toFixed(3) : ""}${im ? `${im >= 0 && re ? "+" : ""}${im.toFixed(3)}i` : ""}`}</td>)}</tr>)}</tbody></table></details>}
    <div className="row"><Button size="sm" icon={<LuCopy size={13} />} onClick={duplicate}>Duplicate</Button><Button size="sm" variant="danger" icon={<LuTrash2 size={13} />} onClick={remove}>Delete</Button></div>
  </div>;
}

function ExportMenu({ circuitId, name }: { circuitId: string; name: string }) {
  const [open, setOpen] = useState(false); const toast = useToast();
  const go = async (format: string) => { setOpen(false); try { const r = await download(`/circuits/${circuitId}/export`, { format }, `${name}.${format}`); if (r.fidelity && r.fidelity !== "exact") toast("warn", `Exported with fidelity: ${r.fidelity}`); } catch (e: any) { toast("err", e.message); } };
  return <div style={{ position: "relative" }}><Button size="sm" icon={<LuDownload size={14} />} onClick={() => setOpen(!open)} aria-haspopup="menu">Export</Button>
    {open && <div className="menu" role="menu" style={{ right: 0, top: 34 }} onMouseLeave={() => setOpen(false)}>
      {[["qsir", "QSIR JSON"], ["openqasm2", "OpenQASM 2"], ["openqasm3", "OpenQASM 3"], ["qiskit", "Qiskit (.py)"], ["cirq", "Cirq (.py)"], ["pennylane", "PennyLane (.py)"], ["svg", "Diagram SVG"], ["png", "Diagram PNG"], ["pdf", "Diagram PDF"]].map(([f, l]) =>
        <button key={f} role="menuitem" onClick={() => go(f)}>{l}</button>)}</div>}</div>;
}

function VersionHistory({ circuitId, onClose, onLoad }: { circuitId: string; onClose: () => void; onLoad: (q: any) => void }) {
  const { data, loading } = useAsync(() => get(`/circuits/${circuitId}/versions`), [circuitId]);
  return <Modal title="Circuit version history" onClose={onClose} wide>{loading ? <SkeletonRows /> : <table className="table"><thead><tr><th>Version</th><th>Message</th><th className="num">Ops</th><th>Author</th><th>Hash</th><th /></tr></thead>
    <tbody>{data.versions.map((v: any) => <tr key={v.version}><td className="num">v{v.version}</td><td>{v.message}</td><td className="num">{v.operations}</td><td>{v.author}</td><td className="mono meta">{v.content_hash.slice(7, 19)}</td>
      <td><Button size="sm" onClick={async () => onLoad((await get(`/circuits/${circuitId}/versions/${v.version}`)).version.qsir)}>Load</Button></td></tr>)}</tbody></table>}</Modal>;
}
