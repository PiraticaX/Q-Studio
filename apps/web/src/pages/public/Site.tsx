// Public website: landing, features, pricing, documentation and contact.
import React, { useState } from "react";
import { LuArrowRight, LuAtom, LuCode, LuChartLine, LuCpu, LuGitBranch, LuShield, LuServer, LuFlaskConical, LuBrainCircuit, LuWaypoints, LuMoon, LuSun, LuMail } from "react-icons/lu";
import { Link } from "../../lib/router";
import { useSession } from "../../lib/session";
import { get, post } from "../../lib/api";
import { Badge, Button, ErrorNotice, Field, Notice, SkeletonRows, useAsync } from "../../components/ui";
import { CircuitView } from "../../circuit/CircuitView";
import { fromQsir } from "../../circuit/model";

export function SiteChrome({ children }: { children: React.ReactNode }) {
  const s = useSession();
  return <div className="site">
    <header className="site-nav">
      <Link to="/" className="row" aria-label="Q-Studio home"><img src="/brand/qiris-mark-64.png" width={32} height={32} alt="QIRIS logo" />
        <div><div style={{ fontWeight: 700, letterSpacing: ".02em" }}>Q-Studio</div><div className="meta">by QIRIS</div></div></Link>
      <nav aria-label="Primary"><Link to="/features">Features</Link><Link to="/pricing">Pricing</Link><Link to="/docs">Documentation</Link><Link to="/contact">Contact</Link></nav>
      <div className="row">
        <Button variant="ghost" size="sm" icon={s.theme === "dark" ? <LuSun size={15} /> : <LuMoon size={15} />} aria-label="Toggle theme" onClick={() => s.setTheme(s.theme === "dark" ? "light" : "dark")} />
        {s.user ? <Link to="/app" className="btn primary sm">Open workspace</Link> : <><Link to="/login" className="btn sm ghost">Sign in</Link><Link to="/register" className="btn primary sm">Create account</Link></>}
      </div>
    </header>
    <main className="site-main">{children}</main>
    <footer className="site-foot">
      <div className="site-foot-main">
        <div className="site-foot-brand"><div className="row"><img src="/brand/qiris-mark-32.png" width={24} height={24} alt="" /><strong>Q-Studio</strong></div><p>Quantum research infrastructure for precise, reproducible work.</p><small>QIRIS Private Limited <span>·</span> Powered by Aion-IA: A Quantum Research Company</small></div>
        <div className="site-foot-links"><div><span>Explore</span><Link to="/features">Capabilities</Link><Link to="/docs">Documentation</Link><Link to="/pricing">Pricing</Link></div><div><span>Company</span><Link to="/contact">Contact</Link><a href="mailto:info@qiris.in">info@qiris.in</a><Link to="/privacy">Privacy</Link></div></div>
      </div>
      <div className="site-foot-bottom"><span>© {new Date().getFullYear()} QIRIS Private Limited. All rights reserved.</span><div className="row"><Link to="/terms">Terms</Link><Link to="/privacy">Privacy</Link><span className="site-status"><i /> Systems operational</span></div></div>
    </footer></div>;
}

const BELL = { num_qubits: 3, num_clbits: 3, name: "ghz", operations: [
  { id: "a", gate: "h", qubits: [0] }, { id: "b", gate: "cx", qubits: [0, 1] }, { id: "c", gate: "cx", qubits: [1, 2] }, { id: "d", gate: "ry", qubits: [2], params: [0.7853981633974483] },
  { id: "e", gate: "measure", qubits: [0], clbits: [0] }, { id: "f", gate: "measure", qubits: [1], clbits: [1] }, { id: "g", gate: "measure", qubits: [2], clbits: [2] }] };

const FEATURES = [
  { icon: <LuCode size={22} />, title: "Multi-framework editor", text: "Write Qiskit, PennyLane, Cirq or OpenQASM with syntax highlighting, diagnostics, completion, search and autosave." },
  { icon: <LuWaypoints size={22} />, title: "Visual circuit designer", text: "Place gates, controls, measurements and classical conditions on a validated grid with undo/redo and export." },
  { icon: <LuGitBranch size={22} />, title: "Code ⇄ circuit via QSIR", text: "Bidirectional conversion through the Q-Studio Intermediate Representation, with an explicit fidelity label on every conversion." },
  { icon: <LuCpu size={22} />, title: "Simulation laboratory", text: "Statevector and density-matrix simulation, seeded shots, mid-circuit measurement, feed-forward and synthetic noise channels." },
  { icon: <LuAtom size={22} />, title: "Scientific visualisation", text: "Bloch sphere, Q-sphere, statevector explorer, density matrices, histograms with confidence intervals and entanglement metrics." },
  { icon: <LuChartLine size={22} />, title: "Plot studio", text: "Line, bar, scatter, heatmap and 3D surface plots on one locked palette, with SVG/PNG export and saved plots." },
  { icon: <LuFlaskConical size={22} />, title: "Experiment registry", text: "Every run keeps source and circuit hashes, parameters, seed, environment and results for reproducibility and comparison." },
  { icon: <LuBrainCircuit size={22} />, title: "Algorithms & QML", text: "Bell to Shor (N = 15), Grover, QPE, VQE, QAOA and a parameter-shift variational classifier — clearly labelled as demonstrations." },
  { icon: <LuServer size={22} />, title: "Provider adapters", text: "A capability-labelled provider registry. IBM Quantum and Amazon Braket adapters are implemented and need your own credentials." },
  { icon: <LuShield size={22} />, title: "Enterprise foundations", text: "Organisations, workspaces, roles, PostgreSQL row-level tenant isolation, audit history and sandboxed execution." },
];

export function Landing() {
  return <SiteChrome>
    <section className="hero">
      <div>
        <div className="eyebrow">Quantum computing development environment</div>
        <h1 style={{ marginTop: 12 }}>Design, program, simulate and analyse quantum circuits in one precise workspace.</h1>
        <p className="lede">Q-Studio unifies a multi-framework code editor, a visual circuit designer, a native simulator, scientific visualisation and an experiment registry — built for researchers, developers, educators and R&amp;D teams.</p>
        <div className="row wrap"><Link to="/register" className="btn primary">Create a free account <LuArrowRight size={16} /></Link><Link to="/features" className="btn">Explore capabilities</Link></div>
        <div className="row wrap" style={{ marginTop: 20 }}><Badge>Qiskit</Badge><Badge>PennyLane</Badge><Badge>Cirq</Badge><Badge>OpenQASM 2 / 3</Badge><Badge tone="info">QSIR</Badge></div>
      </div>
      <div className="panel" style={{ padding: 16, overflowX: "auto" }}>
        <div className="row between" style={{ marginBottom: 8 }}><span className="meta mono">ghz.qsir · 3 qubits · depth 4</span><Badge tone="ok">exact</Badge></div>
        <CircuitView c={fromQsir(BELL)} />
      </div>
    </section>
    <section className="section-wrap"><div className="eyebrow">Capabilities</div><h2>Everything the quantum workflow needs, connected</h2>
      <p className="muted" style={{ marginBottom: 24 }}>Each module persists to the same project: code, circuits, runs, plots and datasets.</p>
      <div className="grid c3">{FEATURES.slice(0, 6).map((f) => <div key={f.title} className="feature">{f.icon}<h3>{f.title}</h3><p className="muted">{f.text}</p></div>)}</div>
      <div style={{ marginTop: 16 }}><Link to="/features" className="link">See all capabilities</Link></div></section>
    <section className="section-wrap"><div className="panel" style={{ padding: 28 }}><div className="row between wrap" style={{ gap: 24 }}>
      <div style={{ maxWidth: 680 }}><h2>Honest about capability boundaries</h2>
        <p className="muted" style={{ marginTop: 8 }}>Simulator state views are shown only when the simulator produced them; hardware counts never become Bloch vectors. Every conversion reports its fidelity, and every provider shows exactly which capabilities are implemented. Q-Studio makes no claims of quantum advantage.</p></div>
      <Link to="/docs" className="btn">Read the documentation</Link></div></div></section>
  </SiteChrome>;
}

export function Features() {
  return <SiteChrome><section className="section-wrap"><div className="eyebrow">Product</div><h1 style={{ margin: "8px 0 24px" }}>Q-Studio capabilities</h1>
    <div className="grid c2">{FEATURES.map((f) => <div key={f.title} className="feature">{f.icon}<h3>{f.title}</h3><p className="muted">{f.text}</p></div>)}</div>
    <h2 style={{ marginTop: 48 }}>Framework and provider support</h2>
    <p className="muted" style={{ margin: "8px 0 16px" }}>Labels follow the product specification: native, adapter, experimental, read-only or unsupported.</p>
    <ProviderTable /></section></SiteChrome>;
}

function ProviderTable() {
  const { data, error, loading } = useAsync(() => get("/providers"), []);
  if (loading) return <SkeletonRows />; if (error) return <ErrorNotice error={error} />;
  const tone: any = { native: "ok", adapter: "info", experimental: "warn", unsupported: undefined };
  return <div className="panel" style={{ overflowX: "auto" }}><table className="table"><thead><tr><th>Provider</th><th>Paradigm</th><th>Support</th><th>Notes</th></tr></thead>
    <tbody>{data.providers.map((p: any) => <tr key={p.id}><td>{p.name}</td><td className="muted">{p.paradigm}</td><td><Badge tone={tone[p.support]}>{p.support}</Badge></td><td className="muted">{p.status_note}</td></tr>)}</tbody></table></div>;
}

export function Pricing() {
  const { data, error, loading } = useAsync(() => get("/plans"), []);
  const fmt = (p: any) => p.price_monthly_cents === 0 ? "Free" : p.price_monthly_cents == null ? "Contact sales" : `${(p.price_monthly_cents / 100).toFixed(2)} ${p.currency} / month`;
  const lim = (v: any, unit = "") => v == null ? "Unlimited / contract" : v === true ? "Included" : v === false ? "—" : `${v.toLocaleString()}${unit}`;
  return <SiteChrome><section className="section-wrap"><div className="eyebrow">Plans</div><h1 style={{ margin: "8px 0 8px" }}>Pricing</h1>
    <p className="muted" style={{ marginBottom: 24 }}>Plan prices are configured per deployment. External quantum hardware charges are billed by the provider to your own provider account.</p>
    {loading ? <SkeletonRows /> : error ? <ErrorNotice error={error} /> :
      <div className="grid c3">{data.plans.map((p: any) => <div key={p.id} className="panel" style={{ padding: 20 }}>
        <div className="row between"><h3>{p.name}</h3>{p.id === "researcher" && <Badge tone="accent">Teams</Badge>}</div>
        <div style={{ fontSize: 22, fontWeight: 600, margin: "10px 0" }}>{fmt(p)}</div><p className="muted" style={{ minHeight: 42 }}>{p.description}</p><hr />
        <table className="table"><tbody>
          <tr><td>Projects</td><td className="num">{lim(p.entitlements.max_projects)}</td></tr>
          <tr><td>Statevector qubits</td><td className="num">{lim(p.entitlements.max_statevector_qubits)}</td></tr>
          <tr><td>Density-matrix qubits</td><td className="num">{lim(p.entitlements.max_density_qubits)}</td></tr>
          <tr><td>Jobs per day</td><td className="num">{lim(p.entitlements.jobs_per_day)}</td></tr>
          <tr><td>Concurrent jobs</td><td className="num">{lim(p.entitlements.concurrent_jobs)}</td></tr>
          <tr><td>Storage</td><td className="num">{lim(p.entitlements.storage_mb, " MB")}</td></tr>
          <tr><td>Hardware jobs</td><td className="num">{lim(p.entitlements.hardware_jobs)}</td></tr>
          <tr><td>Seats</td><td className="num">{lim(p.entitlements.seats)}</td></tr></tbody></table>
        <div style={{ marginTop: 16 }}><Link to={p.id === "free" ? "/register" : "/contact"} className={`btn block ${p.id === "free" ? "primary" : ""}`}>{p.id === "free" ? "Start free" : "Talk to us"}</Link></div>
      </div>)}</div>}
  </section></SiteChrome>;
}

const DOCS: Record<string, { title: string; body: React.ReactNode }> = {
  "getting-started": { title: "Getting started", body: <>
    <p>Create an account, verify your email and Q-Studio provisions a personal workspace. Create a project from a template (Qiskit, PennyLane, Cirq, OpenQASM or plain Python).</p>
    <h3>Run your first program</h3><p>Open <code>src/main.py</code> and press <b>Run</b> (<code>Ctrl/Cmd + Enter</code>). Q-Studio statically extracts the circuit (your code is never executed to build the diagram) and simulates it on the selected backend. The job is queued, executed in an isolated sandbox and the results open in the Results view.</p>
    <h3>Native execution</h3><p><b>Run natively</b> executes the file as Python in the sandbox. It requires the framework SDK to be installed in the worker image; otherwise the job fails with an explicit message.</p></> },
  "frameworks": { title: "Frameworks & conversion", body: <>
    <p>Code-to-circuit conversion supports a statically analysable subset: circuit construction, standard gates, parameters (including <code>Parameter</code> objects and QNode arguments), measurements, reset, barriers, classical conditions (Qiskit <code>if_test</code> / <code>c_if</code>, OpenQASM <code>if</code>) and <code>for … in range(…)</code> loops with constant bounds.</p>
    <p>Every conversion reports <b>exact</b>, <b>equivalent</b>, <b>approximate</b>, <b>partial</b> or <b>unsupported</b>, lists unsupported constructs with their line numbers and never modifies your source.</p>
    <h3>Bit ordering</h3><p>QSIR bitstrings are little-endian: classical bit 0 is the right-most character (Qiskit/OpenQASM convention). Cirq and PennyLane conventions differ; conversions document this.</p></> },
  "simulation": { title: "Simulation", body: <>
    <p><b>Statevector</b>: exact pure-state evolution (up to 24 qubits by default). <b>Density matrix</b>: mixed states with depolarising, bit/phase-flip, amplitude/phase damping and readout noise (up to 12 qubits). Noise models are synthetic and labelled as such.</p>
    <p>Circuits with mid-circuit measurement, reset or feed-forward run as per-shot trajectories; for these no single final state exists, so state views are disabled.</p></> },
  "visualisation": { title: "Visualisation", body: <>
    <p>Bloch spheres show reduced single-qubit states (purity &lt; 1 for entangled qubits). The Q-sphere places basis states by Hamming weight with size ∝ |amplitude| and luminance ∝ phase. Entanglement entropy is reported only for pure global states; concurrence and negativity for two-qubit states.</p>
    <p>All charts share one palette (Carbon, Charcoal, Iron, Aluminium, Bone and Signal Orange) in both themes, and every chart has an accessible table view.</p></> },
  "api": { title: "REST API", body: <>
    <p>The versioned REST API lives under <code>/api/v1</code>. Create an API key in Settings → API keys and send it as <code>Authorization: Bearer qsk_…</code>. Job status streams over Server-Sent Events at <code>/api/v1/jobs/&#123;id&#125;/events</code>.</p>
    <p>See <code>API_REFERENCE.md</code> in the repository for every endpoint, schema and error code.</p></> },
  "security": { title: "Security", body: <>
    <p>Tenant data is isolated with PostgreSQL row-level security in addition to application authorisation. User code runs in a resource-limited sandbox process with a scrubbed environment. Provider credentials are encrypted with AES-256-GCM and never sent to the browser or included in exports.</p></> },
};

export function Docs({ params }: { params: { section?: string } }) {
  const key = params.section && DOCS[params.section] ? params.section : "getting-started";
  return <SiteChrome><section className="section-wrap"><div className="row top" style={{ gap: 32, alignItems: "flex-start" }}>
    <nav className="stack" style={{ minWidth: 200 }} aria-label="Documentation">{Object.entries(DOCS).map(([k, d]) =>
      <Link key={k} to={`/docs/${k}`} className={`navlink ${k === key ? "active" : ""}`}>{d.title}</Link>)}</nav>
    <article className="prose grow"><h1 style={{ color: "var(--text-primary)", marginBottom: 16 }}>{DOCS[key].title}</h1>{DOCS[key].body}</article>
  </div></section></SiteChrome>;
}

export function Contact() {
  const [f, setF] = useState({ name: "", email: "", organisation: "", message: "" }); const [busy, setBusy] = useState(false); const [err, setErr] = useState<any>(null); const [done, setDone] = useState(false);
  return <SiteChrome><section className="section-wrap" style={{ maxWidth: 720 }}><div className="eyebrow">Contact</div><h1 style={{ margin: "8px 0 8px" }}>Talk to the QIRIS team</h1>
    <p className="muted" style={{ marginBottom: 24 }}>Institutional licences, enterprise deployments, research partnerships or support. QIRIS Private Limited Powered by Aion-IA : A Quantum Research Company.</p>
    {done ? <Notice tone="ok">Thank you — your message has been sent. We will reply by email.</Notice> :
      <form className="stack lg" onSubmit={async (e) => { e.preventDefault(); setBusy(true); setErr(null); try { await post("/contact", f); setDone(true); } catch (x) { setErr(x); } finally { setBusy(false); } }}>
        <div className="grid c2"><Field label="Name"><input className="input" required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
          <Field label="Email"><input className="input" type="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field></div>
        <Field label="Organisation"><input className="input" value={f.organisation} onChange={(e) => setF({ ...f, organisation: e.target.value })} /></Field>
        <Field label="Message"><textarea className="textarea" required rows={6} value={f.message} onChange={(e) => setF({ ...f, message: e.target.value })} /></Field>
        <ErrorNotice error={err} /><div><Button variant="primary" type="submit" loading={busy} icon={<LuMail size={15} />}>Send message</Button></div></form>}
  </section></SiteChrome>;
}

export function Terms() {
  return <SiteChrome><section className="section-wrap prose"><div className="eyebrow">Legal</div><h1>Terms of Service</h1><p className="muted">Effective date: 11 December 2026 · Version: 2026-12</p>
    <p>These Terms govern your use of Q-Studio, operated by QIRIS Private Limited. By creating an account or using the service, you agree to these Terms and the <Link className="link" to="/privacy">Privacy Policy</Link>.</p>
    <h2>Service and accounts</h2><p>Q-Studio provides quantum software development, simulation, experiment management and integrations with third-party providers. You must provide accurate information, protect your credentials, and promptly report suspected compromise. Accounts may be suspended for abuse, security risk, non-payment or legal requirements.</p>
    <h2>Experiments and providers</h2><p>Simulation and hardware results are provided for research and engineering use. Hardware availability, queueing, calibration, noise, pricing and results are controlled by the selected provider. You are responsible for reviewing provider terms, authorizing charges and validating results before relying on them.</p>
    <h2>Acceptable use</h2><p>Do not use Q-Studio to violate law, evade access controls, attack systems, upload malware, infringe rights, or process personal data without a lawful basis. Do not submit credentials, secrets or regulated data in source code or experiment inputs.</p>
    <h2>Your content and intellectual property</h2><p>You retain rights in your source code, circuits, datasets and results. You grant QIRIS only the limited rights needed to operate, secure, support and improve the service. QIRIS retains rights in Q-Studio, its software, documentation and branding.</p>
    <h2>Availability, liability and changes</h2><p>The service may change or be unavailable for maintenance. To the extent permitted by law, QIRIS excludes indirect or consequential loss and does not warrant a particular scientific or commercial outcome. We may update these Terms with notice; continued use after the effective date means acceptance.</p>
    <h2>Contact and governing law</h2><p>These Terms are governed by the laws of India. Contact QIRIS Private Limited through the support channel configured for your account for questions or complaints.</p>
  </section></SiteChrome>;
}

export function Privacy() {
  return <SiteChrome><section className="section-wrap prose"><div className="eyebrow">Legal</div><h1>Privacy Policy</h1><p className="muted">Effective date: 11 December 2026 · Version: 2026-12</p>
    <p>QIRIS Private Limited is the Data Fiduciary for personal data processed through Q-Studio. This policy is written to align with India’s Digital Personal Data Protection Act, 2023 and applicable rules, subject to legal review and future regulatory updates.</p>
    <h2>Data we process</h2><p>We process account details, authentication and verification records, Google profile data when you choose Google Sign-In, workspace and experiment metadata, support messages, device and security telemetry, and billing or provider information where applicable. We do not need your quantum source code to provide public pages, and secrets must never be placed in source or circuit inputs.</p>
    <h2>Purposes and safeguards</h2><p>We use data to authenticate users, provide workspaces and execution, send verification and security messages, prevent abuse, support customers, maintain audit records and comply with law. Access is restricted by role; credentials are hashed or encrypted; secrets are stored in managed secret storage; and logs are redacted.</p>
    <h2>Processors, location and retention</h2><p>Q-Studio uses infrastructure and communications providers such as AWS, Amazon SES, Amazon Braket and Google OAuth where enabled. Data is retained only as long as needed for the stated purpose, security, contractual records or legal obligations. Backups expire under the configured retention schedule.</p>
    <h2>Your rights</h2><p>You may request access, correction, erasure, withdrawal of consent and grievance redressal. Signed-in users can export account data from Settings. Requests should identify the account email and may require verification. We will respond within applicable legal time limits.</p>
    <h2>Consent, cookies and marketing</h2><p>Required Terms and Privacy consent are recorded with a version and timestamp. Optional marketing is off unless you opt in and can be withdrawn. We use essential cookies for sessions, security and preferences; optional tracking is not required for Q-Studio operation.</p>
    <h2>Children, incidents and changes</h2><p>Q-Studio is not directed to children. If we detect a personal-data breach, we will take containment and notification steps required by law. We publish policy-version changes on this page.</p>
  </section></SiteChrome>;
}
