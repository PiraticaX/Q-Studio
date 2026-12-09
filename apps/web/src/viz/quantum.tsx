// Quantum-state visualisations: Bloch sphere, Q-sphere, statevector explorer, density matrix,
// measurement histogram with confidence intervals and a 3D surface/scatter renderer.
// All views render only data that the simulator actually produced.
import React, { useMemo, useRef, useState } from "react";
import { format } from "d3-format";
import { LuRotateCcw } from "react-icons/lu";
import { BarChart, ChartFrame, Heatmap, useViz } from "./charts";
import { Badge, Notice, Seg } from "../components/ui";

type V3 = [number, number, number];

// ----------------------------------------------------------------- 3D camera
function useOrbit(initial = { yaw: -0.65, pitch: 0.38, zoom: 1 }) {
  const [cam, setCam] = useState(initial);
  const drag = useRef<{ x: number; y: number } | null>(null);
  const handlers = {
    onPointerDown: (e: React.PointerEvent) => { drag.current = { x: e.clientX, y: e.clientY }; (e.target as Element).setPointerCapture?.(e.pointerId); },
    onPointerMove: (e: React.PointerEvent) => {
      if (!drag.current) return;
      const dx = e.clientX - drag.current.x, dy = e.clientY - drag.current.y; drag.current = { x: e.clientX, y: e.clientY };
      setCam((c) => ({ ...c, yaw: c.yaw + dx * 0.01, pitch: Math.max(-1.5, Math.min(1.5, c.pitch + dy * 0.01)) }));
    },
    onPointerUp: () => { drag.current = null; },
    onWheel: (e: React.WheelEvent) => { setCam((c) => ({ ...c, zoom: Math.max(0.5, Math.min(2.5, c.zoom * (e.deltaY > 0 ? 0.92 : 1.08))) })); },
    onKeyDown: (e: React.KeyboardEvent) => {
      const step = 0.1;
      if (e.key === "ArrowLeft") setCam((c) => ({ ...c, yaw: c.yaw - step }));
      if (e.key === "ArrowRight") setCam((c) => ({ ...c, yaw: c.yaw + step }));
      if (e.key === "ArrowUp") setCam((c) => ({ ...c, pitch: Math.max(-1.5, c.pitch - step) }));
      if (e.key === "ArrowDown") setCam((c) => ({ ...c, pitch: Math.min(1.5, c.pitch + step) }));
      if (e.key === "+" || e.key === "=") setCam((c) => ({ ...c, zoom: Math.min(2.5, c.zoom * 1.1) }));
      if (e.key === "-") setCam((c) => ({ ...c, zoom: Math.max(0.5, c.zoom / 1.1) }));
    },
  };
  // Physics convention: z up. Project (x, y, z) with yaw about z, then pitch about the screen x axis.
  const project = (p: V3, size: number): { x: number; y: number; depth: number } => {
    const [x, y, z] = p; const cy = Math.cos(cam.yaw), sy = Math.sin(cam.yaw), cp = Math.cos(cam.pitch), sp = Math.sin(cam.pitch);
    const x1 = x * cy - y * sy, y1 = x * sy + y * cy;
    const sx = x1, depth = y1 * cp + z * sp, sz = z * cp - y1 * sp;
    const s = size * 0.36 * cam.zoom;
    return { x: size / 2 + sx * s, y: size / 2 - sz * s, depth };
  };
  return { cam, setCam, reset: () => setCam(initial), handlers, project };
}

function circlePath(project: any, size: number, f: (t: number) => V3, n = 96) {
  const pts = Array.from({ length: n + 1 }, (_, i) => project(f((i / n) * 2 * Math.PI), size));
  const front: string[] = [], back: string[] = [];
  for (let i = 0; i < n; i++) { const a = pts[i], b = pts[i + 1]; (((a.depth + b.depth) / 2) <= 0 ? front : back).push(`M${a.x},${a.y}L${b.x},${b.y}`); }
  return { front: front.join(""), back: back.join("") };
}

// --------------------------------------------------------------- Bloch sphere
export type BlochState = { qubit: number; bloch: [number, number, number]; purity: number };
export function BlochSphere({ states, size = 300, title }: { states: BlochState[]; size?: number; title?: string }) {
  const th = useViz(); const ref = useRef<SVGSVGElement>(null);
  const [sel, setSel] = useState(states[0]?.qubit ?? 0);
  const orbit = useOrbit(); const P = (p: V3) => orbit.project(p, size);
  const st = states.find((s) => s.qubit === sel) || states[0];
  if (!st) return null;
  const [bx, by, bz] = st.bloch; const r = Math.sqrt(bx * bx + by * by + bz * bz);
  const eq = circlePath(orbit.project, size, (t) => [Math.cos(t), Math.sin(t), 0]);
  const mer1 = circlePath(orbit.project, size, (t) => [Math.cos(t), 0, Math.sin(t)]);
  const mer2 = circlePath(orbit.project, size, (t) => [0, Math.cos(t), Math.sin(t)]);
  const o = P([0, 0, 0]), tip = P(st.bloch), zproj = P([0, 0, bz]);
  const axes: [V3, string][] = [[[1.18, 0, 0], "|+⟩ x"], [[-1.18, 0, 0], "|−⟩"], [[0, 1.18, 0], "|+i⟩ y"], [[0, -1.18, 0], "|−i⟩"], [[0, 0, 1.2], "|0⟩ z"], [[0, 0, -1.22], "|1⟩"]];
  const f = format("+.4f"); const theta = Math.acos(Math.max(-1, Math.min(1, r > 1e-9 ? bz / r : 1))); const phi = Math.atan2(by, bx);
  return <ChartFrame title={title || "Bloch sphere"} subtitle="Reduced single-qubit state (simulator only)" name={`bloch-q${st.qubit}`} svgRef={ref}
    table={{ columns: ["qubit", "⟨X⟩", "⟨Y⟩", "⟨Z⟩", "|r|", "purity"], rows: states.map((s) => [`q${s.qubit}`, ...s.bloch, Math.hypot(...s.bloch), s.purity]) }}
    actions={<button className="btn sm ghost" onClick={orbit.reset} title="Reset camera"><LuRotateCcw size={14} /></button>}>
    <div className="row top wrap" style={{ gap: 16 }}>
      <svg ref={ref} width={size} height={size} tabIndex={0} role="img" aria-label={`Bloch sphere for qubit ${st.qubit}: x ${f(bx)}, y ${f(by)}, z ${f(bz)}`}
        style={{ cursor: "grab", touchAction: "none", fontFamily: th.font }} {...orbit.handlers}>
        <circle cx={size / 2} cy={size / 2} r={size * 0.36 * orbit.cam.zoom} fill={th.surface} fillOpacity={0.35} stroke={th.axis} />
        {[eq, mer1, mer2].map((c, i) => <g key={i}><path d={c.back} stroke={th.axis} strokeDasharray="3 4" fill="none" /><path d={c.front} stroke={i === 0 ? th.series[1] : th.axis} fill="none" /></g>)}
        {axes.map(([p, label]) => { const q = P(p); const a = P([p[0] / 1.2, p[1] / 1.2, p[2] / 1.2]);
          return <g key={label}><line x1={o.x} y1={o.y} x2={a.x} y2={a.y} stroke={th.axis} strokeWidth={0.8} />
            <text x={q.x} y={q.y} textAnchor="middle" dominantBaseline="middle" fill={th.text} fontSize={11} fontFamily={th.mono}>{label}</text></g>; })}
        <line x1={tip.x} y1={tip.y} x2={zproj.x} y2={zproj.y} stroke={th.text} strokeDasharray="2 3" />
        <line x1={o.x} y1={o.y} x2={tip.x} y2={tip.y} stroke={th.highlight} strokeWidth={2.5} />
        <circle cx={tip.x} cy={tip.y} r={5} fill={th.highlight} />
        <circle cx={o.x} cy={o.y} r={2} fill={th.textStrong} />
      </svg>
      <div className="stack" style={{ minWidth: 190 }}>
        {states.length > 1 && <label className="field"><span className="label">Qubit</span>
          <select className="select" value={sel} onChange={(e) => setSel(Number(e.target.value))}>{states.map((s) => <option key={s.qubit} value={s.qubit}>q{s.qubit}</option>)}</select></label>}
        <table className="table"><tbody>
          <tr><td>⟨X⟩</td><td className="num">{f(bx)}</td></tr><tr><td>⟨Y⟩</td><td className="num">{f(by)}</td></tr><tr><td>⟨Z⟩</td><td className="num">{f(bz)}</td></tr>
          <tr><td>|r|</td><td className="num">{format(".4f")(r)}</td></tr><tr><td>θ</td><td className="num">{r > 1e-6 ? format(".4f")(theta) : "—"}</td></tr>
          <tr><td>φ</td><td className="num">{r > 1e-6 && Math.hypot(bx, by) > 1e-6 ? format(".4f")(phi) : "—"}</td></tr>
          <tr><td>Purity</td><td className="num">{format(".4f")(st.purity)}</td></tr>
          <tr><td>P(0) / P(1)</td><td className="num">{format(".3f")((1 + bz) / 2)} / {format(".3f")((1 - bz) / 2)}</td></tr></tbody></table>
        {st.purity < 0.999 && <Badge tone="info">Mixed reduced state (|r| &lt; 1)</Badge>}
        <div className="meta">Drag or use arrow keys to rotate; scroll or +/− to zoom.</div>
      </div></div>
    <div className="meta">A single-qubit Bloch vector is a reduced state. For entangled qubits it shrinks toward the centre and does not capture correlations.</div>
  </ChartFrame>;
}

// ------------------------------------------------------------------- Q-sphere
export function QSphere({ data, n, size = 340 }: { data: any; n: number; size?: number }) {
  const th = useViz(); const ref = useRef<SVGSVGElement>(null); const orbit = useOrbit({ yaw: -0.4, pitch: 0.25, zoom: 1 });
  const [threshold, setThreshold] = useState(0.001); const [sel, setSel] = useState<string | null>(null);
  const pts = (data?.points || []).filter((p: any) => p.probability >= threshold);
  const hidden = (data?.points || []).length - pts.length + (data?.hidden_states || 0);
  const proj = pts.map((p: any) => ({ p, s: orbit.project(p.xyz, size) })).sort((a: any, b: any) => b.s.depth - a.s.depth);
  const o = orbit.project([0, 0, 0], size);
  const lat = [0.25, 0.5, 0.75].map((k) => circlePath(orbit.project, size, (t) => [Math.sin(Math.PI * k) * Math.cos(t), Math.sin(Math.PI * k) * Math.sin(t), Math.cos(Math.PI * k)]));
  const maxMag = Math.max(...pts.map((p: any) => p.magnitude), 1e-9);
  const phaseLum = (ph: number) => th.sequential(0.35 + 0.65 * ((ph + Math.PI) / (2 * Math.PI)));
  const selected = pts.find((p: any) => p.basis === sel);
  return <ChartFrame title="Q-sphere" subtitle={`${n} qubits · latitude = Hamming weight · ${data?.note || ""}`} name="qsphere" svgRef={ref}
    table={{ columns: ["basis", "probability", "magnitude", "phase (rad)"], rows: pts.map((p: any) => [p.basis, p.probability, p.magnitude, p.phase]) }}
    actions={<button className="btn sm ghost" onClick={orbit.reset} title="Reset camera"><LuRotateCcw size={14} /></button>}
    note={hidden > 0 ? `${hidden} basis state(s) below the ${threshold} probability threshold are hidden.` : undefined}>
    <div className="row top wrap" style={{ gap: 16 }}>
      <svg ref={ref} width={size} height={size} tabIndex={0} role="img" aria-label="Q-sphere" style={{ cursor: "grab", touchAction: "none", fontFamily: th.font }} {...orbit.handlers}>
        <circle cx={size / 2} cy={size / 2} r={size * 0.36 * orbit.cam.zoom} fill={th.surface} fillOpacity={0.3} stroke={th.axis} />
        {lat.map((c, i) => <g key={i}><path d={c.back} stroke={th.grid} strokeDasharray="2 4" fill="none" /><path d={c.front} stroke={th.axis} fill="none" /></g>)}
        {proj.map(({ p, s }: any) => {
          const rad = 3 + 11 * (p.magnitude / maxMag); const isSel = p.basis === sel;
          return <g key={p.basis} onClick={() => setSel(p.basis)} style={{ cursor: "pointer" }}>
            <line x1={o.x} y1={o.y} x2={s.x} y2={s.y} stroke={th.axis} strokeWidth={0.8} />
            <circle cx={s.x} cy={s.y} r={rad} fill={phaseLum(p.phase)} stroke={isSel ? th.highlight : th.textStrong} strokeWidth={isSel ? 2.5 : 0.8} opacity={s.depth > 0 ? 0.55 : 1}>
              <title>{`|${p.basis}⟩  p=${p.probability.toFixed(4)}  phase=${p.phase.toFixed(3)} rad`}</title></circle>
            {n <= 5 && <text x={s.x + rad + 3} y={s.y + 3} fill={th.text} fontSize={10} fontFamily={th.mono}>{p.basis}</text>}
          </g>;
        })}
      </svg>
      <div className="stack" style={{ minWidth: 200 }}>
        <label className="field"><span className="label">Probability threshold</span>
          <select className="select" value={threshold} onChange={(e) => setThreshold(Number(e.target.value))}>
            {[0, 1e-4, 1e-3, 1e-2, 5e-2].map((v) => <option key={v} value={v}>{v === 0 ? "show all" : v}</option>)}</select></label>
        <div className="meta">Marker size ∝ |amplitude|; luminance encodes phase (−π dark → +π light).</div>
        <svg width={180} height={14}><defs><linearGradient id="phasegrad"><stop offset="0" stopColor={phaseLum(-Math.PI)} /><stop offset="1" stopColor={phaseLum(Math.PI)} /></linearGradient></defs>
          <rect width={180} height={10} fill="url(#phasegrad)" stroke={th.axis} /></svg>
        <div className="row between meta"><span>−π</span><span>0</span><span>+π</span></div>
        {selected && <table className="table"><tbody>
          <tr><td>Basis</td><td className="num">|{selected.basis}⟩</td></tr>
          <tr><td>Amplitude</td><td className="num">{selected.amplitude[0].toFixed(4)} {selected.amplitude[1] >= 0 ? "+" : "−"} {Math.abs(selected.amplitude[1]).toFixed(4)}i</td></tr>
          <tr><td>Probability</td><td className="num">{selected.probability.toFixed(5)}</td></tr>
          <tr><td>Relative phase</td><td className="num">{selected.phase.toFixed(4)} rad</td></tr></tbody></table>}
      </div></div>
  </ChartFrame>;
}

// --------------------------------------------------------- statevector table
export function StatevectorTable({ sv, n }: { sv: [number, number][]; n: number }) {
  const [sort, setSort] = useState<"index" | "prob">("prob"); const [q, setQ] = useState(""); const [sci, setSci] = useState(false); const [prec, setPrec] = useState(5);
  const rows = useMemo(() => sv.map(([re, im], i) => ({ i, b: i.toString(2).padStart(n, "0"), re, im, mag: Math.hypot(re, im), ph: Math.atan2(im, re), p: re * re + im * im })), [sv, n]);
  const total = rows.reduce((a, r) => a + r.p, 0);
  const vis = rows.filter((r) => !q || r.b.includes(q) || String(r.i) === q).sort((a, b) => sort === "prob" ? b.p - a.p : a.i - b.i).slice(0, 1024);
  const f = (v: number) => sci ? v.toExponential(prec - 1) : v.toFixed(prec);
  return <div className="stack">
    <div className="row wrap">
      <input className="input" style={{ width: 200 }} placeholder="Filter bitstring or index" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter states" />
      <Seg value={sort} onChange={setSort} label="Sort" options={[{ id: "prob", label: "By probability" }, { id: "index", label: "By index" }]} />
      <Seg value={sci ? "sci" : "dec"} onChange={(v) => setSci(v === "sci")} label="Notation" options={[{ id: "dec", label: "Decimal" }, { id: "sci", label: "Scientific" }]} />
      <select className="select" style={{ width: 110 }} value={prec} onChange={(e) => setPrec(Number(e.target.value))} aria-label="Precision">{[3, 5, 8, 12].map((p) => <option key={p} value={p}>{p} digits</option>)}</select>
      <span className="grow" />
      <Badge tone={Math.abs(total - 1) < 1e-9 ? "ok" : "warn"}>Σp = {total.toFixed(12)}</Badge>
    </div>
    <div style={{ maxHeight: 420, overflow: "auto" }}><table className="table">
      <thead><tr><th className="num">Index</th><th>Basis (q{n - 1}…q0)</th><th className="num">Re</th><th className="num">Im</th><th className="num">|a|</th><th className="num">Phase</th><th className="num">Probability</th></tr></thead>
      <tbody>{vis.map((r) => <tr key={r.i}><td className="num">{r.i}</td><td className="mono">|{r.b}⟩</td><td className="num">{f(r.re)}</td><td className="num">{f(r.im)}</td>
        <td className="num">{f(r.mag)}</td><td className="num">{r.mag > 1e-12 ? r.ph.toFixed(4) : "—"}</td><td className="num">{f(r.p)}</td></tr>)}</tbody></table></div>
    <div className="meta">Little-endian: qubit 0 is the right-most bit. Numerical tolerance for normalisation 1e-9. Showing {vis.length} of {rows.length} amplitudes.</div>
  </div>;
}

// ------------------------------------------------------------ density matrix
export function DensityView({ rho, diagnostics, n }: { rho: [number, number][][]; diagnostics?: any; n: number }) {
  const [mode, setMode] = useState<"re" | "im" | "abs" | "phase">("abs"); const [sel, setSel] = useState<[number, number] | null>(null);
  const labels = rho.map((_, i) => i.toString(2).padStart(n, "0"));
  const m = rho.map((row) => row.map(([a, b]) => mode === "re" ? a : mode === "im" ? b : mode === "abs" ? Math.hypot(a, b) : (Math.hypot(a, b) > 1e-9 ? Math.atan2(b, a) : 0)));
  return <div className="stack">
    <div className="row wrap"><Seg value={mode} onChange={setMode} label="Component" options={[{ id: "abs", label: "|ρ|" }, { id: "re", label: "Re ρ" }, { id: "im", label: "Im ρ" }, { id: "phase", label: "arg ρ" }]} />
      {diagnostics && <><Badge tone={Math.abs(diagnostics.trace - 1) < 1e-8 ? "ok" : "warn"}>Tr ρ = {diagnostics.trace.toFixed(8)}</Badge>
        <Badge tone={diagnostics.hermiticity_error < 1e-9 ? "ok" : "warn"}>Hermitian (err {diagnostics.hermiticity_error.toExponential(1)})</Badge>
        <Badge tone={diagnostics.positive_semidefinite ? "ok" : "err"}>λmin = {diagnostics.min_eigenvalue.toExponential(2)}</Badge>
        <Badge>Purity Tr ρ² = {diagnostics.purity.toFixed(5)}</Badge></>}</div>
    <Heatmap matrix={m} rowLabels={labels} colLabels={labels} signed={mode === "re" || mode === "im" || mode === "phase"} cell={n <= 3 ? 40 : n === 4 ? 26 : 16}
      title={`Density matrix (${mode})`} name="density-matrix" selected={sel} onSelect={setSel}
      note={sel ? `ρ[${labels[sel[0]]}, ${labels[sel[1]]}] = ${rho[sel[0]][sel[1]][0].toFixed(6)} ${rho[sel[0]][sel[1]][1] >= 0 ? "+" : "−"} ${Math.abs(rho[sel[0]][sel[1]][1]).toFixed(6)}i` : "Select a cell for its exact value."} />
    {diagnostics?.eigenvalues && <div className="meta">Eigenvalues: {diagnostics.eigenvalues.slice(0, 8).map((v: number) => v.toFixed(5)).join(", ")}</div>}
  </div>;
}

// --------------------------------------------------------------- histogram
function wilson(k: number, n: number, z = 1.96) {
  if (!n) return [0, 0];
  const p = k / n; const d = 1 + z * z / n; const c = (p + z * z / (2 * n)) / d; const h = (z * Math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / d;
  return [Math.max(0, c - h), Math.min(1, c + h)];
}
export function Histogram({ counts, probabilities, title = "Measurement outcomes", maxBars = 64, compare, probabilitySource = "simulator" }: { counts?: Record<string, number> | null; probabilities?: Record<string, number> | null; title?: string; maxBars?: number; compare?: { label: string; dist: Record<string, number> }; probabilitySource?: "simulator" | "provider" }) {
  const [view, setView] = useState<"prob" | "counts" | "cdf">("prob");
  if (!counts && !probabilities) return <Notice>No measurement data: the circuit has no measurements or no shots were sampled.</Notice>;
  const shots = counts ? Object.values(counts).reduce((a, b) => a + b, 0) : 0;
  let keys = Object.keys(counts || probabilities || {}).sort();
  if (compare) keys = Array.from(new Set([...keys, ...Object.keys(compare.dist)])).sort();
  if (keys.length > maxBars) keys = keys.sort((a, b) => ((counts?.[b] ?? probabilities?.[b] ?? 0) - (counts?.[a] ?? probabilities?.[a] ?? 0))).slice(0, maxBars).sort();
  const mx = Math.max(...keys.map((k) => counts ? counts[k] || 0 : probabilities![k] || 0));
  let acc = 0;
  const data = keys.map((k) => {
    const c = counts?.[k] || 0; const p = counts ? c / shots : probabilities![k] || 0; acc += p;
    const [lo, hi] = counts ? wilson(c, shots) : [undefined, undefined];
    return view === "counts" ? { label: k, value: c, highlight: c === mx } :
      view === "cdf" ? { label: k, value: acc } : { label: k, value: p, lo, hi, highlight: (counts ? c : p) === mx, secondary: compare ? compare.dist[k] || 0 : probabilities && counts ? probabilities[k] || 0 : undefined };
  });
  return <div className="stack">
    <div className="row wrap"><Seg value={view} onChange={setView} label="Histogram view" options={[{ id: "prob", label: "Probability" }, { id: "counts", label: "Counts" }, { id: "cdf", label: "Cumulative" }]} />
      {counts && <Badge>{shots.toLocaleString()} shots</Badge>}<Badge>{Object.keys(counts || probabilities || {}).length} outcomes</Badge></div>
    <BarChart data={data as any} title={title} name="histogram" yLabel={view === "counts" ? "Counts" : view === "cdf" ? "Cumulative probability" : "Probability"}
      xLabel="Classical register (bit 0 right-most)" valueFormat={view === "counts" ? "d" : ".3~f"} yMax={view === "cdf" ? 1 : undefined}
      primaryLabel={counts ? "sampled frequency" : probabilitySource === "provider" ? "provider-reported probability" : "exact probability"} secondaryLabel={compare ? compare.label : "exact probability"}
      note={counts ? "Error bars: 95% Wilson score intervals for the sampled frequency. Counts are statistics, not an observed quantum state." : probabilitySource === "provider" ? "Probabilities as reported by the provider (no per-shot samples were returned)." : "Exact probabilities from the simulator."} />
  </div>;
}

// ---------------------------------------------------------------- 3D plots
export function Plot3D({ kind, points, grid, xLabel = "x", yLabel = "y", zLabel = "z", title, size = 420 }:
  { kind: "surface" | "scatter3d"; points?: V3[]; grid?: { xs: number[]; ys: number[]; z: number[][] }; xLabel?: string; yLabel?: string; zLabel?: string; title?: string; size?: number }) {
  const th = useViz(); const ref = useRef<SVGSVGElement>(null); const orbit = useOrbit({ yaw: -0.8, pitch: 0.5, zoom: 1 });
  const all: V3[] = kind === "surface" && grid ? grid.ys.flatMap((y, j) => grid.xs.map((x, i) => [x, y, grid.z[j][i]] as V3)) : points || [];
  if (!all.length) return <Notice>No data.</Notice>;
  const ext = [0, 1, 2].map((k) => [Math.min(...all.map((p) => p[k])), Math.max(...all.map((p) => p[k]))]);
  const nrm = (p: V3): V3 => p.map((v, k) => ext[k][1] === ext[k][0] ? 0 : ((v - ext[k][0]) / (ext[k][1] - ext[k][0])) * 2 - 1) as V3;
  const P = (p: V3) => orbit.project(nrm(p), size);
  const zt = (z: number) => ext[2][1] === ext[2][0] ? 0.5 : (z - ext[2][0]) / (ext[2][1] - ext[2][0]);
  let shapes: React.ReactNode[] = [];
  if (kind === "surface" && grid) {
    const quads: { d: string; depth: number; z: number }[] = [];
    for (let j = 0; j < grid.ys.length - 1; j++) for (let i = 0; i < grid.xs.length - 1; i++) {
      const c: V3[] = [[grid.xs[i], grid.ys[j], grid.z[j][i]], [grid.xs[i + 1], grid.ys[j], grid.z[j][i + 1]], [grid.xs[i + 1], grid.ys[j + 1], grid.z[j + 1][i + 1]], [grid.xs[i], grid.ys[j + 1], grid.z[j + 1][i]]];
      const pr = c.map(P); quads.push({ d: `M${pr.map((q) => `${q.x},${q.y}`).join("L")}Z`, depth: pr.reduce((a, q) => a + q.depth, 0) / 4, z: c.reduce((a, q) => a + q[2], 0) / 4 });
    }
    quads.sort((a, b) => b.depth - a.depth);
    shapes = quads.map((q, k) => <path key={k} d={q.d} fill={th.sequential(0.15 + 0.85 * zt(q.z))} stroke={th.axis} strokeWidth={0.3} />);
  } else {
    shapes = all.map((p) => ({ p, s: P(p) })).sort((a, b) => b.s.depth - a.s.depth).map(({ p, s }, k) =>
      <circle key={k} cx={s.x} cy={s.y} r={3.5} fill={th.sequential(0.2 + 0.8 * zt(p[2]))} stroke={th.textStrong} strokeWidth={0.5}><title>{`(${p.map((v) => v.toPrecision(4)).join(", ")})`}</title></circle>);
  }
  const corners: V3[] = [[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1]];
  const box = corners.map((c) => orbit.project(c, size));
  const lab = (p: V3, t: string) => { const q = orbit.project(p, size); return <text x={q.x} y={q.y} fill={th.text} fontSize={11} textAnchor="middle">{t}</text>; };
  return <ChartFrame title={title} name={title || "plot3d"} svgRef={ref} actions={<button className="btn sm ghost" onClick={orbit.reset}><LuRotateCcw size={14} /></button>}
    table={{ columns: [xLabel, yLabel, zLabel], rows: all.slice(0, 5000) as any }}>
    <svg ref={ref} width={size} height={size} tabIndex={0} role="img" aria-label={title || "3D plot"} style={{ cursor: "grab", touchAction: "none", fontFamily: th.font }} {...orbit.handlers}>
      <path d={`M${box.map((b) => `${b.x},${b.y}`).join("L")}Z`} fill="none" stroke={th.axis} />
      {[[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([x, y], k) => { const a = orbit.project([x, y, -1], size), b = orbit.project([x, y, 1], size); return <line key={k} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={th.grid} />; })}
      {shapes}
      {lab([1.25, -1, -1], xLabel)}{lab([-1, 1.25, -1], yLabel)}{lab([-1, -1, 1.2], zLabel)}
    </svg>
    <div className="meta">z range [{ext[2][0].toPrecision(4)}, {ext[2][1].toPrecision(4)}] · luminance encodes z · drag to rotate</div>
  </ChartFrame>;
}
