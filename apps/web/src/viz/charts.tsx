// D3-based scientific charts. All styling is derived from the central viz theme (viz/theme.ts).
import React, { useMemo, useRef, useState } from "react";
import { scaleBand, scaleLinear, scaleLog } from "d3-scale";
import { line as d3line, symbol, symbolCircle, symbolDiamond, symbolSquare, symbolTriangle } from "d3-shape";
import { extent, max as d3max, min as d3min } from "d3-array";
import { format } from "d3-format";
import { LuDownload, LuTable, LuImage } from "react-icons/lu";
import { currentMode, vizTheme, VizTheme } from "./theme";
import { saveBlob } from "../lib/api";
import { useSession } from "../lib/session";

export function useViz(): VizTheme {
  const { theme } = useSession();
  return useMemo(() => vizTheme(theme || currentMode()), [theme]);
}

const SYMBOLS: Record<string, any> = { circle: symbolCircle, square: symbolSquare, triangle: symbolTriangle, diamond: symbolDiamond };

// ------------------------------------------------------------ export helpers
export function exportSvg(svg: SVGSVGElement, name: string, th: VizTheme) {
  const clone = svg.cloneNode(true) as SVGSVGElement;
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  const bg = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  bg.setAttribute("width", "100%"); bg.setAttribute("height", "100%"); bg.setAttribute("fill", th.background);
  clone.insertBefore(bg, clone.firstChild);
  inlineStyles(svg, clone);
  const data = new XMLSerializer().serializeToString(clone);
  saveBlob(new Blob([data], { type: "image/svg+xml" }), name.endsWith(".svg") ? name : name + ".svg");
  return data;
}
function inlineStyles(src: Element, dst: Element) {
  const cs = getComputedStyle(src);
  for (const p of ["fill", "stroke", "stroke-width", "stroke-dasharray", "font-size", "font-family", "font-weight", "opacity", "text-anchor", "dominant-baseline"]) {
    const v = cs.getPropertyValue(p); if (v) (dst as HTMLElement).style.setProperty(p, v);
  }
  for (let i = 0; i < src.children.length; i++) inlineStyles(src.children[i], dst.children[i]);
}
export async function exportPng(svg: SVGSVGElement, name: string, th: VizTheme, scale = 3) {
  const clone = svg.cloneNode(true) as SVGSVGElement;
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  inlineStyles(svg, clone);
  const { width, height } = svg.getBoundingClientRect();
  clone.setAttribute("width", String(width)); clone.setAttribute("height", String(height));
  const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(clone)], { type: "image/svg+xml" }));
  const img = new Image();
  await new Promise((ok, bad) => { img.onload = ok; img.onerror = bad; img.src = url; });
  const c = document.createElement("canvas"); c.width = width * scale; c.height = height * scale;
  const ctx = c.getContext("2d")!; ctx.fillStyle = th.background; ctx.fillRect(0, 0, c.width, c.height);
  ctx.scale(scale, scale); ctx.drawImage(img, 0, 0, width, height); URL.revokeObjectURL(url);
  c.toBlob((b) => b && saveBlob(b, name.endsWith(".png") ? name : name + ".png"), "image/png");
}

export function ChartFrame({ title, subtitle, children, table, name = "chart", svgRef, actions, note }:
  { title?: string; subtitle?: string; children: React.ReactNode; table?: { columns: string[]; rows: (string | number)[][] }; name?: string;
    svgRef?: React.RefObject<SVGSVGElement | null>; actions?: React.ReactNode; note?: React.ReactNode }) {
  const th = useViz(); const [showTable, setShowTable] = useState(false);
  return <div className="stack" style={{ gap: 6 }}>
    {(title || svgRef) && <div className="row between">
      <div>{title && <div style={{ fontWeight: 600 }}>{title}</div>}{subtitle && <div className="meta">{subtitle}</div>}</div>
      <div className="row">{actions}
        {table && <button className="btn sm ghost" aria-pressed={showTable} onClick={() => setShowTable(!showTable)} title="Accessible data table"><LuTable size={14} />{showTable ? "Chart" : "Table"}</button>}
        {svgRef && <>
          <button className="btn sm ghost" onClick={() => svgRef.current && exportSvg(svgRef.current, name, th)} title="Export SVG"><LuDownload size={14} />SVG</button>
          <button className="btn sm ghost" onClick={() => svgRef.current && exportPng(svgRef.current, name, th)} title="Export PNG (3×)"><LuImage size={14} />PNG</button></>}
      </div></div>}
    {showTable && table ? <div style={{ maxHeight: 360, overflow: "auto" }}><table className="table"><thead><tr>{table.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
      <tbody>{table.rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} className={typeof v === "number" ? "num" : ""}>{typeof v === "number" ? format(".6~g")(v) : v}</td>)}</tr>)}</tbody></table></div> : children}
    {note && <div className="meta">{note}</div>}
  </div>;
}

function useTip() {
  const [tip, setTip] = useState<{ x: number; y: number; text: string } | null>(null);
  const el = tip ? <div className="chart-tip" style={{ left: tip.x + 12, top: tip.y + 12 }}>{tip.text}</div> : null;
  return { el, show: (e: React.MouseEvent, text: string) => setTip({ x: e.clientX, y: e.clientY, text }), hide: () => setTip(null) };
}

// ------------------------------------------------------------------ bar chart
export type Bar = { label: string; value: number; lo?: number; hi?: number; highlight?: boolean; secondary?: number };
export function BarChart({ data, height = 260, yLabel, xLabel, title, subtitle, name, valueFormat = ".3~f", note, secondaryLabel, primaryLabel, yMax }:
  { data: Bar[]; height?: number; yLabel?: string; xLabel?: string; title?: string; subtitle?: string; name?: string; valueFormat?: string; note?: React.ReactNode;
    secondaryLabel?: string; primaryLabel?: string; yMax?: number }) {
  const th = useViz(); const ref = useRef<SVGSVGElement>(null); const tip = useTip();
  const width = Math.max(320, Math.min(1200, data.length * 46 + 90));
  const m = { t: 14, r: 12, b: data.length > 10 ? 70 : 44, l: 56 };
  const x = scaleBand().domain(data.map((d) => d.label)).range([m.l, width - m.r]).padding(0.25);
  const top = yMax ?? Math.max(1e-9, d3max(data, (d) => Math.max(d.hi ?? d.value, d.secondary ?? 0)) || 1) * 1.1;
  const y = scaleLinear().domain([0, top]).nice().range([height - m.b, m.t]);
  const fmt = format(valueFormat); const bw = x.bandwidth(); const hasSec = data.some((d) => d.secondary !== undefined);
  return <ChartFrame title={title} subtitle={subtitle} name={name || title || "bar-chart"} svgRef={ref} note={note}
    table={{ columns: ["label", primaryLabel || "value", ...(hasSec ? [secondaryLabel || "secondary"] : []), ...(data.some((d) => d.lo != null) ? ["95% CI low", "95% CI high"] : [])],
      rows: data.map((d) => [d.label, d.value, ...(hasSec ? [d.secondary ?? ""] : []), ...(d.lo != null ? [d.lo, d.hi ?? ""] : [])] as any) }}>
    <div className="chart" style={{ overflowX: "auto" }}>
      <svg ref={ref} width={width} height={height} role="img" aria-label={title || "Bar chart"} style={{ fontFamily: th.font }}>
        {y.ticks(5).map((t) => <g key={t}><line x1={m.l} x2={width - m.r} y1={y(t)} y2={y(t)} stroke={th.grid} />
          <text x={m.l - 8} y={y(t)} textAnchor="end" dominantBaseline="middle" fill={th.text} fontSize={11}>{fmt(t)}</text></g>)}
        <line x1={m.l} x2={width - m.r} y1={height - m.b} y2={height - m.b} stroke={th.axis} />
        {data.map((d) => {
          const bx = x(d.label)!; const w = hasSec ? bw / 2 : bw;
          return <g key={d.label} onMouseMove={(e) => tip.show(e, `${d.label}\n${primaryLabel || "value"}: ${fmt(d.value)}${d.secondary !== undefined ? `\n${secondaryLabel || "secondary"}: ${fmt(d.secondary)}` : ""}${d.lo != null ? `\n95% CI: [${fmt(d.lo)}, ${fmt(d.hi!)}]` : ""}`)} onMouseLeave={tip.hide}>
            <rect x={bx} y={y(d.value)} width={w} height={Math.max(0, y(0) - y(d.value))} fill={d.highlight ? th.highlight : th.series[0]} stroke={th.axis} strokeWidth={0.5} />
            {d.secondary !== undefined && <rect x={bx + w} y={y(d.secondary)} width={w} height={Math.max(0, y(0) - y(d.secondary))} fill="none" stroke={th.series[1]} strokeDasharray="4 3" strokeWidth={1.2} />}
            {d.lo != null && d.hi != null && <g stroke={th.textStrong} strokeWidth={1}>
              <line x1={bx + w / 2} x2={bx + w / 2} y1={y(d.lo)} y2={y(d.hi)} /><line x1={bx + w / 2 - 4} x2={bx + w / 2 + 4} y1={y(d.lo)} y2={y(d.lo)} /><line x1={bx + w / 2 - 4} x2={bx + w / 2 + 4} y1={y(d.hi)} y2={y(d.hi)} /></g>}
            <text x={bx + bw / 2} y={height - m.b + 14} textAnchor={data.length > 10 ? "end" : "middle"} fill={th.text} fontSize={11} fontFamily={th.mono}
              transform={data.length > 10 ? `rotate(-55 ${bx + bw / 2} ${height - m.b + 14})` : undefined}>{d.label}</text>
          </g>;
        })}
        {yLabel && <text transform={`translate(14 ${(height - m.b + m.t) / 2}) rotate(-90)`} textAnchor="middle" fill={th.text} fontSize={11}>{yLabel}</text>}
        {xLabel && <text x={(width + m.l) / 2} y={height - 4} textAnchor="middle" fill={th.text} fontSize={11}>{xLabel}</text>}
      </svg>
      {hasSec && <div className="legend" style={{ marginTop: 6 }}><span><svg width={14} height={10}><rect width={14} height={10} fill={th.series[0]} /></svg>{primaryLabel}</span>
        <span><svg width={14} height={10}><rect width={13} height={9} x={0.5} y={0.5} fill="none" stroke={th.series[1]} strokeDasharray="3 2" /></svg>{secondaryLabel}</span></div>}
    </div>{tip.el}
  </ChartFrame>;
}

// ------------------------------------------------------------- line / scatter
export type Series = { name: string; points: { x: number; y: number }[]; primary?: boolean };
export function LineChart({ series, height = 280, xLabel, yLabel, title, subtitle, name, scatter, logY, note, refLine }:
  { series: Series[]; height?: number; xLabel?: string; yLabel?: string; title?: string; subtitle?: string; name?: string; scatter?: boolean; logY?: boolean; note?: React.ReactNode;
    refLine?: { y: number; label: string } }) {
  const th = useViz(); const ref = useRef<SVGSVGElement>(null); const box = useRef<HTMLDivElement>(null); const tip = useTip();
  const [width, setWidth] = useState(720);
  React.useEffect(() => {
    if (!box.current) return; const ro = new ResizeObserver((e) => setWidth(Math.max(300, e[0].contentRect.width))); ro.observe(box.current); return () => ro.disconnect();
  }, []);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const vis = series.filter((s) => !hidden.has(s.name));
  const all = vis.flatMap((s) => s.points).filter((p) => Number.isFinite(p.x) && Number.isFinite(p.y));
  const m = { t: 12, r: 16, b: 40, l: 60 };
  const xs = extent(all, (p) => p.x) as [number, number]; const ysAll = all.map((p) => p.y).concat(refLine ? [refLine.y] : []);
  let ylo = d3min(ysAll) ?? 0, yhi = d3max(ysAll) ?? 1; if (ylo === yhi) { ylo -= 1; yhi += 1; }
  const x = scaleLinear().domain(xs[0] === undefined ? [0, 1] : xs[0] === xs[1] ? [xs[0] - 1, xs[1] + 1] : xs).nice().range([m.l, width - m.r]);
  const pos = ysAll.filter((v) => v > 0);
  const y = logY && pos.length ? scaleLog().domain([d3min(pos)!, d3max(pos)!]).nice().range([height - m.b, m.t]) : scaleLinear().domain([ylo, yhi]).nice().range([height - m.b, m.t]);
  const fx = format(".4~g");
  const styleOf = (i: number, s: Series) => ({ stroke: s.primary ? th.highlight : th.series[i % th.series.length], dash: th.dash[i % th.dash.length], marker: th.markers[i % th.markers.length] });
  return <ChartFrame title={title} subtitle={subtitle} name={name || title || "line-chart"} svgRef={ref} note={note}
    table={{ columns: ["series", "x", "y"], rows: vis.flatMap((s) => s.points.map((p) => [s.name, p.x, p.y])) }}>
    <div ref={box} className="chart">
      <svg ref={ref} width={width} height={height} role="img" aria-label={title || "Line chart"} style={{ fontFamily: th.font }}
        onMouseMove={(e) => {
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect(); const xv = x.invert(e.clientX - r.left);
          const lines = vis.map((s) => { const p = s.points.reduce((a, b) => Math.abs(b.x - xv) < Math.abs(a.x - xv) ? b : a, s.points[0]); return p ? `${s.name}: (${fx(p.x)}, ${fx(p.y)})` : ""; });
          tip.show(e, lines.filter(Boolean).join("\n"));
        }} onMouseLeave={tip.hide}>
        {y.ticks(5).map((t) => <g key={t}><line x1={m.l} x2={width - m.r} y1={y(t)} y2={y(t)} stroke={th.grid} />
          <text x={m.l - 8} y={y(t)} textAnchor="end" dominantBaseline="middle" fill={th.text} fontSize={11}>{fx(t)}</text></g>)}
        {x.ticks(8).map((t) => <text key={t} x={x(t)} y={height - m.b + 16} textAnchor="middle" fill={th.text} fontSize={11}>{fx(t)}</text>)}
        <line x1={m.l} x2={width - m.r} y1={height - m.b} y2={height - m.b} stroke={th.axis} /><line x1={m.l} x2={m.l} y1={m.t} y2={height - m.b} stroke={th.axis} />
        {refLine && <g><line x1={m.l} x2={width - m.r} y1={y(refLine.y)} y2={y(refLine.y)} stroke={th.highlight} strokeDasharray="2 4" />
          <text x={width - m.r} y={y(refLine.y) - 5} textAnchor="end" fill={th.highlight} fontSize={11}>{refLine.label}</text></g>}
        {vis.map((s, i) => { const st = styleOf(series.indexOf(s), s);
          const path = d3line<{ x: number; y: number }>().x((p) => x(p.x)).y((p) => y(p.y))(s.points.filter((p) => !logY || p.y > 0)) || "";
          const sym = symbol(SYMBOLS[st.marker], 34)();
          return <g key={s.name}>{!scatter && <path d={path} fill="none" stroke={st.stroke} strokeWidth={s.primary ? 2 : 1.5} strokeDasharray={st.dash} />}
            {(scatter || s.points.length <= 60) && s.points.map((p, k) => <path key={k} d={sym || ""} transform={`translate(${x(p.x)} ${y(p.y)})`} fill={scatter ? st.stroke : th.background} stroke={st.stroke} strokeWidth={1.2} />)}</g>; })}
        {yLabel && <text transform={`translate(14 ${(height - m.b + m.t) / 2}) rotate(-90)`} textAnchor="middle" fill={th.text} fontSize={11}>{yLabel}</text>}
        {xLabel && <text x={(width + m.l) / 2} y={height - 4} textAnchor="middle" fill={th.text} fontSize={11}>{xLabel}</text>}
      </svg>
      {series.length > 1 && <div className="legend" style={{ marginTop: 6 }}>{series.map((s, i) => { const st = styleOf(i, s);
        return <button key={s.name} className="btn sm ghost" aria-pressed={!hidden.has(s.name)} onClick={() => { const h = new Set(hidden); h.has(s.name) ? h.delete(s.name) : h.add(s.name); setHidden(h); }}
          style={{ opacity: hidden.has(s.name) ? 0.45 : 1 }}><svg width={26} height={10}><line x1={0} x2={26} y1={5} y2={5} stroke={st.stroke} strokeWidth={2} strokeDasharray={st.dash} />
          <path d={symbol(SYMBOLS[st.marker], 24)() || ""} transform="translate(13 5)" fill={th.background} stroke={st.stroke} /></svg>{s.name}</button>; })}</div>}
    </div>{tip.el}
  </ChartFrame>;
}

// -------------------------------------------------------------------- heatmap
export function Heatmap({ matrix, rowLabels, colLabels, title, subtitle, name, signed, cell = 34, selected, onSelect, format: f = ".3f", note }:
  { matrix: number[][]; rowLabels: string[]; colLabels: string[]; title?: string; subtitle?: string; name?: string; signed?: boolean; cell?: number;
    selected?: [number, number] | null; onSelect?: (rc: [number, number]) => void; format?: string; note?: React.ReactNode }) {
  const th = useViz(); const ref = useRef<SVGSVGElement>(null); const tip = useTip(); const fmt = format(f);
  const flat = matrix.flat(); const absMax = Math.max(1e-12, ...flat.map(Math.abs)); const lo = signed ? -absMax : Math.min(0, ...flat); const hi = signed ? absMax : Math.max(...flat, 1e-12);
  const norm = (v: number) => signed ? Math.abs(v) / absMax : (v - lo) / (hi - lo || 1);
  const ml = 60, mt = 50; const w = ml + colLabels.length * cell + 90; const h = mt + rowLabels.length * cell + 10;
  return <ChartFrame title={title} subtitle={subtitle} name={name || "heatmap"} svgRef={ref} note={note}
    table={{ columns: ["row", ...colLabels], rows: matrix.map((r, i) => [rowLabels[i], ...r]) }}>
    <div className="chart" style={{ overflowX: "auto" }}>
      <svg ref={ref} width={w} height={h} role="img" aria-label={title || "Heatmap"} style={{ fontFamily: th.font }}>
        {colLabels.map((c, j) => <text key={c} x={ml + j * cell + cell / 2} y={mt - 8} textAnchor="middle" fill={th.text} fontSize={10} fontFamily={th.mono}
          transform={colLabels.length > 8 ? `rotate(-50 ${ml + j * cell + cell / 2} ${mt - 8})` : undefined}>{c}</text>)}
        {rowLabels.map((r, i) => <text key={r} x={ml - 6} y={mt + i * cell + cell / 2} textAnchor="end" dominantBaseline="middle" fill={th.text} fontSize={10} fontFamily={th.mono}>{r}</text>)}
        {matrix.map((row, i) => row.map((v, j) => {
          const sel = selected && selected[0] === i && selected[1] === j;
          return <g key={`${i}-${j}`} onMouseMove={(e) => tip.show(e, `[${rowLabels[i]}, ${colLabels[j]}] = ${fmt(v)}`)} onMouseLeave={tip.hide} onClick={() => onSelect?.([i, j])} style={{ cursor: onSelect ? "pointer" : "default" }}>
            <rect x={ml + j * cell} y={mt + i * cell} width={cell - 1} height={cell - 1} fill={th.sequential(norm(v))} stroke={sel ? th.highlight : "none"} strokeWidth={sel ? 2 : 0} />
            {signed && v < -1e-12 && cell >= 22 && <text x={ml + j * cell + 4} y={mt + i * cell + 10} fill={norm(v) > 0.55 ? th.background : th.textStrong} fontSize={9}>−</text>}
            {cell >= 30 && <text x={ml + j * cell + cell / 2} y={mt + i * cell + cell / 2 + 3} textAnchor="middle" fontSize={8.5} fontFamily={th.mono}
              fill={norm(v) > 0.55 ? (th.mode === "dark" ? "#101010" : "#FFFFFF") : th.textStrong}>{Math.abs(v) < 5e-4 ? "0" : format(".2f")(v)}</text>}
          </g>;
        }))}
        <defs><linearGradient id="seqlegend" x1="0" x2="0" y1="1" y2="0"><stop offset="0" stopColor={th.sequential(0)} /><stop offset="1" stopColor={th.sequential(1)} /></linearGradient></defs>
        <rect x={ml + colLabels.length * cell + 20} y={mt} width={12} height={rowLabels.length * cell - 1} fill="url(#seqlegend)" stroke={th.axis} />
        <text x={ml + colLabels.length * cell + 38} y={mt + 8} fill={th.text} fontSize={10}>{signed ? `|v| ${fmt(absMax)}` : fmt(hi)}</text>
        <text x={ml + colLabels.length * cell + 38} y={mt + rowLabels.length * cell - 4} fill={th.text} fontSize={10}>{signed ? "0" : fmt(lo)}</text>
      </svg></div>{tip.el}
    {signed && <div className="meta">Luminance encodes magnitude; a “−” marker labels negative entries (no diverging colour map).</div>}
  </ChartFrame>;
}
