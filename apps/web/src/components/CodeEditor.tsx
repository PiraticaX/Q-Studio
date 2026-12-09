// Code editor: syntax highlighting (highlight.js), line numbers, diagnostics, find/replace,
// auto-indent, comment toggling, framework-aware completion and keyboard shortcuts.
// Native textarea editing keeps the browser's undo/redo stack (Ctrl/Cmd+Z, Ctrl/Cmd+Shift+Z).
// The component is the integration point for Monaco (see docs) — props match a future adapter.
import React, { useEffect, useMemo, useRef, useState } from "react";
import hljs from "highlight.js/lib/core";
import python from "highlight.js/lib/languages/python";
import json from "highlight.js/lib/languages/json";
import markdown from "highlight.js/lib/languages/markdown";
import { LuArrowDown, LuArrowUp, LuX } from "react-icons/lu";

hljs.registerLanguage("python", python);
hljs.registerLanguage("json", json);
hljs.registerLanguage("markdown", markdown);
hljs.registerLanguage("openqasm", () => ({
  name: "OpenQASM", case_insensitive: false,
  keywords: { keyword: "OPENQASM include qreg creg qubit bit gate measure reset barrier if else for while def opaque input output const let ctrl inv pow",
    built_in: "U CX h x y z s sdg t tdg sx rx ry rz p u1 u2 u3 cx cy cz ch swap ccx cswap crx cry crz cp cu1 rxx rzz id", literal: "pi π" },
  contains: [hljs.C_LINE_COMMENT_MODE, hljs.C_BLOCK_COMMENT_MODE, hljs.QUOTE_STRING_MODE, hljs.C_NUMBER_MODE],
}));

export type Diagnostic = { line: number | null; message: string; severity?: "warning" | "error" };

const COMPLETIONS: Record<string, string[]> = {
  qiskit: ["QuantumCircuit", "QuantumRegister", "ClassicalRegister", "Parameter", "h", "x", "y", "z", "s", "sdg", "t", "tdg", "sx", "rx", "ry", "rz", "p", "u", "cx", "cy", "cz", "ch", "swap", "iswap", "ccx", "cswap", "crx", "cry", "crz", "cp", "rxx", "ryy", "rzz", "measure", "measure_all", "barrier", "reset", "if_test", "draw", "num_qubits"],
  pennylane: ["qml", "device", "qnode", "Hadamard", "PauliX", "PauliY", "PauliZ", "RX", "RY", "RZ", "Rot", "PhaseShift", "CNOT", "CZ", "CY", "SWAP", "Toffoli", "CRX", "CRY", "CRZ", "IsingXX", "IsingYY", "IsingZZ", "probs", "counts", "sample", "expval", "state", "wires", "shots"],
  cirq: ["cirq", "Circuit", "LineQubit", "GridQubit", "NamedQubit", "range", "H", "X", "Y", "Z", "S", "T", "CNOT", "CZ", "SWAP", "ISWAP", "CCX", "CSWAP", "rx", "ry", "rz", "measure", "append", "on", "on_each", "key"],
  openqasm: ["OPENQASM", "include", "qreg", "creg", "qubit", "bit", "measure", "reset", "barrier", "gate", "if", "h", "x", "y", "z", "s", "sdg", "t", "tdg", "sx", "rx", "ry", "rz", "u1", "u3", "cx", "cy", "cz", "ch", "swap", "ccx", "cswap", "crx", "cry", "crz", "cu1", "pi"],
  python: ["import", "from", "def", "return", "for", "in", "range", "print", "numpy", "np", "array", "sqrt", "pi"],
};

function escapeHtml(s: string) { return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }

export function CodeEditor({ value, onChange, language = "python", framework, diagnostics = [], onSave, onRun, fontSize = 13, readOnly, ariaLabel = "Code editor" }:
  { value: string; onChange: (v: string) => void; language?: string; framework?: string; diagnostics?: Diagnostic[]; onSave?: () => void; onRun?: () => void;
    fontSize?: number; readOnly?: boolean; ariaLabel?: string }) {
  const ta = useRef<HTMLTextAreaElement>(null); const gutter = useRef<HTMLDivElement>(null); const scroller = useRef<HTMLDivElement>(null);
  const [find, setFind] = useState<{ open: boolean; q: string; r: string; regex: boolean; idx: number }>({ open: false, q: "", r: "", regex: false, idx: 0 });
  const [comp, setComp] = useState<{ items: string[]; sel: number; x: number; y: number; prefix: string } | null>(null);
  const lh = Math.round(fontSize * 1.6);
  const lines = value.split("\n").length;
  const html = useMemo(() => {
    try { return hljs.getLanguage(language) ? hljs.highlight(value + "\n", { language, ignoreIllegals: true }).value : escapeHtml(value + "\n"); }
    catch { return escapeHtml(value + "\n"); }
  }, [value, language]);
  const diagByLine = useMemo(() => { const m = new Map<number, Diagnostic[]>(); diagnostics.forEach((d) => d.line && m.set(d.line, [...(m.get(d.line) || []), d])); return m; }, [diagnostics]);

  const insert = (text: string, selStart?: number, selEnd?: number) => {
    const el = ta.current!; el.focus();
    if (selStart !== undefined) el.setSelectionRange(selStart, selEnd ?? selStart);
    if (!document.execCommand("insertText", false, text)) {
      const s = el.selectionStart, e = el.selectionEnd; const v = el.value.slice(0, s) + text + el.value.slice(e);
      onChange(v); requestAnimationFrame(() => el.setSelectionRange(s + text.length, s + text.length));
    }
  };

  const matches = useMemo(() => {
    if (!find.open || !find.q) return [] as [number, number][];
    try {
      const re = find.regex ? new RegExp(find.q, "g") : new RegExp(find.q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
      const out: [number, number][] = []; let m: RegExpExecArray | null;
      while ((m = re.exec(value)) && out.length < 5000) { out.push([m.index, m.index + m[0].length]); if (!m[0].length) re.lastIndex++; }
      return out;
    } catch { return []; }
  }, [find.open, find.q, find.regex, value]);

  const gotoMatch = (k: number) => {
    if (!matches.length) return; const i = ((k % matches.length) + matches.length) % matches.length;
    setFind((f) => ({ ...f, idx: i })); const [s, e] = matches[i]; const el = ta.current!; el.focus(); el.setSelectionRange(s, e);
    const line = value.slice(0, s).split("\n").length; scroller.current!.scrollTop = Math.max(0, (line - 5) * lh);
  };

  const lineStart = (v: string, pos: number) => v.lastIndexOf("\n", pos - 1) + 1;

  const updateCompletion = (force = false) => {
    const el = ta.current!; const pos = el.selectionStart; const before = value.slice(0, pos);
    const m = /([A-Za-z_][A-Za-z0-9_]*)$/.exec(before); const prefix = m ? m[1] : "";
    if (!force && prefix.length < 2) { setComp(null); return; }
    const words = new Set([...(COMPLETIONS[framework || ""] || []), ...(COMPLETIONS[language === "openqasm" ? "openqasm" : "python"] || []),
      ...(value.match(/[A-Za-z_][A-Za-z0-9_]{2,}/g) || [])]);
    const items = Array.from(words).filter((w) => w.startsWith(prefix) && w !== prefix).sort().slice(0, 40);
    if (!items.length) { setComp(null); return; }
    const lineNo = before.split("\n").length - 1; const col = pos - lineStart(value, pos);
    setComp({ items, sel: 0, prefix, x: 12 + col * fontSize * 0.6 + 50, y: 10 + (lineNo + 1) * lh - scroller.current!.scrollTop });
  };

  const onKey = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    const el = e.currentTarget; const mod = e.ctrlKey || e.metaKey; const v = el.value; const s = el.selectionStart, en = el.selectionEnd;
    if (comp) {
      if (e.key === "ArrowDown") { e.preventDefault(); setComp({ ...comp, sel: (comp.sel + 1) % comp.items.length }); return; }
      if (e.key === "ArrowUp") { e.preventDefault(); setComp({ ...comp, sel: (comp.sel - 1 + comp.items.length) % comp.items.length }); return; }
      if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); insert(comp.items[comp.sel].slice(comp.prefix.length)); setComp(null); return; }
      if (e.key === "Escape") { e.preventDefault(); setComp(null); return; }
    }
    if (mod && e.key.toLowerCase() === "s") { e.preventDefault(); onSave?.(); return; }
    if (mod && e.key === "Enter") { e.preventDefault(); onRun?.(); return; }
    if (mod && (e.key.toLowerCase() === "f" || e.key.toLowerCase() === "h")) { e.preventDefault(); setFind((f) => ({ ...f, open: true, q: v.slice(s, en) || f.q })); return; }
    if (mod && e.key === " ") { e.preventDefault(); updateCompletion(true); return; }
    if (readOnly) return;
    if (mod && e.key === "/") {
      e.preventDefault(); const cm = language === "openqasm" ? "// " : "# ";
      const a = lineStart(v, s); const b = v.indexOf("\n", en - (en > s && v[en - 1] === "\n" ? 1 : 0)); const end = b === -1 ? v.length : b;
      const block = v.slice(a, end).split("\n"); const all = block.every((l) => !l.trim() || l.trimStart().startsWith(cm.trim()));
      const out = block.map((l) => !l.trim() ? l : all ? l.replace(new RegExp("^(\\s*)" + cm.trim().replace(/\//g, "\\/") + " ?"), "$1") : l.replace(/^(\s*)/, `$1${cm}`)).join("\n");
      insert(out, a, end); return;
    }
    if (e.key === "Tab") {
      e.preventDefault();
      if (s === en && !e.shiftKey) { insert("    "); return; }
      const a = lineStart(v, s); const block = v.slice(a, en).split("\n");
      const out = block.map((l) => e.shiftKey ? l.replace(/^ {1,4}/, "") : "    " + l).join("\n"); insert(out, a, en); return;
    }
    if (e.key === "Enter" && !mod) {
      e.preventDefault(); const a = lineStart(v, s); const cur = v.slice(a, s); const indent = /^\s*/.exec(cur)![0];
      const extra = /[:({[]\s*$/.test(cur) && language !== "openqasm" ? "    " : ""; insert("\n" + indent + extra); return;
    }
  };

  useEffect(() => { if (!find.open) ta.current?.focus(); }, [find.open]);
  const caretLine = (() => { const el = ta.current; return el ? value.slice(0, el.selectionStart).split("\n").length : 1; })();

  return <div className="code-editor" style={{ ["--lh" as any]: `${lh}px`, ["--editor-fs" as any]: `${fontSize}px` }}>
    <div className="gutter" ref={gutter} aria-hidden style={{ fontSize }}>
      {Array.from({ length: lines }, (_, i) => { const d = diagByLine.get(i + 1);
        return <div key={i} className={d ? "diag" : ""} title={d?.map((x) => x.message).join("\n")}>{d ? "▲ " : ""}{i + 1}</div>; })}
    </div>
    <div className="scroller" ref={scroller} onScroll={(e) => { if (gutter.current) gutter.current.scrollTop = e.currentTarget.scrollTop; setComp(null); }}>
      <div style={{ position: "relative", minHeight: "100%", display: "inline-block", minWidth: "100%" }}>
        {Array.from(diagByLine.keys()).map((ln) => <div key={ln} className="diag-line" style={{ top: 10 + (ln - 1) * lh, height: lh }} />)}
        <pre className="hljs" dangerouslySetInnerHTML={{ __html: html }} />
        <textarea ref={ta} value={value} spellCheck={false} autoCapitalize="off" autoCorrect="off" wrap="off" readOnly={readOnly}
          aria-label={ariaLabel} aria-describedby="editor-help"
          onChange={(e) => { onChange(e.target.value); if (comp) requestAnimationFrame(() => updateCompletion()); }}
          onKeyDown={onKey} onKeyUp={(e) => { if (e.key === "." ) updateCompletion(true); }} onBlur={() => setTimeout(() => setComp(null), 150)} />
      </div>
    </div>
    <span id="editor-help" className="sr-only">Ctrl+S save, Ctrl+Enter run, Ctrl+F find, Ctrl+Space complete, Ctrl+/ comment.</span>
    {comp && <div className="complete" role="listbox" style={{ left: comp.x, top: comp.y }}>
      {comp.items.map((w, i) => <div key={w} role="option" aria-selected={i === comp.sel} onMouseDown={(e) => { e.preventDefault(); insert(w.slice(comp.prefix.length)); setComp(null); }}>
        <span className="mono">{w}</span><span className="faint">{(COMPLETIONS[framework || ""] || []).includes(w) ? framework : "word"}</span></div>)}</div>}
    {find.open && <div className="find" role="search">
      <input className="input mono" autoFocus placeholder="Find" value={find.q} onChange={(e) => setFind({ ...find, q: e.target.value, idx: 0 })}
        onKeyDown={(e) => { if (e.key === "Enter") gotoMatch(find.idx + (e.shiftKey ? -1 : 1)); if (e.key === "Escape") setFind({ ...find, open: false }); }} aria-label="Find" />
      <input className="input mono" placeholder="Replace" value={find.r} onChange={(e) => setFind({ ...find, r: e.target.value })} aria-label="Replace" />
      <span className="meta" style={{ minWidth: 54 }}>{matches.length ? `${find.idx + 1}/${matches.length}` : "0/0"}</span>
      <button className="btn sm ghost" title="Regex" aria-pressed={find.regex} onClick={() => setFind({ ...find, regex: !find.regex })}>.*</button>
      <button className="btn sm ghost icon" title="Previous" onClick={() => gotoMatch(find.idx - 1)}><LuArrowUp size={14} /></button>
      <button className="btn sm ghost icon" title="Next" onClick={() => gotoMatch(find.idx + 1)}><LuArrowDown size={14} /></button>
      {!readOnly && <button className="btn sm" onClick={() => { if (!matches.length) return; const [a, b] = matches[find.idx % matches.length]; insert(find.r, a, b); }}>Replace</button>}
      {!readOnly && <button className="btn sm" onClick={() => {
        if (!matches.length) return; let out = ""; let last = 0; for (const [a, b] of matches) { out += value.slice(last, a) + find.r; last = b; } out += value.slice(last); insert(out, 0, value.length);
      }}>All</button>}
      <button className="btn sm ghost icon" title="Close" onClick={() => setFind({ ...find, open: false })}><LuX size={14} /></button>
    </div>}
    <div className="sr-only" aria-live="polite">Line {caretLine}</div>
  </div>;
}
