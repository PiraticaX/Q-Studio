import React, { useEffect, useRef, useState } from "react";
import SmilesDrawer from "smiles-drawer";
import { Button, Field, Notice, Panel } from "./ui";

type Atom = { element: string; xyz: [number, number, number] };
export type Structure = {
  label: string; format: "xyz" | "smiles"; unit?: string; path?: string; sha256?: string;
  atoms?: Atom[]; smiles?: string; png?: string; row?: number;
  energy?: number; bondLength?: number; measured?: number; classical?: number; quantum?: number;
};

function graph(smiles: string) {
  let parsed: Parameters<InstanceType<typeof SmilesDrawer.Drawer>["draw"]>[0] | null = null;
  try { SmilesDrawer.parse(smiles, value => { parsed = value; }, () => {}); } catch { /* Invalid graph */ }
  return parsed;
}

export function isValidSmiles(smiles: string): boolean {
  return smiles.length > 0 && smiles.length <= 512 && !!graph(smiles);
}

export function validStructures(job: any, result: any): Structure[] {
  const candidates: Structure[] = [...(job.structures ?? []), ...(result?.variational?.structures ?? [])];
  if (result?.analysis?.schema === "qstudio.esol/1") {
    for (const m of result.analysis.predictions ?? []) {
      if (typeof m.smiles !== "string") continue;
      candidates.push({ label: m.name, format: "smiles", smiles: m.smiles, png: m.png, row: m.row,
        measured: m.measured, classical: m.classical, quantum: m.quantum });
    }
  }
  const h2 = result?.variational?.note?.includes("H2 at 0.735 Å");
  if (h2 && !result.variational.structures) {
    candidates.push({ label: "H₂ at 0.735 Å", format: "xyz", unit: "angstrom", energy: result.variational.energy, bondLength: 0.735,
      atoms: [{element: "H", xyz: [0, 0, 0]}, {element: "H", xyz: [0.735, 0, 0]}] });
  }
  if (h2 && result.variational.structures) {
    const start = (job.structures ?? []).length;
    for (let i = start; i < start + result.variational.structures.length; i++) {
      candidates[i] = { ...candidates[i], label: "H₂ at 0.735 Å", energy: result.variational.energy, bondLength: 0.735 };
    }
  }
  return candidates.filter(s => s.format === "xyz" ? (
    s.unit === "angstrom" && Array.isArray(s.atoms) && s.atoms.length >= 1 && s.atoms.length <= 256 &&
    s.atoms.every(a => /^[A-Z][a-z]?$/.test(a.element) && Array.isArray(a.xyz) && a.xyz.length === 3 && a.xyz.every(Number.isFinite))
  ) : s.format === "smiles" && typeof s.smiles === "string" && s.smiles.length <= 512 && (!!s.png || !!graph(s.smiles)));
}

function Graph({ molecule }: {molecule: Structure}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const parsed = molecule.smiles && graph(molecule.smiles);
    if (molecule.png || !canvas.current) return;
    try {
      if (!parsed) throw new Error("Invalid SMILES");
      new SmilesDrawer.Drawer({width: 460, height: 290}).draw(parsed, canvas.current, "light", false);
      setError(false);
    } catch { setError(true); }
  }, [molecule]);
  if (molecule.png) return <img alt={`2D molecular structure of ${molecule.label}`} width={280} height={180}
    src={`data:image/png;base64,${molecule.png}`} style={{ maxWidth: "100%", height: "auto" }} />;
  return <>{error && <Notice tone="warn">The molecular graph could not be drawn.</Notice>}
    <canvas ref={canvas} role="img" aria-label={`2D molecular structure of ${molecule.label}`}
      width={460} height={290} style={{ maxWidth: "100%", background: "#fff" }} /></>;
}

const atomColors: Record<string,string> = { H: "#eeeeee", C: "#989898", O: "#ed6767", N: "#77a9fa", S: "#e1c14e", P: "#e49b48", Cl: "#73bd77", Li: "#c58ce9" };
function Coordinates({ molecule }: {molecule: Structure}) {
  const [yaw, setYaw] = useState(0.35), [pitch, setPitch] = useState(0.22), [zoom, setZoom] = useState(1);
  const drag = useRef<{x:number;y:number} | null>(null);
  const atoms = molecule.atoms!;
  const center = [0, 1, 2].map(i => atoms.reduce((sum,a) => sum + a.xyz[i], 0) / atoms.length);
  const radius = Math.max(0.3, ...atoms.map(a => Math.hypot(...a.xyz.map((x,i) => x - center[i]))));
  const projected = atoms.map((a,i) => {
    const [x,y,z] = a.xyz.map((v,d) => v - center[d]);
    const ax = x * Math.cos(yaw) + z * Math.sin(yaw);
    const az = z * Math.cos(yaw) - x * Math.sin(yaw);
    const ay = y * Math.cos(pitch) - az * Math.sin(pitch);
    const depth = az * Math.cos(pitch) + y * Math.sin(pitch);
    const scale = zoom * 94 / radius;
    return {i, element:a.element, x:210 + scale * ax, y:130 - scale * ay, depth};
  }).sort((a,b) => a.depth - b.depth);
  return <div className="stack">
    <div className="row wrap">
      <Button size="sm" onClick={() => setYaw(yaw - 0.25)}>Rotate left</Button>
      <Button size="sm" onClick={() => setYaw(yaw + 0.25)}>Rotate right</Button>
      <Button size="sm" onClick={() => setPitch(pitch + 0.25)}>Tilt</Button>
      <Button size="sm" onClick={() => setZoom(Math.min(2.5,zoom + 0.2))}>Zoom in</Button>
      <Button size="sm" onClick={() => setZoom(Math.max(0.4,zoom - 0.2))}>Zoom out</Button>
      <Button size="sm" onClick={() => {setYaw(0.35); setPitch(0.22); setZoom(1);}}>Reset view</Button>
    </div>
    <svg role="img" aria-label={`3D atomic coordinates of ${molecule.label}`} viewBox="0 0 420 260"
      style={{ maxWidth: 600, width:"100%", background:"var(--surface)", touchAction:"none", cursor:"grab" }}
      onPointerDown={e=>{e.currentTarget.setPointerCapture(e.pointerId); drag.current={x:e.clientX,y:e.clientY};}}
      onPointerMove={e=>{if(drag.current){setYaw(yaw+(e.clientX-drag.current.x)*0.012);setPitch(pitch+(e.clientY-drag.current.y)*0.012);drag.current={x:e.clientX,y:e.clientY};}}}
      onPointerUp={()=>{drag.current=null;}} onPointerCancel={()=>{drag.current=null;}}>
      {projected.map(p=><g key={p.i}><circle cx={p.x} cy={p.y} r={p.element === "H" ? 12 : 16} fill={atomColors[p.element] || "#b8a083"} stroke="#444" />
        <text x={p.x} y={p.y+4} textAnchor="middle" fill="#181818" fontSize="11">{p.element}</text></g>)}
    </svg>
    <p className="meta">{atoms.length} atoms · XYZ coordinates in Å · atom-only view</p>
    <details><summary>Atomic coordinates</summary><div style={{overflowX:"auto"}}><table className="table"><thead><tr><th>Atom</th><th>X (Å)</th><th>Y (Å)</th><th>Z (Å)</th></tr></thead>
      <tbody>{atoms.map((a,i)=><tr key={i}><td>{i+1} {a.element}</td>{a.xyz.map((x,d)=><td key={d}>{x}</td>)}</tr>)}</tbody></table></div></details>
  </div>;
}

export function MoleculeViewer({ structures, selectedRow }: { structures: Structure[]; selectedRow?: number }) {
  const [index, setIndex] = useState(() => Math.max(0, structures.findIndex(s => selectedRow !== undefined && s.row === selectedRow)));
  const m = structures[index] ?? structures[0];
  if (!m) return null;
  const delta = (x: number) => m.measured == null ? "Unavailable" : Math.abs(x-m.measured).toFixed(2);
  return <Panel title="Molecule visualisation"><div className="stack">
    {structures.length > 1 && <Field label="Molecule or geometry" htmlFor="structure-choice"><select className="select" id="structure-choice" value={index}
      onChange={e=>setIndex(Number(e.target.value))}>{structures.map((s,i)=><option key={i} value={i}>{s.label}</option>)}</select></Field>}
    <b>{m.label}</b>
    {m.format === "xyz" ? <Coordinates key={index} molecule={m} /> : <Graph molecule={m} />}
    {m.bondLength != null && <div className="meta">Recorded bond length {m.bondLength} Å</div>}
    {m.energy != null && <div className="meta">VQE electronic energy {m.energy.toFixed(6)} Hartree</div>}
    {m.measured != null && m.classical != null && m.quantum != null && <div className="stack">
      <span>Measured solubility {m.measured.toFixed(2)} log₁₀(mol/L)</span>
      <span>Classical prediction {m.classical.toFixed(2)} · absolute error {delta(m.classical)}</span>
      <span>Quantum prediction {m.quantum.toFixed(2)} · absolute error {delta(m.quantum)}</span>
    </div>}
    {m.smiles && <div className="mono meta" style={{overflowWrap:"anywhere"}}>{m.smiles}</div>}
    {m.path && <div className="mono meta" style={{overflowWrap:"anywhere"}}>{m.path} {m.sha256 && `· SHA-256 ${m.sha256}`}</div>}
  </div></Panel>;
}
