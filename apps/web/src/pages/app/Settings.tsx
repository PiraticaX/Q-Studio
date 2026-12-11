// Account settings: profile, preferences, security (password, sessions, two-factor), API keys, privacy.
import React, { useEffect, useState } from "react";
import { del, get, patch, post, put, saveBlob, fmtDate } from "../../lib/api";
import { useNavigate } from "../../lib/router";
import { useSession } from "../../lib/session";
import { hasNeuralModel, importNeuralModel, removeNeuralModel, neuralHash, neuralEnabled, setNeuralEnabled, reasoningDepth, setReasoningDepth, LOCAL_MODEL_CATALOG, selectedNeuralModel, setSelectedNeuralModel, type ReasoningDepth } from "../../lib/neuralPhrase";
import { installedPhraseModel, installPhraseModel, removePhraseModel } from "../../lib/phrasing";
import { deviceModelAvailable, deviceModelEnabled, setDeviceModelEnabled } from "../../lib/deviceModel";
import { Badge, Button, Confirm, ErrorNotice, Field, Notice, Panel, SkeletonRows, Tabs, useAsync, useToast } from "../../components/ui";

export function Settings({ tab }: { tab: string }) {
  const nav = useNavigate();
  return <div className="page"><div className="page-head"><div><h1>Settings</h1><p>Your account, preferences and security.</p></div></div>
    <Tabs value={tab} onChange={(t) => nav(`/app/settings/${t}`)} tabs={[{ id: "profile", label: "Profile" }, { id: "preferences", label: "Preferences" }, { id: "security", label: "Security" }, { id: "api-keys", label: "API keys" }, { id: "privacy", label: "Privacy & data" }]} />
    <div style={{ marginTop: 20 }}>{tab === "profile" && <Profile />}{tab === "preferences" && <Preferences />}{tab === "security" && <Security />}{tab === "api-keys" && <ApiKeys />}{tab === "privacy" && <Privacy />}</div></div>;
}

function Profile() {
  const s = useSession(); const toast = useToast(); const { data, loading } = useAsync(() => get("/me"), []);
  const [f, setF] = useState<any>(null);
  useEffect(() => { if (data) setF({ display_name: data.user.display_name, ...data.profile }); }, [data]);
  if (loading || !f) return <SkeletonRows />;
  return <Panel title="Profile"><div className="stack lg" style={{ maxWidth: 640 }}>
    <Field label="Email"><input className="input" value={data.user.email} disabled /></Field>
    <Field label="Display name"><input className="input" value={f.display_name} onChange={(e) => setF({ ...f, display_name: e.target.value })} /></Field>
    <div className="grid c2"><Field label="Organisation"><input className="input" value={f.organisation_name || ""} onChange={(e) => setF({ ...f, organisation_name: e.target.value })} /></Field>
      <Field label="Category"><select className="select" value={f.category || "individual"} onChange={(e) => setF({ ...f, category: e.target.value })}>{["individual", "student", "educator", "researcher", "enterprise", "government"].map((c) => <option key={c}>{c}</option>)}</select></Field></div>
    <div className="grid c2"><Field label="Country / region"><input className="input" value={f.country || ""} onChange={(e) => setF({ ...f, country: e.target.value })} /></Field>
      <Field label="ORCID" hint="0000-0000-0000-0000"><input className="input mono" value={f.orcid || ""} onChange={(e) => setF({ ...f, orcid: e.target.value })} /></Field></div>
    <Field label="Research interests"><textarea className="textarea" value={f.research_interests || ""} onChange={(e) => setF({ ...f, research_interests: e.target.value })} /></Field>
    <Field label="Timezone"><input className="input" value={f.timezone || "UTC"} onChange={(e) => setF({ ...f, timezone: e.target.value })} /></Field>
    <div><Button variant="primary" onClick={async () => { try { await patch("/me", { display_name: f.display_name, organisation_name: f.organisation_name, category: f.category, country: f.country, orcid: f.orcid || "", research_interests: f.research_interests, timezone: f.timezone }); await s.refresh(); toast("ok", "Profile saved"); } catch (e: any) { toast("err", e.message); } }}>Save profile</Button></div>
  </div></Panel>;
}

function Preferences() {
  const s = useSession(); const toast = useToast(); const [p, setP] = useState<any>(s.preferences || {});
  return <Panel title="Preferences"><div className="stack lg" style={{ maxWidth: 520 }}>
    <Field label="Theme"><select className="select" value={p.theme} onChange={(e) => setP({ ...p, theme: e.target.value })}><option value="dark">Dark (default)</option><option value="light">Light</option><option value="system">Follow system</option></select></Field>
    <Field label="Default framework"><select className="select" value={p.default_framework} onChange={(e) => setP({ ...p, default_framework: e.target.value })}>{["qiskit", "pennylane", "cirq", "openqasm"].map((x) => <option key={x}>{x}</option>)}</select></Field>
    <div className="grid c2"><Field label="Default shots"><input className="input mono" type="number" value={p.default_shots} onChange={(e) => setP({ ...p, default_shots: Number(e.target.value) })} /></Field>
      <Field label="Editor font size"><input className="input mono" type="number" min={10} max={24} value={p.editor_font_size} onChange={(e) => setP({ ...p, editor_font_size: Number(e.target.value) })} /></Field></div>
    <label className="check"><input type="checkbox" checked={!!p.reduced_motion} onChange={(e) => setP({ ...p, reduced_motion: e.target.checked })} />Reduce motion</label>
    <div><Button variant="primary" onClick={async () => { try { await put("/me/preferences", { theme: p.theme, default_framework: p.default_framework, default_shots: p.default_shots, editor_font_size: p.editor_font_size, reduced_motion: p.reduced_motion }); await s.refresh(); toast("ok", "Preferences saved"); } catch (e: any) { toast("err", e.message); } }}>Save preferences</Button></div>
  </div></Panel>;
}

function Security() {
  const s = useSession(); const toast = useToast(); const sessions = useAsync(() => get("/auth/sessions"), []);
  const [pw, setPw] = useState({ current_password: "", new_password: "" }); const [pwErr, setPwErr] = useState<any>(null);
  const [mfa, setMfa] = useState<any>(null); const [code, setCode] = useState(""); const [mfaErr, setMfaErr] = useState<any>(null); const [disable, setDisable] = useState({ password: "", code: "" });
  return <div className="stack xl">
    <Panel title="Password"><div className="stack lg" style={{ maxWidth: 420 }}>
      <Field label="Current password"><input className="input" type="password" autoComplete="current-password" value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} /></Field>
      <Field label="New password" hint="At least 12 characters"><input className="input" type="password" autoComplete="new-password" value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} /></Field>
      <ErrorNotice error={pwErr} /><div><Button variant="primary" onClick={async () => { setPwErr(null); try { await post("/me/password", pw); setPw({ current_password: "", new_password: "" }); toast("ok", "Password changed; other sessions signed out"); sessions.reload(); } catch (e) { setPwErr(e); } }}>Change password</Button></div></div></Panel>
    <Panel title="Two-factor authentication (TOTP)" actions={s.user?.mfa_enabled ? <Badge tone="ok">enabled</Badge> : <Badge>disabled</Badge>}><div className="stack lg" style={{ maxWidth: 520 }}>
      {!s.user?.mfa_enabled ? (!mfa ? <div><Button onClick={async () => { try { setMfa(await post("/auth/mfa/setup")); } catch (e: any) { toast("err", e.message); } }}>Set up authenticator app</Button></div> : <>
        <Notice>Add this secret to your authenticator app (or open the otpauth link on a mobile device), then enter the 6-digit code.</Notice>
        <Field label="Secret"><input className="input mono" readOnly value={mfa.secret} /></Field><a className="link meta" href={mfa.otpauth_uri}>{mfa.otpauth_uri.slice(0, 64)}…</a>
        <Field label="Code"><input className="input mono" inputMode="numeric" value={code} onChange={(e) => setCode(e.target.value)} /></Field><ErrorNotice error={mfaErr} />
        <div><Button variant="primary" onClick={async () => { setMfaErr(null); try { await post("/auth/mfa/enable", { code }); await s.refresh(); setMfa(null); toast("ok", "Two-factor authentication enabled"); } catch (e) { setMfaErr(e); } }}>Enable</Button></div></>) : <>
        <p className="muted">Sign-in requires a code from your authenticator app.</p>
        <div className="grid c2"><Field label="Password"><input className="input" type="password" value={disable.password} onChange={(e) => setDisable({ ...disable, password: e.target.value })} /></Field>
          <Field label="Current code"><input className="input mono" value={disable.code} onChange={(e) => setDisable({ ...disable, code: e.target.value })} /></Field></div><ErrorNotice error={mfaErr} />
        <div><Button variant="danger" onClick={async () => { setMfaErr(null); try { await post("/auth/mfa/disable", disable); await s.refresh(); toast("ok", "Two-factor disabled"); } catch (e) { setMfaErr(e); } }}>Disable two-factor</Button></div></>}
    </div></Panel>
    <Panel title="Active sessions" actions={<Button size="sm" variant="danger" onClick={async () => { await post("/auth/logout-all"); window.location.href = "/login"; }}>Sign out everywhere</Button>} flush>
      {sessions.loading ? <div style={{ padding: 16 }}><SkeletonRows /></div> : <table className="table"><thead><tr><th>Device</th><th>IP</th><th>Signed in</th><th>Last active</th><th /></tr></thead>
        <tbody>{sessions.data.sessions.map((x: any) => <tr key={x.id}><td className="truncate" style={{ maxWidth: 320 }}>{x.user_agent || "unknown"} {x.current && <Badge tone="accent">this session</Badge>}</td><td className="mono">{x.ip}</td>
          <td className="meta">{fmtDate(x.created_at)}</td><td className="meta">{fmtDate(x.last_seen_at)}</td><td>{!x.current && <Button size="sm" onClick={async () => { await del(`/auth/sessions/${x.id}`); sessions.reload(); }}>Revoke</Button>}</td></tr>)}</tbody></table>}</Panel>
  </div>;
}

function ApiKeys() {
  const toast = useToast(); const { data, loading, reload } = useAsync(() => get("/me/api-keys"), []); const [f, setF] = useState({ name: "", scopes: ["read"] as string[], expires_in_days: 90 }); const [created, setCreated] = useState<any>(null); const [revoke, setRevoke] = useState<any>(null);
  return <div className="stack xl">
    <Panel title="Create API key"><div className="stack lg" style={{ maxWidth: 560 }}>
      <Field label="Name"><input className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="e.g. CI pipeline" /></Field>
      <Field label="Scopes"><div className="row wrap">{["read", "write", "jobs"].map((sc) => <label key={sc} className="check"><input type="checkbox" checked={f.scopes.includes(sc)} onChange={(e) => setF({ ...f, scopes: e.target.checked ? [...f.scopes, sc] : f.scopes.filter((x) => x !== sc) })} />{sc}</label>)}</div></Field>
      <Field label="Expires in (days)"><input className="input mono" type="number" min={1} max={365} value={f.expires_in_days} onChange={(e) => setF({ ...f, expires_in_days: Number(e.target.value) })} /></Field>
      <div><Button variant="primary" disabled={!f.name} onClick={async () => { try { setCreated(await post("/me/api-keys", f)); reload(); } catch (e: any) { toast("err", e.message); } }}>Create key</Button></div>
      {created && <Notice tone="warn"><div className="stack"><b>{created.warning}</b><input className="input mono" readOnly value={created.key} onFocus={(e) => e.target.select()} /></div></Notice>}</div></Panel>
    <Panel title="Your API keys" flush>{loading ? <div style={{ padding: 16 }}><SkeletonRows /></div> : <table className="table"><thead><tr><th>Name</th><th>Prefix</th><th>Scopes</th><th>Expires</th><th>Last used</th><th>Status</th><th /></tr></thead>
      <tbody>{data.api_keys.map((k: any) => <tr key={k.id}><td>{k.name}</td><td className="mono">{k.prefix}…</td><td>{k.scopes.join(", ")}</td><td className="meta">{fmtDate(k.expires_at)}</td><td className="meta">{fmtDate(k.last_used_at)}</td>
        <td>{k.revoked_at ? <Badge>revoked</Badge> : <Badge tone="ok">active</Badge>}</td><td>{!k.revoked_at && <Button size="sm" variant="danger" onClick={() => setRevoke(k)}>Revoke</Button>}</td></tr>)}</tbody></table>}</Panel>
    {revoke && <Confirm title="Revoke API key" danger confirmLabel="Revoke" onClose={() => setRevoke(null)} message={<p>Revoke <b>{revoke.name}</b>? Clients using it will be rejected immediately.</p>} onConfirm={async () => { await del(`/me/api-keys/${revoke.id}`); reload(); }} />}
  </div>;
}

function Privacy() {
  const id = useSession().user?.id || "";
  const [installed, setInstalled] = useState(() => installedPhraseModel(id));
  const [neural, setNeural] = useState(false);
  const [useNeural, setUseNeural] = useState(() => neuralEnabled(id));
  const [depth, setDepth] = useState<ReasoningDepth>(() => reasoningDepth(id));
  const [modelId, setModelId] = useState(() => selectedNeuralModel(id).id);
  useEffect(() => {
    let live = true;
    const refresh = () => {
      hasNeuralModel(id).then(value => { if (live) setNeural(value); }).catch(() => { if (live) setNeural(false); });
      setUseNeural(neuralEnabled(id));
    };
    refresh();
    window.addEventListener("storage", refresh);
    window.addEventListener("qstudio-model-change", refresh);
    return () => { live = false; window.removeEventListener("storage", refresh); window.removeEventListener("qstudio-model-change", refresh); };
  }, [id]);
  useEffect(() => { setInstalled(installedPhraseModel(id)); }, [id]);
  const [available, setAvailable] = useState(false);
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    let current = true;
    setEnabled(deviceModelEnabled(id));
    deviceModelAvailable().then(value => { if (current) setAvailable(value); });
    return () => { current = false; };
  }, [id]);
  const toast = useToast(); const { data, reload } = useAsync(() => get("/me"), []);
  const consent = (k: string) => data?.consents.find((c: any) => c.kind === k)?.granted;
  return <div className="stack xl">
    <Panel title="On-device Knowledge Copilot"><div className="stack">
      <Field label="Import qualified neural model (GGUF)" htmlFor="neural-model"><input className="input" id="neural-model" type="file" accept=".gguf" onChange={async e => {
        const file = e.target.files?.[0]; e.target.value = ""; if (!file) return;
        try { await importNeuralModel(id, file); setNeural(true); setUseNeural(true); } catch (err) { toast("err", err instanceof Error ? err.message : "Import failed"); }
      }} /></Field>
      <div className="meta">Qualified models are checked by exact byte size and SHA-256 before browser storage. No external AI API is used.</div>
      <Field label="Local chat model" hint="The larger Qwen model is better for general questions but uses about 500 MB of browser storage." htmlFor="neural-model-profile">
        <select id="neural-model-profile" className="select" value={modelId} onChange={e => {
          try { setSelectedNeuralModel(id, e.target.value); setModelId(e.target.value); setNeural(false); toast("ok", "Model selected. Import its exact GGUF file to enable it."); }
          catch (err) { toast("err", err instanceof Error ? err.message : "Could not select model"); }
        }}>
          {LOCAL_MODEL_CATALOG.map(model => <option key={model.id} value={model.id} disabled={model.status !== "qualified"}>{model.name} · {model.status}</option>)}
        </select>
      </Field>
      <div className="meta">Selected model: {selectedNeuralModel(id).name} · {selectedNeuralModel(id).license} · SHA-256 {selectedNeuralModel(id).sha256 || "pending qualification"}</div>
      {neural && <><label className="check"><input type="checkbox" checked={useNeural} onChange={e => {
        try { setNeuralEnabled(id, e.target.checked); setUseNeural(e.target.checked); }
        catch { toast("err", "Could not save model preference."); }
      }} />Enable local answer rewriting</label>
      <Field label="Local reasoning depth" hint="Deeper mode spends more time checking claims before phrasing; all inference remains on this device." htmlFor="neural-depth">
        <select id="neural-depth" className="select" value={depth} disabled={!useNeural} onChange={e => {
          const value = e.target.value as ReasoningDepth;
          try { setReasoningDepth(id, value); setDepth(value); } catch { toast("err", "Could not save reasoning preference."); }
        }}>
          <option value="fast">Fast · short rewrite</option><option value="balanced">Balanced · recommended</option><option value="deep">Deep · claim-by-claim checks</option>
        </select>
      </Field>
      <Button size="sm" onClick={async () => { try { await removeNeuralModel(id); setNeural(false); }
        catch { toast("err", "Could not remove model storage. Please retry."); } }}>Remove neural model</Button></>}
      <Field label="Import a local phrasing model" htmlFor="phrase-model"><input className="input" id="phrase-model" type="file" accept=".json" onChange={async e => {
        const file = e.target.files?.[0]; e.target.value = ""; if (!file) return;
        try { setInstalled(await installPhraseModel(id, file)); } catch { toast("err", "Could not import this model. Use a Q-Studio bigram JSON file under 1 MB."); }
      }} /></Field>
      <a className="link" href="/models/qstudio-en.json" download>Download bundled English phrasing model</a>
      {installed && <><p className="meta">{installed.model.name} · {installed.bytes} bytes · {installed.model.license}<br />{installed.model.provenance}<br />SHA-256 {installed.checksum}</p>
        <Button size="sm" onClick={() => { removePhraseModel(id); setInstalled(null); }}>Remove phrasing model</Button></>}
      <label className="check"><input type="checkbox" checked={enabled} disabled={!id || (!available && !enabled)}
        onChange={e => { try { setDeviceModelEnabled(id, e.target.checked); setEnabled(e.target.checked); }
          catch { toast("err", "This browser could not save the preference."); } }} />Use the installed browser model to select a related reading</label>
      <div className="meta">{available ? "Browser model available on this device." : "An installed browser language model is unavailable."} Q-Studio uses your question and verified article summaries on this device. The browser manages model storage.</div>
    </div></Panel>
    <Panel title="Consents"><div className="stack lg">
      {[["marketing", "Product update emails"], ["ai_data", "Legacy setting: allow sending project context to an external AI provider. No external AI provider is connected — Knowledge Copilot is fully local, so this setting has no effect"]].map(([k, label]) =>
        <label key={k} className="check"><input type="checkbox" checked={!!consent(k)} onChange={async (e) => { try { await post("/me/consents", { kind: k, granted: e.target.checked }); reload(); toast("ok", "Preference recorded"); } catch (x: any) { toast("err", x.message); } }} />{label}</label>)}
      <div className="meta">Each change is recorded with a timestamp and policy version.</div></div></Panel>
    <Panel title="Your data"><div className="stack lg"><p className="muted">Download your personal data (profile, preferences, consents, sessions, memberships and your audit history). Project content is exported per project.</p>
      <div><Button onClick={async () => { const d = await get("/me/export"); saveBlob(new Blob([JSON.stringify(d, null, 2)], { type: "application/json" }), "qstudio-personal-data.json"); }}>Export personal data</Button></div></div></Panel>
  </div>;
}
