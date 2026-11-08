// Client-side circuit model (mirrors QSIR v1) used by the visual designer and diagram renderer.
export type Op = { id: string; gate: string; qubits: number[]; clbits?: number[]; params?: (number | string)[]; condition?: { clbits: number[]; value: number } | null; col: number; label?: string; source_line?: number };
export type CircuitDoc = { name: string; num_qubits: number; num_clbits: number; ops: Op[]; parameters: Record<string, number>; registers?: any[]; metadata?: any };

export type GateInfo = { name: string; label: string; family: string; num_qubits: number; num_params: number; param_names: string[]; num_controls: number; description: string; matrix?: number[][][] };

export const PALETTE: { title: string; gates: string[] }[] = [
  { title: "Pauli & Clifford", gates: ["id", "x", "y", "z", "h", "s", "sdg", "sx", "sxdg"] },
  { title: "Phase & rotation", gates: ["t", "tdg", "p", "rx", "ry", "rz", "u"] },
  { title: "Two-qubit", gates: ["cx", "cy", "cz", "ch", "swap", "iswap", "ecr", "crx", "cry", "crz", "cp", "rxx", "ryy", "rzz"] },
  { title: "Three-qubit", gates: ["ccx", "cswap"] },
  { title: "Non-unitary", gates: ["measure", "reset", "barrier"] },
];

let counter = 0;
export const newId = () => `op${Date.now().toString(36)}${(counter++).toString(36)}`;

export function fromQsir(q: any): CircuitDoc {
  const ops: Op[] = [];
  const level = new Array(q.num_qubits).fill(0); const clevel = new Array(Math.max(q.num_clbits, 1)).fill(0);
  for (const o of q.operations || []) {
    const qs = o.gate === "barrier" && (!o.qubits || !o.qubits.length) ? Array.from({ length: q.num_qubits }, (_, i) => i) : o.qubits;
    // Measurements draw a classical wire down to the register, so they reserve the span below the qubit.
    const lo = Math.min(...qs), hi = o.gate === "measure" ? q.num_qubits - 1 : Math.max(...qs);
    const cb = [...(o.clbits || []), ...(o.condition?.clbits || [])];
    let d = 0; for (let k = lo; k <= hi; k++) d = Math.max(d, level[k]); for (const b of cb) d = Math.max(d, clevel[b] || 0);
    for (let k = lo; k <= hi; k++) level[k] = d + 1; for (const b of cb) clevel[b] = d + 1;
    ops.push({ id: o.id || newId(), gate: o.gate, qubits: qs, clbits: o.clbits, params: o.params, condition: o.condition || null, col: d, label: o.label, source_line: o.source_line });
  }
  return { name: q.name || "circuit", num_qubits: q.num_qubits, num_clbits: q.num_clbits, ops, parameters: q.parameters || {}, registers: q.registers, metadata: q.metadata };
}

export function toQsir(c: CircuitDoc): any {
  const ordered = [...c.ops].sort((a, b) => a.col - b.col || Math.min(...a.qubits) - Math.min(...b.qubits));
  return {
    schema: "qsir", version: 1, name: c.name, num_qubits: c.num_qubits, num_clbits: c.num_clbits, bit_order: "little",
    registers: compatibleRegisters(c), parameters: c.parameters,
    operations: ordered.map((o) => {
      const d: any = { id: o.id, gate: o.gate, qubits: o.qubits };
      if (o.clbits?.length) d.clbits = o.clbits;
      if (o.params?.length) d.params = o.params;
      if (o.condition) d.condition = o.condition;
      if (o.label) d.label = o.label;
      return d;
    }),
    metadata: { ...(c.metadata || {}), source_framework: c.metadata?.source_framework || "visual" },
  };
}

function compatibleRegisters(c: CircuitDoc) {
  const regs = (c.registers || []).filter((r: any) => r.start + r.size <= (r.kind === "qubit" ? c.num_qubits : c.num_clbits));
  const qCovered = regs.filter((r: any) => r.kind === "qubit").reduce((a: number, r: any) => a + r.size, 0) === c.num_qubits;
  const cCovered = regs.filter((r: any) => r.kind === "clbit").reduce((a: number, r: any) => a + r.size, 0) === c.num_clbits;
  return qCovered && cCovered ? regs : [];
}

/** Columns occupied on a qubit span (controls draw vertical connectors across the span). */
export function occupied(c: CircuitDoc, col: number, qubits: number[], ignore?: string, measure = false) {
  const lo = Math.min(...qubits), hi = measure ? c.num_qubits - 1 : Math.max(...qubits);
  const span = (o: Op) => [Math.min(...o.qubits), o.gate === "measure" ? c.num_qubits - 1 : Math.max(...o.qubits)];
  return c.ops.some((o) => o.id !== ignore && o.col === col && Math.max(lo, span(o)[0]) <= Math.min(hi, span(o)[1]));
}

export function compact(c: CircuitDoc): CircuitDoc {
  const cols = Array.from(new Set(c.ops.map((o) => o.col))).sort((a, b) => a - b);
  const map = new Map(cols.map((v, i) => [v, i]));
  return { ...c, ops: c.ops.map((o) => ({ ...o, col: map.get(o.col)! })) };
}

/** Restricted parameter expression evaluator (numbers, pi, + - * / **, parentheses, bound symbols). */
export function evalParam(expr: number | string, bind: Record<string, number> = {}): number | null {
  if (typeof expr === "number") return Number.isFinite(expr) ? expr : null;
  const src = String(expr).replace(/np\.|math\./g, "").replace(/π/g, "pi").trim();
  if (!src || src.length > 200) return null;
  const tokens = src.match(/\s*([A-Za-z_][A-Za-z0-9_]*|\d+\.?\d*(?:e[-+]?\d+)?|\.\d+|\*\*|[-+*/()])\s*/g);
  if (!tokens || tokens.join("").replace(/\s/g, "") !== src.replace(/\s/g, "")) return null;
  let i = 0; const t = tokens.map((x) => x.trim());
  const peek = () => t[i]; const next = () => t[i++];
  const primary = (): number => {
    const tok = next();
    if (tok === "(") { const v = expr0(); if (next() !== ")") throw 0; return v; }
    if (tok === "-") return -factor(); if (tok === "+") return factor();
    if (/^[\d.]/.test(tok)) return parseFloat(tok);
    if (tok === "pi") return Math.PI; if (tok === "tau") return 2 * Math.PI;
    if (["sin", "cos", "tan", "sqrt", "exp", "log"].includes(tok)) { if (next() !== "(") throw 0; const v = expr0(); if (next() !== ")") throw 0; return (Math as any)[tok](v); }
    if (tok in bind) return bind[tok];
    throw 0;
  };
  const factor = (): number => { const b = primary(); if (peek() === "**") { next(); return Math.pow(b, factor()); } return b; };
  const term = (): number => { let v = factor(); while (peek() === "*" || peek() === "/") { const op = next(); const r = factor(); v = op === "*" ? v * r : v / r; } return v; };
  const expr0 = (): number => { let v = term(); while (peek() === "+" || peek() === "-") { const op = next(); const r = term(); v = op === "+" ? v + r : v - r; } return v; };
  try { const v = expr0(); if (i !== t.length || !Number.isFinite(v)) return null; return v; } catch { return null; }
}

export function freeSymbols(expr: number | string): string[] {
  if (typeof expr === "number") return [];
  return (String(expr).match(/[A-Za-z_][A-Za-z0-9_]*/g) || []).filter((s) => !["pi", "tau", "sin", "cos", "tan", "sqrt", "exp", "log", "np", "math"].includes(s));
}

export function fmtParam(p: number | string) {
  if (typeof p !== "number") return String(p);
  const k = p / Math.PI;
  for (const [v, s] of [[1, "π"], [0.5, "π/2"], [0.25, "π/4"], [-1, "-π"], [-0.5, "-π/2"], [-0.25, "-π/4"], [2, "2π"], [1 / 3, "π/3"]] as [number, string][]) if (Math.abs(k - v) < 1e-9) return s;
  return Number(p.toPrecision(3)).toString();
}
