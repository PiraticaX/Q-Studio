// Knowledge Copilot UI: contextual action chips, documentation search and structured, sourced answers.
// Fully local — every answer comes from the server's deterministic composer; nothing is generated in the browser.
import React, { useState } from "react";
import { LuBookOpen, LuSearch, LuThumbsUp, LuThumbsDown, LuLibrary } from "react-icons/lu";
import { get, post } from "../lib/api";
import { Link } from "../lib/router";
import { useSession } from "../lib/session";
import { neuralPhrase, neuralChat, type LocalChatMessage } from "../lib/neuralPhrase";
import { installedPhraseModel, phraseSummary } from "../lib/phrasing";
import { deviceModelEnabled, selectReading, type Evidence } from "../lib/deviceModel";
import { Badge, Button, Empty, ErrorNotice, Modal, Notice, Panel, Spinner, useToast } from "./ui";

export type KContext = { project_id?: string; circuit_id?: string; job_id?: string; job_ids?: string[]; experiment_id?: string;
  file_id?: string; diagnostic_id?: string; selected_gate_index?: number; provider_id?: string; backend?: string; credential_id?: string };
export type Chip = { label: string; intent: string; extra?: Partial<KContext> };

export const CHIPS: Record<string, Chip[]> = {
  circuit: [{ label: "Explain circuit", intent: "EXPLAIN_CIRCUIT" }, { label: "Explain selected gate", intent: "EXPLAIN_GATE" },
    { label: "Check backend compatibility", intent: "CHECK_BACKEND_COMPATIBILITY" }, { label: "Explain conversion diagnostics", intent: "EXPLAIN_DIAGNOSTIC" },
    { label: "Find related algorithm", intent: "FIND_ALGORITHM_TEMPLATE" }],
  job: [{ label: "Diagnose this run", intent: "DIAGNOSE_JOB" }, { label: "Explain status timeline", intent: "DIAGNOSE_JOB" },
    { label: "Explain this error code", intent: "DIAGNOSE_JOB" }, { label: "Show retry guidance", intent: "DIAGNOSE_JOB" },
    { label: "Open result provenance", intent: "EXPLAIN_RESULT" }],
  result: [{ label: "Explain results", intent: "EXPLAIN_RESULT" }, { label: "Explain histogram", intent: "EXPLAIN_RESULT" },
    { label: "Compare with another run", intent: "COMPARE_RUNS" }, { label: "Explain warnings", intent: "EXPLAIN_DIAGNOSTIC" },
    { label: "Export help", intent: "EXPORT_HELP" }],
  experiment: [{ label: "Explain experiment registry", intent: "FIND_DOCUMENTATION" }, { label: "Compare selected runs", intent: "COMPARE_RUNS" },
    { label: "Explain reproducibility metadata", intent: "FIND_DOCUMENTATION" }, { label: "Open report guide", intent: "EXPORT_HELP" }],
  provider: [{ label: "Explain this backend", intent: "CHECK_BACKEND_COMPATIBILITY" }, { label: "Check circuit compatibility", intent: "CHECK_BACKEND_COMPATIBILITY" },
    { label: "Explain provider credentials", intent: "PROVIDER_HELP" }, { label: "Explain hardware cost notice", intent: "PROVIDER_HELP" }],
  file: [{ label: "Explain conversion diagnostics", intent: "EXPLAIN_DIAGNOSTIC" }, { label: "What does the fidelity label mean?", intent: "FIND_DOCUMENTATION" }],
  none: [{ label: "Search Q-Studio documentation", intent: "FIND_DOCUMENTATION" }, { label: "Show algorithm templates", intent: "FIND_ALGORITHM_TEMPLATE" },
    { label: "Provider support overview", intent: "CHECK_BACKEND_COMPATIBILITY" }],
};
// Chip text doubles as the deterministic query for documentation intents.
const CHIP_QUERY: Record<string, string> = { "Explain experiment registry": "experiment registry", "Explain reproducibility metadata": "reproducibility metadata",
  "Open report guide": "pdf report", "Export help": "export formats", "Explain provider credentials": "provider credentials",
  "Explain hardware cost notice": "hardware cost estimate budget", "What does the fidelity label mean?": "conversion fidelity",
  "Search Q-Studio documentation": "", "Explain this error code": "", "Show algorithm templates": "" };

// Renders ⟦highlight⟧ markers from the server as <mark> without interpreting any HTML.
export function Highlight({ text }: { text?: string | null }) {
  if (!text) return null;
  const parts = text.split(/(⟦[^⟧]*⟧)/g);
  return <>{parts.map((p, i) => p.startsWith("⟦") ? <mark key={i} style={{ background: "var(--elevated)", color: "var(--text-primary)", fontWeight: 600, padding: "0 2px", borderRadius: 3 }}>{p.slice(1, -1)}</mark> : <React.Fragment key={i}>{p}</React.Fragment>)}</>;
}

// Minimal, safe Markdown subset (headings, lists, tables, code, bold) rendered as React elements.
function inline(s: string): React.ReactNode[] {
  return s.split(/(`[^`]+`|\*\*[^*]+\*\*)/g).map((p, i) => p.startsWith("`") ? <code key={i}>{p.slice(1, -1)}</code>
    : p.startsWith("**") ? <b key={i}>{p.slice(2, -2)}</b> : <React.Fragment key={i}>{p}</React.Fragment>);
}
export function SafeMarkdown({ text }: { text: string }) {
  const blocks = text.split(/\n\s*\n/);
  return <div className="prose">{blocks.map((b, i) => {
    const lines = b.split("\n");
    if (/^#{1,3} /.test(b)) return <h3 key={i}>{inline(b.replace(/^#{1,3} /, ""))}</h3>;
    if (lines.every((l) => /^\s*([-*]|\d+\.) /.test(l))) return <ul key={i}>{lines.map((l, k) => <li key={k}>{inline(l.replace(/^\s*([-*]|\d+\.) /, ""))}</li>)}</ul>;
    if (lines.length > 1 && lines.every((l) => l.trim().startsWith("|"))) {
      const rows = lines.filter((l) => !/^\s*\|[\s:-|]+\|\s*$/.test(l)).map((l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim()));
      return <table key={i} className="table"><thead><tr>{rows[0].map((c, k) => <th key={k}>{inline(c)}</th>)}</tr></thead>
        <tbody>{rows.slice(1).map((r, k) => <tr key={k}>{r.map((c, m) => <td key={m}>{inline(c)}</td>)}</tr>)}</tbody></table>;
    }
    if (b.startsWith("```")) return <pre key={i} className="console">{b.replace(/^```\w*\n?|```$/g, "")}</pre>;
    return <p key={i}>{inline(b)}</p>;
  })}</div>;
}

function val(v: any): React.ReactNode {
  if (v === null || v === undefined || v === "") return <span className="meta">—</span>;
  if (Array.isArray(v)) return v.join(" – ");
  if (typeof v === "object") return <span className="mono meta">{JSON.stringify(v)}</span>;
  return String(v);
}
const CONF: Record<string, any> = { verified: "ok", partial: "warn", unavailable: undefined, unsupported: "warn" };

export function ResponseView({ r, onIntent, onArticle, workspaceId }: { r: any; onIntent: (intent: string) => void; onArticle: (slug: string) => void; workspaceId?: string }) {
  const toast = useToast(); const [voted, setVoted] = useState<boolean | null>(null);
  const vote = async (helpful: boolean) => { try { await post("/knowledge-copilot/feedback", { response_kind: r.intent, helpful, document_slug: r.related_articles?.[0]?.slug || r.search?.results?.[0]?.slug || undefined, workspace_id: workspaceId }); setVoted(helpful); } catch (e: any) { toast("err", e.message); } };
  return <section className="stack lg" aria-live="polite" aria-label="Knowledge Copilot answer">
    <div className="stack"><div className="row wrap"><h2 style={{ margin: 0 }}>{r.title}</h2><Badge tone={CONF[r.confidence]}>{r.confidence}</Badge><span className="meta">{r.intent.replace(/_/g, " ").toLowerCase()}</span></div>
      <p className="muted" style={{ margin: 0 }}>{r.summary}</p></div>
    {r.warnings?.length > 0 && <Notice tone="warn"><ul style={{ margin: 0, paddingLeft: 18 }}>{r.warnings.map((w: string, i: number) => <li key={i}>{w}</li>)}</ul></Notice>}
    {r.facts?.length > 0 && <Panel title="Verified facts" flush><table className="table"><tbody>{r.facts.map((f: any, i: number) =>
      <tr key={i}><td>{f.label}</td><td className={typeof f.value === "string" && f.value.startsWith("sha256:") ? "mono meta" : undefined}>{val(f.value)}</td><td className="meta">{f.source_label}</td></tr>)}</tbody></table></Panel>}
    {r.sections?.map((s: any, i: number) => <Panel key={i} title={s.title} flush>
      <table className="table"><tbody>{s.rows.map((row: any, k: number) => <tr key={k}>
        <td>{row.href ? <Link className="link" to={row.href}>{row.label}</Link> : <span className={row.label?.match?.(/^[01]+$|→/) ? "mono" : undefined}>{val(row.label)}</span>}
          {row.code && <div className="mono meta">{row.code}{row.line != null ? ` · line ${row.line}` : ""}{row.severity ? ` · ${row.severity}` : ""}</div>}</td>
        <td>{row.role ?? row.reason ?? row.value ?? row.summary ? <>{val(row.role ?? row.reason ?? row.value)}{row.context && <div className="meta">{row.context}</div>}
          {row.condition && <div className="meta">{row.condition}</div>}{row.message && <div className="meta">{row.message}</div>}
          {row.frequency != null && <div className="meta">frequency {row.frequency} · 95% CI [{row.ci95.join(", ")}]{row.exact_probability != null ? ` · exact ${row.exact_probability}` : ""}</div>}
          {row.inputs && <div className="meta">inputs: {row.inputs} · {row.limitations}</div>}
          {row.note && <div className="meta">{row.note}</div>}</> : Object.entries(row).filter(([k]) => !["label", "source", "article", "href"].includes(k) && row[k] != null).map(([k, v]) => <div key={k} className="meta">{k.replace(/_/g, " ")}: {val(v)}</div>)}</td>
        <td className="row end">{row.article && <Button size="sm" variant="ghost" icon={<LuBookOpen size={13} />} aria-label={`Open article ${row.article}`} onClick={() => onArticle(row.article)} />}
          {row.id && /^[uwgv]\d+$/.test(row.id) && <Button size="sm" onClick={() => onIntent(`EXPLAIN_DIAGNOSTIC:${row.id}`)}>Explain</Button>}
          {typeof row.index === "number" && <Button size="sm" variant="ghost" onClick={() => onIntent(`EXPLAIN_GATE:${row.index}`)} aria-label={`Explain operation ${row.index}`}>Explain</Button>}</td></tr>)}</tbody></table>
      <div className="meta" style={{ padding: "8px 12px" }}>{s.source_label}{s.note ? ` · ${s.note}` : ""}</div></Panel>)}
    {r.search?.results?.length > 0 && <Panel title="Matching articles" flush><table className="table"><tbody>{r.search.results.map((a: any) =>
      <tr key={a.slug} className="clickable" onClick={() => onArticle(a.slug)}><td><div style={{ fontWeight: 600 }}>{a.title}</div><div className="meta"><Highlight text={a.highlight || a.summary} /></div></td>
        <td><Badge>{a.category}</Badge></td><td className="meta">{a.source_path} · v{a.product_version}</td></tr>)}</tbody></table></Panel>}
    {r.limitations?.length > 0 && <Panel title="Limitations"><ul style={{ margin: 0, paddingLeft: 18 }}>{r.limitations.map((l: string, i: number) => <li key={i} className="meta">{l}</li>)}</ul></Panel>}
    {r.recommended_actions?.length > 0 && <div className="row wrap" role="group" aria-label="Next actions">{r.recommended_actions.map((a: any, i: number) =>
      a.href ? <Link key={i} className="btn sm" to={a.href} title={a.note || undefined}>{a.label}{a.manual ? " (manual)" : ""}</Link>
        : a.kind === "intent" ? <Button key={i} size="sm" onClick={() => onIntent(a.note)}>{a.label}</Button>
        : <Button key={i} size="sm" onClick={() => onIntent(`SUGGEST:${a.label}`)}>{a.label}</Button>)}</div>}
    {(r.sources?.length > 0 || r.related_articles?.length > 0) && <div className="grid c2">
      {r.sources?.length > 0 && <Panel title="Evidence"><ul style={{ margin: 0, paddingLeft: 18 }}>{r.sources.map((s: any, i: number) =>
        <li key={i}><b>{s.label}</b> <span className="meta">{s.href ? <Link className="link" to={s.href}>{s.ref}</Link> : s.ref}</span></li>)}</ul></Panel>}
      {r.related_articles?.length > 0 && <Panel title="Related articles"><ul style={{ margin: 0, paddingLeft: 18 }}>{r.related_articles.map((a: any) =>
        <li key={a.slug}><button className="link" style={{ background: "none", border: 0, padding: 0, cursor: "pointer" }} onClick={() => onArticle(a.slug)}>{a.title}</button><div className="meta">{a.summary}</div></li>)}</ul></Panel>}</div>}
    <div className="row" role="group" aria-label="Was this helpful?"><span className="meta">Was this helpful?</span>
      <Button size="sm" variant={voted === true ? "primary" : "ghost"} icon={<LuThumbsUp size={13} />} aria-label="Helpful" aria-pressed={voted === true} disabled={voted !== null} onClick={() => vote(true)} />
      <Button size="sm" variant={voted === false ? "primary" : "ghost"} icon={<LuThumbsDown size={13} />} aria-label="Not helpful" aria-pressed={voted === false} disabled={voted !== null} onClick={() => vote(false)} />
      {voted !== null && <span className="meta">Thanks — only the answer type and article are recorded.</span>}</div>
  </section>;
}

export function ArticleView({ slug, onArticle, onBack }: { slug: string; onArticle: (s: string) => void; onBack?: () => void }) {
  const [a, setA] = useState<any>(null); const [err, setErr] = useState<any>(null);
  React.useEffect(() => { setA(null); setErr(null); get(`/knowledge-copilot/articles/${slug}`).then((r) => setA(r.article), setErr); }, [slug]);
  if (err) return <ErrorNotice error={err} />;
  if (!a) return <Spinner label="Loading article" />;
  return <article className="stack lg" aria-label={a.title}>
    <div className="row wrap">{onBack && <Button size="sm" onClick={onBack}>Back</Button>}<h2 style={{ margin: 0 }}>{a.title}</h2><Badge>{a.category}</Badge><Badge tone="ok">Verified from Q-Studio documentation</Badge></div>
    <p className="muted" style={{ margin: 0 }}>{a.summary}</p>
    <SafeMarkdown text={a.body} />
    <div className="meta">Source {a.source_path} · Q-Studio {a.product_version} · updated {a.content_updated}</div>
    {a.related?.length > 0 && <div className="row wrap"><span className="meta">Related:</span>{a.related.map((r: any) => <Button key={r.slug} size="sm" variant="ghost" onClick={() => onArticle(r.slug)}>{r.title}</Button>)}</div>}
  </article>;
}

const SUGGEST_INTENT: Record<string, string> = { "Explain selected circuit": "EXPLAIN_CIRCUIT", "Diagnose selected run": "DIAGNOSE_JOB",
  "Explain selected diagnostic": "EXPLAIN_DIAGNOSTIC", "Compare selected experiments": "COMPARE_RUNS", "Check backend compatibility": "CHECK_BACKEND_COMPATIBILITY" };
const focusSearch = () => (document.getElementById("kc-query") as HTMLInputElement | null)?.focus();

export function KnowledgeView({ context, chips, workspaceId, initialArticle }: { context: KContext; chips: Chip[]; workspaceId?: string; initialArticle?: string | null }) {
  const [q, setQ] = useState(""); const [busy, setBusy] = useState(false); const [err, setErr] = useState<any>(null);
  const [resp, setResp] = useState<any>(null); const [article, setArticle] = useState<string | null>(initialArticle || null);
  const userId = useSession().user?.id;
  const [neuralAnswer, setNeuralAnswer] = useState<{response: any; text: string} | null>(null);
  const [checkedResponse, setCheckedResponse] = useState<any>(null);
  React.useEffect(() => {
    const controller = new AbortController();
    if (!busy && userId && resp?.confidence === "verified" && resp.sources?.length) {
      neuralPhrase(userId, resp.summary, controller.signal).then(text => {
        if (!controller.signal.aborted) {
          setCheckedResponse(resp);
          if (text) setNeuralAnswer({response:resp,text});
        }
      }).catch(() => {});
    }
    return () => controller.abort();
  }, [resp, busy, userId]);
  const neuralText = neuralAnswer && neuralAnswer.response === resp ? neuralAnswer.text : null;
  const phrased = React.useMemo(() => {
    if (!userId || resp?.confidence !== "verified" || !resp.sources?.length || !resp.summary) return null;
    const installed = installedPhraseModel(userId);
    return installed ? phraseSummary(installed.model, resp.summary) : null;
  }, [resp, userId]);
  const [question, setQuestion] = useState("");
  const [reading, setReading] = useState<Evidence | null>(null);
  React.useEffect(() => {
    const controller = new AbortController();
    setReading(null);
    if (!busy && userId && deviceModelEnabled(userId) && resp?.confidence === "verified") {
      void selectReading(question, resp.related_articles || [], controller.signal).then(value => {
        if (!controller.signal.aborted) setReading(value);
      });
    }
    return () => controller.abort();
  }, [resp, busy, question, userId]);
  React.useEffect(() => { setArticle(initialArticle || null); }, [initialArticle]);
  const ask = async (intent: string | null, query: string, extra: Partial<KContext> = {}) => {
    setBusy(true); setQuestion(query); setErr(null); setArticle(null);
    try { const body: any = { ...context, ...extra, query: query || undefined, intent: intent || undefined };
      if (!body.job_ids) body.job_ids = [];
      Object.keys(body).forEach((k) => (body[k] === undefined || body[k] === "") && delete body[k]);
      setResp((await post("/knowledge-copilot/resolve", body)).response); }
    catch (e) { setErr(e); setResp(null); } finally { setBusy(false); }
  };
  const onIntent = (s: string) => {
    if (s.startsWith("EXPLAIN_DIAGNOSTIC:")) return ask("EXPLAIN_DIAGNOSTIC", "", { diagnostic_id: s.split(":")[1] });
    if (s.startsWith("EXPLAIN_GATE:")) return ask("EXPLAIN_GATE", "", { selected_gate_index: Number(s.split(":")[1]) });
    if (s.startsWith("SUGGEST:")) { const intent = SUGGEST_INTENT[s.slice(8)]; if (!intent) { focusSearch(); return; } return ask(intent, ""); }
    return ask(s, "");
  };
  return <div className="stack lg">
    <div className="row wrap" role="toolbar" aria-label="Knowledge Copilot actions">{chips.map((c) =>
      <Button key={c.label} size="sm" disabled={busy} onClick={() => c.label === "Search Q-Studio documentation" ? focusSearch() : ask(c.intent, CHIP_QUERY[c.label] ?? c.label, c.extra)}>{c.label}</Button>)}</div>
    <form className="row" role="search" onSubmit={(e) => { e.preventDefault(); if (q.trim()) ask(null, q.trim()); }}>
      <label htmlFor="kc-query" className="sr-only">Ask Knowledge Copilot or search documentation</label>
      <input id="kc-query" className="input grow" value={q} maxLength={300} onChange={(e) => setQ(e.target.value)} placeholder="e.g. Why did this job fail?  ·  Explain worker_lost  ·  How do I export results?" />
      <Button type="submit" variant="primary" icon={<LuSearch size={14} />} loading={busy} disabled={!q.trim()}>Ask</Button></form>
    <div style={{ minHeight: 120 }}>
      {busy && <Spinner label="Looking up verified Q-Studio knowledge" />}
      {!busy && err && (err.status === 404 || err.status === 403 ? <Notice tone="warn">This item is not available to you, or it no longer exists. Knowledge Copilot only explains work you are allowed to see.</Notice> : <ErrorNotice error={err} />)}
      {!busy && !err && article && <ArticleView slug={article} onArticle={setArticle} onBack={resp ? () => setArticle(null) : undefined} />}
      {!busy && !err && !article && resp && <>
        {neuralText && <Panel title="Local model draft"><p>{neuralText}</p><div className="meta">Automated surface checks passed. Compare the wording with the verified explanation and evidence below.</div></Panel>}
        {!neuralText && checkedResponse === resp && <div className="meta">Verified explanation retained.</div>}
        {phrased && <div className="meta">On-device phrasing · verified sources below</div>}
        <ResponseView r={phrased ? { ...resp, summary: phrased } : resp} onIntent={onIntent} onArticle={setArticle} workspaceId={workspaceId} /></>}
      {!busy && !err && !article && reading && <Panel title="On-device suggested reading">
        <Button size="sm" onClick={() => setArticle(reading.slug)}>{reading.title}</Button><p className="meta">{reading.summary}</p>
      </Panel>}
      {!busy && !err && !article && !resp && <Empty icon={<LuLibrary size={28} />} title="Choose an action or ask a question">
        Knowledge Copilot answers from verified Q-Studio documentation and the work you select. It does not run code, submit jobs or answer general questions.</Empty>}
    </div></div>;
}

export function KnowledgeButton({ context, kind, workspaceId, label = "Knowledge Copilot" }: { context: KContext; kind: keyof typeof CHIPS | (keyof typeof CHIPS)[]; workspaceId?: string; label?: string }) {
  const [open, setOpen] = useState(false);
  const kinds = Array.isArray(kind) ? kind : [kind];
  return <><Button icon={<LuLibrary size={14} />} onClick={() => setOpen(true)}>{label}</Button>
    {open && <Modal wide title={<span className="row">Knowledge Copilot <Badge tone="ok">Local knowledge only</Badge></span>} onClose={() => setOpen(false)}>
      <div className="stack lg"><div className="meta">Verified guidance from Q-Studio knowledge and your selected work.</div>
        <KnowledgeView context={context} chips={kinds.flatMap((k) => CHIPS[k])} workspaceId={workspaceId} /></div></Modal>}</>;
}

export function LocalChat() {
  const userId = useSession().user?.id || "";
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<LocalChatMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async () => {
    const content = input.trim(); if (!content || busy || !userId) return;
    const next = [...messages, { role: "user" as const, content }]; setMessages(next); setInput(""); setBusy(true); setError(null);
    const controller = new AbortController();
    try { const answer = await neuralChat(userId, next.slice(-8), controller.signal); if (!answer) throw new Error("Import and enable a qualified local chat model in Settings first.");
      setMessages([...next, { role: "assistant", content: answer }]);
    } catch (e) { setError(e instanceof Error ? e.message : "Local inference failed."); }
    finally { setBusy(false); }
  };
  return <Panel title="Local chat"><div className="stack lg">
    <div className="meta">General questions are answered on this device. Typing errors are interpreted by the local instruction model; no prompt or answer is sent to an AI service.</div>
    {messages.map((m, i) => <div key={i} className={m.role === "user" ? "notice" : "prose"}><b>{m.role === "user" ? "You" : "Q-Studio Copilot"}</b><div style={{ whiteSpace: "pre-wrap" }}>{m.content}</div></div>)}
    {error && <Notice tone="warn">{error}</Notice>}
    <form className="row" onSubmit={e => { e.preventDefault(); void send(); }}>
      <input className="input grow" value={input} maxLength={1200} onChange={e => setInput(e.target.value)} placeholder="Ask anything — e.g. ‘whats a bell stae?’" aria-label="Ask local Copilot" />
      <Button type="submit" variant="primary" loading={busy} disabled={!input.trim() || busy}>Send</Button>
    </form>
  </div></Panel>;
}
