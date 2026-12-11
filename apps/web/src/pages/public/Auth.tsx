// Authentication flows: sign in (with TOTP step), registration, verification, password reset, invitations.
import React, { useEffect, useState } from "react";
import { LuArrowLeft, LuMailCheck } from "react-icons/lu";
import { Link, useNavigate, useSearch } from "../../lib/router";
import { useSession } from "../../lib/session";
import { get, post, setCsrf } from "../../lib/api";
import { Button, ErrorNotice, Field, Notice } from "../../components/ui";

function AuthLayout({ title, subtitle, children }: { title: string; subtitle?: React.ReactNode; children: React.ReactNode }) {
  return <div className="auth-wrap">
    <aside className="auth-side">
      <img className="word" src="/brand/qiris-wordmark-dark-792.png" alt="QIRIS" />
      <div><h2 style={{ fontSize: 28, lineHeight: 1.2, maxWidth: 440 }}>Q-Studio — the quantum computing workspace by QIRIS.</h2>
        <p style={{ color: "#B8B8B8", marginTop: 12, maxWidth: 440 }}>Code, circuits, simulation, visualisation and reproducible experiments in one place.</p></div>
      <div style={{ color: "#858585", fontSize: 12 }}>Aion-IA Quantum Research Company · QIRIS – Quantum Sensing and Communication Division</div>
    </aside>
    <main className="auth-form"><div className="box stack lg">
      <Link to="/" className="row meta"><LuArrowLeft size={14} /> Back to site</Link>
      <div className="row"><img src="/brand/qiris-mark-64.png" width={36} height={36} alt="QIRIS logo" /><div><div style={{ fontWeight: 700 }}>Q-Studio</div><div className="meta">by QIRIS</div></div></div>
      <div><h1 style={{ fontSize: 22 }}>{title}</h1>{subtitle && <p className="muted" style={{ marginTop: 6 }}>{subtitle}</p>}</div>
      {children}</div></main></div>;
}

function GoogleOnlyAction({ mode, next }: { mode: "login" | "register"; next?: string | null }) {
  const s = useSession();
  const title = mode === "login" ? "Sign in with Google" : "Create your account with Google";
  const subtitle = mode === "login"
    ? <>New to Q-Studio? <Link className="link" to="/register">Create an account with Google</Link></>
    : <>Already registered? <Link className="link" to="/login">Sign in with Google</Link></>;
  const href = `/api/v1/auth/oauth/google/start${next ? `?next=${encodeURIComponent(next)}` : ""}`;
  return <AuthLayout title={title} subtitle={subtitle}>
    <div className="stack lg">
      <p className="muted">Use your Google account to securely access Q-Studio. Password and email-code sign-in are not enabled.</p>
      {s.features?.google_oauth
        ? <a className="btn primary block" href={href}>Continue with Google</a>
        : <Notice tone="warn">Google sign-in is temporarily unavailable. Please try again shortly.</Notice>}
    </div>
  </AuthLayout>;
}

export function Login() {
  const nav = useNavigate(); const q = useSearch(); const s = useSession();
  const [email, setEmail] = useState(""); const [password, setPassword] = useState(""); const [otp, setOtp] = useState(""); const [totp, setTotp] = useState(""); const [mfa, setMfa] = useState(false);
  const [method, setMethod] = useState<"password" | "otp">("password"); const [otpSent, setOtpSent] = useState(false);
  const [busy, setBusy] = useState(false); const [err, setErr] = useState<any>(null);
  useEffect(() => { if (s.user) nav(q.get("next") || "/app", { replace: true }); }, [s.user]);
  if (s.features?.google_only_auth) return <GoogleOnlyAction mode="login" next={q.get("next")} />;
  return <AuthLayout title="Sign in" subtitle={<>New to Q-Studio? <Link className="link" to="/register">Create an account</Link></>}>
    <div className="row" role="tablist" aria-label="Sign-in method">
      <Button variant={method === "password" ? "primary" : "ghost"} onClick={() => { setMethod("password"); setErr(null); }}>Password</Button>
      <Button variant={method === "otp" ? "primary" : "ghost"} onClick={() => { setMethod("otp"); setErr(null); }}>Email code</Button>
    </div>
    <form className="stack lg" onSubmit={async (e) => {
      e.preventDefault(); setBusy(true); setErr(null);
      try {
        const r = method === "otp" ? await post("/auth/verify-otp", { email, code: otp }) : await post("/auth/login", { email, password, totp: mfa ? totp : undefined });
        setCsrf(r.csrf_token); await s.refresh(); nav(q.get("next") || "/app", { replace: true });
      }
      catch (x: any) { if (x.code === "mfa_required") setMfa(true); else setErr(x); } finally { setBusy(false); }
    }}>
      <Field label="Email" htmlFor="email"><input id="email" className="input" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
      {method === "password" && <Field label="Password" htmlFor="password"><input id="password" className="input" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>}
      {method === "otp" && <>
        <Field label="Email sign-in code" hint="6-digit code; expires in 10 minutes" htmlFor="otp"><input id="otp" className="input mono" inputMode="numeric" autoComplete="one-time-code" required={otpSent} value={otp} onChange={(e) => setOtp(e.target.value.replace(/\D/g, "").slice(0, 6))} /></Field>
        <Button type="button" variant="ghost" onClick={async () => { setBusy(true); setErr(null); try { await post("/auth/request-otp", { email }); setOtpSent(true); } catch (x) { setErr(x); } finally { setBusy(false); } }}>Send email code</Button>
      </>}
      {mfa && <Field label="Authentication code" hint="6-digit code from your authenticator app" htmlFor="totp">
        <input id="totp" className="input mono" inputMode="numeric" autoComplete="one-time-code" autoFocus value={totp} onChange={(e) => setTotp(e.target.value)} /></Field>}
      <ErrorNotice error={err} />
      {(method === "password" || otpSent) && <Button variant="primary" type="submit" loading={busy} className="block">Sign in</Button>}
      {s.features?.google_oauth && <a className="btn block" href="/api/v1/auth/oauth/google/start">Continue with Google</a>}
      <Link className="link" to="/forgot-password">Forgot your password?</Link>
    </form></AuthLayout>;
}

export function Register() {
  const nav = useNavigate(); const s = useSession();
  const [f, setF] = useState({ display_name: "", email: "", password: "", country: "", organisation: "", category: "researcher", accept_terms: false, marketing_opt_in: false });
  const [busy, setBusy] = useState(false); const [err, setErr] = useState<any>(null);
  const set = (k: string, v: any) => setF({ ...f, [k]: v });
  if (s.features?.google_only_auth) return <GoogleOnlyAction mode="register" />;
  return <AuthLayout title="Create your account" subtitle={<>Already registered? <Link className="link" to="/login">Sign in</Link></>}>
    <form className="stack lg" onSubmit={async (e) => {
      e.preventDefault(); setBusy(true); setErr(null);
      try { const r = await post("/auth/register", f); setCsrf(r.csrf_token); await s.refresh(); nav(r.verification_required ? "/verify-email" : "/app", { replace: true }); }
      catch (x) { setErr(x); } finally { setBusy(false); }
    }}>
      <Field label="Full name" htmlFor="name"><input id="name" className="input" autoComplete="name" required value={f.display_name} onChange={(e) => set("display_name", e.target.value)} /></Field>
      <Field label="Work or academic email" htmlFor="remail"><input id="remail" className="input" type="email" autoComplete="email" required value={f.email} onChange={(e) => set("email", e.target.value)} /></Field>
      <Field label="Password" hint="At least 12 characters. Avoid common phrases and your email name." htmlFor="rpw">
        <input id="rpw" className="input" type="password" autoComplete="new-password" required minLength={12} value={f.password} onChange={(e) => set("password", e.target.value)} /></Field>
      <div className="grid c2">
        <Field label="I am a" htmlFor="cat"><select id="cat" className="select" value={f.category} onChange={(e) => set("category", e.target.value)}>
          {[["researcher", "Researcher"], ["student", "Student"], ["educator", "Educator"], ["individual", "Individual developer"], ["enterprise", "Enterprise member"], ["government", "Government / strategic"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></Field>
        <Field label="Country / region" htmlFor="ctry"><input id="ctry" className="input" autoComplete="country-name" value={f.country} onChange={(e) => set("country", e.target.value)} /></Field>
      </div>
      <Field label="Organisation (optional)" htmlFor="org"><input id="org" className="input" autoComplete="organization" value={f.organisation} onChange={(e) => set("organisation", e.target.value)} /></Field>
      <label className="check"><input type="checkbox" checked={f.accept_terms} onChange={(e) => set("accept_terms", e.target.checked)} required />I accept the Terms of Service and Privacy Policy.</label>
      <label className="check"><input type="checkbox" checked={f.marketing_opt_in} onChange={(e) => set("marketing_opt_in", e.target.checked)} />Send me occasional product updates (optional).</label>
      <ErrorNotice error={err} />
      <Button variant="primary" type="submit" loading={busy} className="block">Create account</Button>
    </form></AuthLayout>;
}

export function VerifyEmail() {
  const q = useSearch(); const s = useSession(); const nav = useNavigate();
  const token = q.get("token"); const [state, setState] = useState<"idle" | "ok" | "err">("idle"); const [err, setErr] = useState<any>(null); const [sent, setSent] = useState(false);
  useEffect(() => {
    if (!token) return;
    post("/auth/verify-email", { token }).then(async () => { setState("ok"); await s.refresh(); }, (e) => { setErr(e); setState("err"); });
  }, [token]);
  if (token) return <AuthLayout title="Email verification">
    {state === "idle" && <Notice>Verifying…</Notice>}
    {state === "ok" && <><Notice tone="ok">Your email address is verified.</Notice><Button variant="primary" onClick={() => nav(s.user ? "/app" : "/login")}>{s.user ? "Open Q-Studio" : "Sign in"}</Button></>}
    {state === "err" && <ErrorNotice error={err} />}</AuthLayout>;
  return <AuthLayout title="Verify your email" subtitle={s.user ? <>We sent a link to <b>{s.user.email}</b>.</> : undefined}>
    <div className="row" style={{ gap: 12 }}><LuMailCheck size={28} className="accent" /><p className="muted">Open the link in the email to activate your account. Until then, projects and execution are unavailable.</p></div>
    {s.features?.dev_outbox && <Notice>Development mode: emails are written to the local outbox (<code>var/outbox</code>) instead of being sent.</Notice>}
    {sent && <Notice tone="ok">A new verification email was sent.</Notice>}<ErrorNotice error={err} />
    {s.user && <div className="row"><Button onClick={async () => { setErr(null); try { await post("/auth/resend-verification"); setSent(true); } catch (e) { setErr(e); } }}>Resend email</Button>
      <Button variant="ghost" onClick={async () => { await post("/auth/logout"); await s.refresh(); nav("/login"); }}>Sign out</Button></div>}
  </AuthLayout>;
}

export function Forgot() {
  const s = useSession();
  const [email, setEmail] = useState(""); const [done, setDone] = useState(false); const [busy, setBusy] = useState(false); const [err, setErr] = useState<any>(null);
  if (s.features?.google_only_auth) return <GoogleOnlyAction mode="login" />;
  return <AuthLayout title="Reset your password" subtitle="Enter your account email and we will send a reset link.">
    {done ? <Notice tone="ok">If an account exists for that email, a reset link has been sent. It expires in one hour.</Notice> :
      <form className="stack lg" onSubmit={async (e) => { e.preventDefault(); setBusy(true); setErr(null); try { await post("/auth/forgot-password", { email }); setDone(true); } catch (x) { setErr(x); } finally { setBusy(false); } }}>
        <Field label="Email" htmlFor="femail"><input id="femail" className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
        <ErrorNotice error={err} /><Button variant="primary" type="submit" loading={busy} className="block">Send reset link</Button></form>}
    <Link className="link" to="/login">Back to sign in</Link></AuthLayout>;
}

export function Reset() {
  const q = useSearch(); const nav = useNavigate(); const s = useSession(); const [pw, setPw] = useState(""); const [busy, setBusy] = useState(false); const [err, setErr] = useState<any>(null); const [done, setDone] = useState(false);
  if (s.features?.google_only_auth) return <GoogleOnlyAction mode="login" />;
  return <AuthLayout title="Choose a new password">
    {done ? <><Notice tone="ok">Password updated. All existing sessions were signed out.</Notice><Button variant="primary" onClick={() => nav("/login")}>Sign in</Button></> :
      <form className="stack lg" onSubmit={async (e) => { e.preventDefault(); setBusy(true); setErr(null); try { await post("/auth/reset-password", { token: q.get("token"), password: pw }); setDone(true); } catch (x) { setErr(x); } finally { setBusy(false); } }}>
        <Field label="New password" hint="At least 12 characters." htmlFor="npw"><input id="npw" className="input" type="password" autoComplete="new-password" required value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
        <ErrorNotice error={err} /><Button variant="primary" type="submit" loading={busy} className="block">Update password</Button></form>}
  </AuthLayout>;
}

export function AcceptInvite() {
  const q = useSearch(); const s = useSession(); const nav = useNavigate(); const [err, setErr] = useState<any>(null); const [busy, setBusy] = useState(false);
  const token = q.get("token") || "";
  return <AuthLayout title="Workspace invitation" subtitle="You have been invited to collaborate in a Q-Studio workspace.">
    {!s.user ? <><Notice>Sign in or create an account with the invited email address, then open the invitation link again.</Notice>
      <div className="row"><Link className="btn primary" to={`/login?next=${encodeURIComponent("/invite?token=" + token)}`}>Sign in</Link><Link className="btn" to="/register">Create account</Link></div></> :
      <><ErrorNotice error={err} /><Button variant="primary" loading={busy} onClick={async () => {
        setBusy(true); setErr(null);
        try { const r = await post("/invitations/accept", { token }); await s.refresh(); s.setWorkspace(r.workspace_id); nav("/app"); } catch (x) { setErr(x); } finally { setBusy(false); }
      }}>Accept invitation</Button></>}
  </AuthLayout>;
}

export { get };
