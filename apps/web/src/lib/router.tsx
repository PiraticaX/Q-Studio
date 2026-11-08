// Minimal history-API router: path patterns with :params, link interception, scroll reset.
import React, { createContext, useContext, useEffect, useState } from "react";

type Loc = { path: string; search: URLSearchParams };
const Ctx = createContext<{ loc: Loc; navigate: (to: string, opts?: { replace?: boolean }) => void }>(null as any);

function current(): Loc { return { path: window.location.pathname, search: new URLSearchParams(window.location.search) }; }

export function RouterProvider({ children }: { children: React.ReactNode }) {
  const [loc, setLoc] = useState<Loc>(current());
  useEffect(() => {
    const on = () => setLoc(current());
    window.addEventListener("popstate", on);
    return () => window.removeEventListener("popstate", on);
  }, []);
  const navigate = (to: string, opts?: { replace?: boolean }) => {
    if (opts?.replace) window.history.replaceState(null, "", to); else window.history.pushState(null, "", to);
    setLoc(current());
    if (!to.includes("#")) document.querySelector(".main")?.scrollTo(0, 0);
  };
  return <Ctx.Provider value={{ loc, navigate }}>{children}</Ctx.Provider>;
}

export function useRouter() { return useContext(Ctx); }
export function useNavigate() { return useContext(Ctx).navigate; }
export function useSearch() { return useContext(Ctx).loc.search; }

export function match(pattern: string, path: string): Record<string, string> | null {
  const p = pattern.split("/").filter(Boolean); const s = path.split("/").filter(Boolean);
  if (pattern.endsWith("/*")) { if (s.length < p.length - 1) return null; }
  else if (p.length !== s.length) return null;
  const out: Record<string, string> = {};
  for (let i = 0; i < p.length; i++) {
    if (p[i] === "*") break;
    if (p[i].startsWith(":")) out[p[i].slice(1)] = decodeURIComponent(s[i]);
    else if (p[i] !== s[i]) return null;
  }
  return out;
}

export function Link({ to, children, className, ...rest }: { to: string; children: React.ReactNode; className?: string } & React.AnchorHTMLAttributes<HTMLAnchorElement>) {
  const { navigate } = useRouter();
  return <a href={to} className={className} {...rest} onClick={(e) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0 || to.startsWith("http") || to.startsWith("/api/")) return;
    e.preventDefault(); navigate(to);
  }}>{children}</a>;
}
