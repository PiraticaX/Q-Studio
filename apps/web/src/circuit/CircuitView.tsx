// SVG circuit renderer. Read-only when no handlers are supplied; the designer passes handlers
// for placement, selection and drag-and-drop. Colours come from the central viz theme.
import React, { useRef } from "react";
import { CircuitDoc, fmtParam, Op } from "./model";
import { useViz, exportSvg, exportPng } from "../viz/charts";
import { LuDownload, LuImage } from "react-icons/lu";

export const CELL_W = 56, CELL_H = 50, LEFT = 64, TOP = 24;
const CONTROLS: Record<string, number> = { cx: 1, cy: 1, cz: 1, ch: 1, crx: 1, cry: 1, crz: 1, cp: 1, ccx: 2, cswap: 1 };
const TARGET_LABEL: Record<string, string> = { cy: "Y", ch: "H", crx: "RX", cry: "RY", crz: "RZ", cp: "P" };
const LABEL: Record<string, string> = { id: "I", x: "X", y: "Y", z: "Z", h: "H", s: "S", sdg: "S†", t: "T", tdg: "T†", sx: "√X", sxdg: "√X†", p: "P", rx: "RX", ry: "RY", rz: "RZ", u: "U", iswap: "iSW", ecr: "ECR", rxx: "RXX", ryy: "RYY", rzz: "RZZ", reset: "|0⟩" };

type Handlers = {
  selected?: string | null; pending?: { gate: string; qubits: number[] } | null; hoverCell?: (col: number, q: number) => void;
  onCell?: (col: number, q: number) => void; onSelect?: (id: string) => void; onDropGate?: (gate: string, col: number, q: number) => void;
  onMoveOp?: (id: string, col: number, q: number) => void; highlightOps?: string[];
};

export function CircuitView({ c, interactive, extraCols = 3, exportName, ...h }: { c: CircuitDoc; interactive?: boolean; extraCols?: number; exportName?: string } & Handlers) {
  const th = useViz(); const ref = useRef<SVGSVGElement>(null);
  const cols = Math.max(0, ...c.ops.map((o) => o.col + 1)) + (interactive ? extraCols : 0);
  const width = LEFT + Math.max(cols, 1) * CELL_W + 24;
  const cy = TOP + c.num_qubits * CELL_H + (c.num_clbits ? 12 : 0);
  const height = cy + (c.num_clbits ? 28 : 0) + 8;
  const x = (col: number) => LEFT + col * CELL_W + CELL_W / 2; const y = (q: number) => TOP + q * CELL_H + CELL_H / 2;
  const stroke = th.textStrong; const fill = th.background;

  const glyph = (o: Op) => {
    const X = x(o.col); const sel = h.selected === o.id || h.highlightOps?.includes(o.id);
    const col = sel ? th.highlight : stroke; const sw = sel ? 2 : 1.2;
    const common = { onClick: (e: React.MouseEvent) => { e.stopPropagation(); h.onSelect?.(o.id); }, style: { cursor: interactive ? "pointer" : "default" },
      draggable: undefined as any };
    const nC = CONTROLS[o.gate] || 0; const ctrls = o.qubits.slice(0, nC); const tgts = o.qubits.slice(nC);
    const lo = Math.min(...o.qubits), hi = Math.max(...o.qubits);
    const label = `${o.gate.toUpperCase()} on q${o.qubits.join(",q")}${o.params?.length ? ` (${o.params.map(fmtParam).join(", ")})` : ""}${o.condition ? ` if c${o.condition.clbits.join(",")}=${o.condition.value}` : ""}`;
    const box = (q0: number, q1: number, text: string) => <g>
      <rect x={X - 21} y={y(q0) - 17} width={42} height={y(q1) - y(q0) + 34} rx={5} fill={fill} stroke={col} strokeWidth={sw} />
      <text x={X} y={(y(q0) + y(q1)) / 2 + (o.params?.length ? -3 : 4)} textAnchor="middle" fontSize={text.length > 3 ? 10 : 12.5} fontWeight={600} fill={sel ? th.highlight : stroke} fontFamily={th.font}>{text}</text>
      {o.params?.length ? <text x={X} y={(y(q0) + y(q1)) / 2 + 10} textAnchor="middle" fontSize={8.5} fill={th.text} fontFamily={th.mono}>{o.params.map(fmtParam).join(",").slice(0, 9)}</text> : null}</g>;
    let body: React.ReactNode;
    if (o.gate === "barrier") body = <g><rect x={X - 8} y={y(lo) - 20} width={16} height={y(hi) - y(lo) + 40} fill="transparent" />
      <line x1={X} x2={X} y1={y(lo) - 20} y2={y(hi) + 20} stroke={sel ? th.highlight : th.series[2]} strokeDasharray="4 4" strokeWidth={1.5} /></g>;
    else if (o.gate === "measure") {
      const q = o.qubits[0]; const b = o.clbits?.[0] ?? 0;
      body = <g><line x1={X - 1.5} x2={X - 1.5} y1={y(q) + 17} y2={cy} stroke={th.series[1]} /><line x1={X + 1.5} x2={X + 1.5} y1={y(q) + 17} y2={cy} stroke={th.series[1]} />
        <path d={`M${X - 5},${cy - 8}L${X},${cy - 1}L${X + 5},${cy - 8}`} fill={th.series[1]} />
        <text x={X + 5} y={cy + 13} fontSize={9} fill={th.text} fontFamily={th.mono}>{b}</text>
        <rect x={X - 18} y={y(q) - 17} width={36} height={34} rx={5} fill={fill} stroke={col} strokeWidth={sw} />
        <path d={`M${X - 11},${y(q) + 7} A 11 11 0 0 1 ${X + 11},${y(q) + 7}`} fill="none" stroke={col} />
        <line x1={X} y1={y(q) + 7} x2={X + 8} y2={y(q) - 9} stroke={col} /></g>;
    } else {
      const parts: React.ReactNode[] = [];
      if (o.qubits.length > 1) parts.push(<line key="v" x1={X} x2={X} y1={y(lo)} y2={y(hi)} stroke={col} strokeWidth={sw} />);
      ctrls.forEach((q) => parts.push(<circle key={"c" + q} cx={X} cy={y(q)} r={5.5} fill={col} />));
      if (o.gate === "cx" || o.gate === "ccx") parts.push(<g key="t"><circle cx={X} cy={y(tgts[0])} r={13} fill={fill} stroke={col} strokeWidth={sw} />
        <line x1={X - 13} x2={X + 13} y1={y(tgts[0])} y2={y(tgts[0])} stroke={col} strokeWidth={sw} /><line x1={X} x2={X} y1={y(tgts[0]) - 13} y2={y(tgts[0]) + 13} stroke={col} strokeWidth={sw} /></g>);
      else if (o.gate === "cz") parts.push(<circle key="t" cx={X} cy={y(tgts[0])} r={5.5} fill={col} />);
      else if (o.gate === "swap" || o.gate === "cswap") tgts.forEach((q) => parts.push(<g key={"s" + q}><line x1={X - 8} x2={X + 8} y1={y(q) - 8} y2={y(q) + 8} stroke={col} strokeWidth={2} /><line x1={X - 8} x2={X + 8} y1={y(q) + 8} y2={y(q) - 8} stroke={col} strokeWidth={2} /></g>));
      else { const tl = Math.min(...tgts), th2 = Math.max(...tgts); parts.push(<g key="b">{box(tl, th2, TARGET_LABEL[o.gate] || LABEL[o.gate] || o.gate.toUpperCase())}</g>); }
      body = <g>{parts}</g>;
    }
    return <g key={o.id} {...common} role={interactive ? "button" : undefined} aria-label={label} tabIndex={interactive ? 0 : undefined}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") h.onSelect?.(o.id); }}
      onPointerDown={interactive && h.onMoveOp ? (e) => { e.stopPropagation(); dragOp.current = o.id; } : undefined}>
      <title>{label}</title>{body}
      {o.condition && <text x={X} y={y(hi) + 30} textAnchor="middle" fontSize={9} fill={th.highlight} fontFamily={th.mono}>c[{o.condition.clbits.join(",")}]={o.condition.value}</text>}
    </g>;
  };

  const dragOp = useRef<string | null>(null);
  const cellAt = (e: React.MouseEvent | React.DragEvent) => {
    const r = ref.current!.getBoundingClientRect();
    const col = Math.floor((e.clientX - r.left - LEFT) / CELL_W); const q = Math.floor((e.clientY - r.top - TOP) / CELL_H);
    return col >= 0 && q >= 0 && q < c.num_qubits ? { col, q } : null;
  };

  return <div className="stack" style={{ gap: 6 }}>
    {exportName && <div className="row end">
      <button className="btn sm ghost" onClick={() => ref.current && exportSvg(ref.current, exportName, th)}><LuDownload size={14} />SVG</button>
      <button className="btn sm ghost" onClick={() => ref.current && exportPng(ref.current, exportName, th)}><LuImage size={14} />PNG</button></div>}
    <svg ref={ref} width={width} height={height} role="img" aria-label={`Circuit ${c.name}: ${c.num_qubits} qubits, ${c.ops.length} operations`}
      style={{ fontFamily: th.font, userSelect: "none" }}
      onClick={(e) => { const cell = cellAt(e); if (cell) h.onCell?.(cell.col, cell.q); }}
      onMouseMove={(e) => { const cell = cellAt(e); if (cell) h.hoverCell?.(cell.col, cell.q); }}
      onPointerUp={(e) => { if (dragOp.current) { const cell = cellAt(e as any); const id = dragOp.current; dragOp.current = null; const op = c.ops.find((o) => o.id === id);
        if (cell && op && (cell.col !== op.col || cell.q !== Math.min(...op.qubits))) h.onMoveOp?.(id, cell.col, cell.q); } }}
      onDragOver={(e) => { if (interactive) e.preventDefault(); }}
      onDrop={(e) => { e.preventDefault(); const g = e.dataTransfer.getData("text/x-qstudio-gate"); const cell = cellAt(e); if (g && cell) h.onDropGate?.(g, cell.col, cell.q); }}>
      {interactive && Array.from({ length: cols }, (_, k) => <line key={"g" + k} x1={LEFT + k * CELL_W} x2={LEFT + k * CELL_W} y1={TOP} y2={TOP + c.num_qubits * CELL_H} stroke={th.grid} strokeDasharray="1 5" />)}
      {Array.from({ length: c.num_qubits }, (_, q) => <g key={q}>
        <text x={LEFT - 14} y={y(q) + 4} textAnchor="end" fontSize={12} fill={h.pending?.qubits.includes(q) ? th.highlight : th.text} fontFamily={th.mono}>q{q}</text>
        <line x1={LEFT - 6} x2={width - 10} y1={y(q)} y2={y(q)} stroke={th.axis} strokeWidth={1.2} /></g>)}
      {c.num_clbits > 0 && <g><text x={LEFT - 14} y={cy + 4} textAnchor="end" fontSize={12} fill={th.text} fontFamily={th.mono}>c[{c.num_clbits}]</text>
        <line x1={LEFT - 6} x2={width - 10} y1={cy - 2} y2={cy - 2} stroke={th.axis} /><line x1={LEFT - 6} x2={width - 10} y1={cy + 2} y2={cy + 2} stroke={th.axis} /></g>}
      {c.ops.map(glyph)}
    </svg></div>;
}
