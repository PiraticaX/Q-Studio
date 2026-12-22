import React, { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { get, post } from "../../lib/api";
import { desktop, LocalModelStatus, ModelMessage } from "../../lib/desktop";
import { Link, useSearch } from "../../lib/router";
import { useSession } from "../../lib/session";
import { Button, ErrorNotice, Field, Notice, Panel, useAsync } from "../../components/ui";
import { checkedAnswer, fastAnswer, scientificWarnings, COPILOT_SYSTEM, Evidence, runEvidence } from "../../lib/runEvidence";

import { readChat, changeChat, followRun, subscribeChat } from "../../lib/copilotSession";

const gib = (n: number) => (n / 1024 ** 3).toFixed(1);
const help = "Use Q-Studio Desktop with a local model to ask questions about your runs.";
type Message = { role: "user" | "assistant"; text: string; sources?: Evidence[] };

export function CopilotPage() {
  const { workspace } = useSession();
  const initial = new URLSearchParams(useSearch()).get("run") || "";
  const projects = useAsync(() => workspace ? get("/projects", { workspace_id: workspace.id }) : Promise.resolve(null), [workspace?.id]);
  const [pid, setPid] = useState("");
  const [run, setRun] = useState(initial);
  const jobs = useAsync(() => pid ? get(`/projects/${pid}/jobs`, { limit: 50 }) : Promise.resolve(null), [pid]);
  const [evidence, setEvidence] = useState<{j: any; res: any; logs: any[]} | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const ready = evidence?.j?.id === run ? evidence : null;
  useEffect(() => {
    setRun(initial);
  }, [initial]);
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    setEvidence(null); setErr(null);
    const refresh = async () => {
      try {
        const { job } = await get(`/jobs/${run}`);
        const [result, logs] = await Promise.all([
          job.status === "succeeded" ? get(`/jobs/${run}/result`) : Promise.resolve(null),
          get(`/jobs/${run}/logs`).catch(() => null),
        ]);
        if (!live) return;
        setEvidence({j: job, res: result?.result, logs: logs?.logs ?? []});
        if (!["succeeded", "failed", "unknown", "cancelled", "timed_out"].includes(job.status)) timer = setTimeout(refresh, 1500);
      } catch (error) { if (live) setErr(error); }
    };
    if (run) void refresh();
    return () => { live = false; clearTimeout(timer); };
  }, [run]);
  return <div className="page stack lg"><div className="page-head"><div><h1>Q-Studio Copilot</h1><p>Ask about a circuit, result, or execution error.</p></div></div>
    {!desktop?.copilot ? <Notice>{help}</Notice> : <>
      <Panel title="Run context"><div className="row wrap">
        <Field label="Project" htmlFor="copilot-project"><select className="select" id="copilot-project" value={pid} onChange={e => {setPid(e.target.value); setRun("");}}>
          <option value="">Choose a project</option>{projects.data?.projects.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
        {pid && <Field label="Run" htmlFor="copilot-run"><select className="select" id="copilot-run" value={run} onChange={e => setRun(e.target.value)}>
          <option value="">Choose a run</option>{jobs.data?.jobs.map((j: any) => <option key={j.id} value={j.id}>{j.id.slice(0, 8)} · {j.status}</option>)}</select></Field>}
      </div><ErrorNotice error={err} /></Panel>
      <RunCopilot key={run || "general"} j={ready?.j} res={ready?.res} logs={ready?.logs ?? []} waiting={!!run && !ready} />
    </>}
  </div>;
}

export function RunCopilot({j, res, logs, waiting, openTab}: {j?: any; res?: any; logs: any[]; waiting?: boolean; openTab?: (tab: string) => void}) {
  const api = desktop?.copilot;
  const session = useSession();
  const chatKey = `${session.user?.id || 'local'}:${session.workspace?.id || 'default'}`;
  const chat = useSyncExternalStore(subscribeChat, () => readChat(chatKey));
  useEffect(() => { if (j) followRun(chatKey, {j, res, logs}); }, [chatKey, j, res, logs]);
  const context = j ? {j, res, logs, document:undefined} : chat.context;
  useEffect(() => {
    const id = chat.context.j?.id;
    if (j || !id || ["succeeded","failed","unknown","cancelled","timed_out"].includes(chat.context.j?.status)) return;
    let live = true;
    const refresh = async () => {
      try {
        const {job} = await get(`/jobs/${id}`);
        const [result,logs] = await Promise.all([job.status === "succeeded" ? get(`/jobs/${id}/result`) : Promise.resolve(null),get(`/jobs/${id}/logs`)]);
        if (live && readChat(chatKey).context.j?.id === id) followRun(chatKey,{j:job,res:result?.result,logs:logs.logs ?? []});
      } catch { /* The job view still exposes errors; transient polling failures retry. */ }
    };
    const timer = setInterval(refresh,2000); void refresh();
    return () => {live=false;clearInterval(timer);};
  }, [chatKey,j,chat.context.j?.id,chat.context.j?.status]);
  const {messages, input, busy} = chat;
  const setInput = (input: string) => changeChat(chatKey, {input});
  const setMessages = (value: Message[] | ((old: Message[]) => Message[])) => changeChat(chatKey, {messages: typeof value === 'function' ? value(readChat(chatKey).messages) : value});
  const setBusy = (busy: boolean) => changeChat(chatKey, {busy});
  const [status, setStatus] = useState<LocalModelStatus | null>(null);
  const [problem, setProblem] = useState("");
  const [manage, setManage] = useState(false);
  const [managing, setManaging] = useState(false);
  const live = useRef(true);
  const answerActive = useRef(false);
  useEffect(() => {
    live.current = true;
    if (!api) return;
    const refresh = () => api.status().then(value => { if (live.current) setStatus(value); }, () => { if (live.current) setProblem("Could not read local model status."); });
    void refresh();
    const timer = setInterval(refresh, 1100);
    return () => { live.current = false; clearInterval(timer); };
  }, [api]);
  if (!api) return <Notice>{help}</Notice>;
  const selected = status?.models.find(m => m.id === status.selected && m.installed);
  async function action(work: () => Promise<unknown>) {
    setManaging(true); setProblem("");
    try { await work(); if (live.current) setStatus(await api!.status()); }
    catch (error) { if (live.current) setProblem(error instanceof Error ? error.message.replace(/^Error invoking remote method '[^']+': Error: /, "") : "Model operation failed."); }
    finally { if (live.current) setManaging(false); }
  }
  async function send() {
    const question = input.trim();
    if (!question || !selected || readChat(chatKey).busy || (waiting && chat.useContext)) return;
    answerActive.current = true;
    setBusy(true); setInput(""); setProblem(""); changeChat(chatKey, {problem:""});
    const evidence = runEvidence(chat.useContext ? context.j : undefined, context.res, context.logs, question);
    if (chat.useContext && context.document) evidence.push({id:"editor",tab:"circuit",title:context.document.title,facts:context.document.content});
    const fast = fastAnswer(question, evidence);
    if (fast) {
      setMessages(prior => [...prior, {role: "assistant", text: fast.text, sources: evidence.filter(e => fast.sources.includes(e.id))}]);
      setBusy(false);
      answerActive.current = false;
      return;
    }
    let history: ModelMessage[] = messages.slice(-12).map(m => ({role: m.role, content: m.text.slice(0, 2400)}));
    setMessages(prior => [...prior, {role: "user", text: question}]);
    const proposal = /design|build|create|generate|construct|write.*circuit/i.test(question);
    const system = COPILOT_SYSTEM;
    while (JSON.stringify(history).length > 12000) history.shift();
    const batch: ModelMessage[] = [{role: "system", content: system}, ...history, {role: "user", content: JSON.stringify({question, evidence, session_activity:readChat(chatKey).trail, context_note:"Previous messages may refer to earlier runs. Current evidence supersedes earlier run facts."})}];
    try {
      // One bounded inference attempt. A second retry would violate the
      // interactive response budget; the evidence fallback below is safer.
      const answer = checkedAnswer(await api!.chat(batch), evidence, proposal);
      if (answer) {
        setMessages(prior => [...prior, {role: "assistant", text: answer!.text, sources: evidence.filter(e => answer!.sources.includes(e.id))}]);
      } else {
        const fallback = evidence.find(e => e.id === "scope" || e.id === "failure" || e.id === "esol-encoding");
        setMessages(prior => [...prior, {role: "assistant", text: fallback?.facts || "The local model did not produce an answer I could verify. These run records are available:", sources: fallback ? [fallback] : evidence.filter(e => e.id !== "provenance").slice(0, 5)}]);
      }
    } catch (error) {
      const message = error instanceof Error ? error.message.replace(/^Error invoking remote method '[^']+': Error: /, "") : "Local inference failed.";
      setMessages(prior => [...prior, {role: "assistant", text: `I couldn’t complete that local model response within the 2-second budget. ${evidence.length ? `Here is the verified context I can provide now: ${evidence[0].facts}` : "Please try a shorter question or select a local model."}`, sources: evidence.length ? [evidence[0]] : []}]);
      changeChat(chatKey, {problem: message});
    }
    finally { answerActive.current = false; setBusy(false); }
  }
  const ready = !!selected && (!waiting || !chat.useContext);
  return <Panel title="Q-Studio Copilot" actions={<Button size="sm" onClick={() => setManage(!manage)}>{manage ? "Hide models" : "Manage models"}</Button>}>
    <div className="stack lg">
      {context.j ? <div className="meta">{context.j.project?.name} · Run {context.j.id.slice(0, 8)} · {context.j.status} {!openTab && context.j.project?.id && <Link to={`/app/projects/${context.j.project.id}/jobs/${context.j.id}`}>Open run</Link>}</div> :
        <div className="meta">{waiting ? "Loading run context…" : "No run selected"}</div>}
      <label className="row"><input type="checkbox" checked={chat.useContext} onChange={e=>changeChat(chatKey,{useContext:e.target.checked})} />Use current run or editor context</label>
      {!chat.useContext && <div className="meta">General conversation. Current run records are excluded from this answer; previous conversation remains visible.</div>}
      {(manage || !selected) && <div className="stack">
        {!status ? <p>Checking local models…</p> : <>
          <div className="meta">{gib(status.availableBytes)} GiB storage available · {gib(status.memory)} GiB device memory · llama.cpp {status.runtime}</div>
          {status.models.map(m => <div className="row wrap" key={m.id}>
            <div className="grow"><b>{m.name}</b><div className="meta">{gib(m.bytes)} GiB · {m.quantization} · {m.license}{m.id === "qwen" ? " · Recommended" : " · Experimental"}</div></div>
            {!status.supported || status.memory < m.minRAM ? <span className="meta">This device lacks the required platform or memory.</span> :
              m.installed ? <>
                <Button size="sm" disabled={managing || busy || status.chatting || selected?.id === m.id} onClick={() => action(() => api.select(m.id))}>{selected?.id === m.id ? "Selected" : "Select"}</Button>
                <Button size="sm" disabled={managing || busy || status.chatting} onClick={() => action(() => api.remove(m.id))}>Remove download</Button>
              </> : <>
                <Button size="sm" disabled={managing || !!status.transfer} onClick={() => action(() => api.install(m.id))}>Download</Button>
                <Button size="sm" disabled={managing || !!status.transfer} onClick={() => action(() => api.import(m.id))}>Import GGUF</Button>
              </>}
          </div>)}
          {status.transfer && <div className="row wrap"><span>{status.transfer.phase} · {gib(status.transfer.done)} GiB</span><Button size="sm" onClick={() => api.cancelInstall()}>Cancel download</Button></div>}
        </>}
      </div>}
      {(problem || chat.problem) && <Notice tone="err">{problem || chat.problem}</Notice>}
      {messages.length > 0 && <Button size="sm" disabled={busy} onClick={() => setMessages([])}>Clear chat</Button>}
      <div className="stack" aria-live="polite">
        {messages.map((m, i) => <div key={i} className={m.role === "user" ? "notice" : "stack"}>
          <b>{m.role === "user" ? "You" : "Q-Studio Copilot"}</b>
          <CopilotAnswer text={m.text} />
          {m.sources?.map(e => <details key={e.id}><summary>{e.title}</summary><p className="meta" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{e.facts}</p>
            {openTab && <Button size="sm" onClick={() => openTab(e.tab)}>Open {e.tab}</Button>}</details>)}
        </div>)}
      </div>
      {busy && <div className="meta" role="status">Generating locally… You can continue working while the answer completes.</div>}
      {selected && <form className="row wrap" onSubmit={e => {e.preventDefault(); e.stopPropagation(); void send();}}>
        <input className="input grow" aria-label="Ask Q-Studio Copilot" value={input} maxLength={5000} disabled={!ready} onChange={e => setInput(e.target.value)} />
        <Button variant="primary" type="submit" disabled={!input.trim() || !ready || busy || !!status?.chatting}>Ask</Button>
        {(busy || status?.chatting) && <Button type="button" onClick={() => api.cancel()}>Stop answer</Button>}
      </form>}
    </div>
  </Panel>;
}

/** Generated code stays a draft until the existing parser validates it. Never executed automatically. */
function CopilotAnswer({text}: {text: string}) {
  const [notice, setNotice] = useState("");
  const parts = text.split(/(```[\s\S]*?```)/g);
  return <div className="stack">{scientificWarnings(text).map((warning,i)=><Notice key={`science-${i}`} tone="warn">Scientific check: {warning}</Notice>)}{parts.map((part, index) => {
    const block = /^```([^\n]*)\n([\s\S]*?)```$/.exec(part);
    if (!block) return <div key={index} style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{part}</div>;
    const language = block[1].trim().toLowerCase(), code = block[2].trim();
    const framework = language.includes("qasm") ? (code.includes("OPENQASM 3") ? "openqasm3" : "openqasm2") : language.includes("json") ? "qsir" : "qiskit";
    return <div key={index} className="stack"><div className="row wrap"><b>{language || "Circuit code"} · draft</b>
      <Button size="sm" onClick={async () => {try {await navigator.clipboard.writeText(code); setNotice("Copied. Paste into a project source file or the Circuit Designer code importer.");} catch {setNotice("Clipboard unavailable. Select and copy the code below.");}}}>Copy code</Button>
      <Button size="sm" onClick={async () => {try {
        if (framework === "qsir") {const checked = await post("/circuits/validate", {qsir:JSON.parse(code)}); if (!checked.valid) throw new Error(checked.error || "Circuit validation failed");}
        else {const result = await post("/convert/code-to-circuit", {source:code,framework}); if (!result.circuit || !["exact","equivalent"].includes(result.fidelity)) throw new Error("Conversion is partial or unsupported. Review the code and conversion diagnostics before running.");}
        setNotice("Circuit validation passed. This checks supported syntax and circuit structure, not whether it solves your scientific objective. Review before running.");
      } catch(error) {setNotice(error instanceof Error ? error.message : "Circuit validation failed.");}}}>Validate circuit</Button></div>
      <pre className="console" style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{code}</pre></div>;
  })}{notice && <Notice>{notice}</Notice>}</div>;
}
