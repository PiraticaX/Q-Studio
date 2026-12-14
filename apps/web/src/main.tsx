import React, { Suspense } from "react";
import { createRoot } from "react-dom/client";
import "./styles/tokens.css";
import "./styles/base.css";
import "katex/dist/katex.min.css";
import { RouterProvider, useRouter, match } from "./lib/router";
import { SessionProvider, useSession } from "./lib/session";
import { ToastProvider } from "./components/ui";
import { Landing, Pricing, Docs, Contact, Features, Terms, Privacy } from "./pages/public/Site";
import { Login, Register, VerifyEmail, Forgot, Reset, AcceptInvite } from "./pages/public/Auth";
import { AppShell } from "./pages/app/Shell";
import { desktop } from "./lib/desktop";

function Loading() {
  return <div className="loading-screen" role="status"><img src="/brand/qiris-mark-128.png" alt="QIRIS" /><div className="progress" style={{ width: 140 }} /><span>Loading Q-Studio…</span></div>;
}

const PUBLIC: [string, React.ComponentType<any>][] = [
  ["/", Landing], ["/features", Features], ["/pricing", Pricing], ["/docs", Docs], ["/docs/:section", Docs], ["/contact", Contact], ["/terms", Terms], ["/privacy", Privacy],
  ["/login", Login], ["/register", Register], ["/verify-email", VerifyEmail], ["/forgot-password", Forgot], ["/reset-password", Reset], ["/invite", AcceptInvite],
];

function Routes() {
  const { loc, navigate } = useRouter(); const s = useSession();
  if (s.loading) return <Loading />;
  if (loc.path.startsWith("/app")) {
    if (desktop && !s.user) return <div className="loading-screen"><h1>Local workspace unavailable</h1><p>Restart Q-Studio to reconnect to the local engine.</p></div>;
    if (!s.user) { navigate(`/login?next=${encodeURIComponent(loc.path + window.location.search)}`, { replace: true }); return <Loading />; }
    if (s.user.status === "unverified") { navigate("/verify-email", { replace: true }); return <Loading />; }
    return <AppShell />;
  }
  for (const [p, C] of PUBLIC) { const m = match(p, loc.path); if (m) return <C params={m} />; }
  return <div className="loading-screen"><h1>Page not found</h1><a className="link" href="/">Back to Q-Studio</a></div>;
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode><RouterProvider><SessionProvider><ToastProvider><Suspense fallback={<Loading />}><Routes /></Suspense></ToastProvider></SessionProvider></RouterProvider></React.StrictMode>,
);
