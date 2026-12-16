import type { ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";

const navLinkClass = ({ isActive }: { isActive: boolean }) =>
  `rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
    isActive
      ? "bg-slate-800 text-slate-100"
      : "text-slate-400 hover:bg-slate-900 hover:text-slate-200"
  }`;

export function Layout({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800/80 bg-slate-950/95">
        <div className="mx-auto flex w-full max-w-5xl flex-wrap items-center justify-between gap-3 px-6 py-4">
          <Link to="/incidents" className="group">
            <p className="text-[0.65rem] font-semibold uppercase tracking-[0.3em] text-slate-500">
              AI Incident Investigator
            </p>
            <p className="text-base font-semibold tracking-tight text-slate-100 group-hover:text-white">
              Incident console
            </p>
          </Link>
          <nav aria-label="Main navigation" className="flex items-center gap-3">
            <NavLink to="/monitoring" className={navLinkClass}>Monitoring</NavLink>
            <NavLink to="/incidents" className={navLinkClass}>
              Incidents
            </NavLink>
            <form action="/auth/logout" method="post">
              <button type="submit" className="min-h-11 rounded-md px-3 text-sm text-slate-400 hover:bg-slate-900 hover:text-slate-200 focus-visible:outline-2 focus-visible:outline-sky-400">Sign out</button>
            </form>
          </nav>
        </div>
      </header>

      <main className="mx-auto w-full max-w-5xl flex-1 px-6 py-10">
        {children}
      </main>

      <footer className="border-t border-slate-800/80 px-6 py-5">
        <div className="mx-auto max-w-5xl text-xs text-slate-500">
          Evidence-grounded investigation. The configured provider appears on
          each report; with the mock provider it is a deterministic regression
          baseline, not a claim about model quality.
        </div>
      </footer>
    </div>
  );
}
