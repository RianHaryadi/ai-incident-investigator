import { useSearchParams } from "react-router-dom";

export function LoginPage() {
  const [params] = useSearchParams();

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-6 py-12 text-slate-100">
      <section className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/60 p-8 shadow-xl">
        <p className="text-xs font-semibold uppercase tracking-[0.2em] text-sky-400">AI Incident Investigator</p>
        <h1 className="mt-5 text-3xl font-semibold tracking-tight">Sign in</h1>
        <p className="mt-3 text-sm leading-6 text-slate-400">Review incidents, follow the evidence, and investigate what happened.</p>
        {params.has("error") && (
          <p role="alert" className="mt-6 rounded-lg border border-red-900 bg-red-950/40 p-3 text-sm text-red-200">Invalid username or password. Try again.</p>
        )}
        <form action="/auth/login" method="post" className="mt-8 space-y-5">
          <div>
            <label htmlFor="username" className="block text-sm font-medium">Username</label>
            <input id="username" name="username" autoComplete="username" required maxLength={128}
              className="mt-2 min-h-11 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 text-base outline-none focus:border-sky-400 focus:ring-2 focus:ring-sky-400/30" />
          </div>
          <div>
            <label htmlFor="password" className="block text-sm font-medium">Password</label>
            <input id="password" name="password" type="password" autoComplete="current-password" required maxLength={1024}
              className="mt-2 min-h-11 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 text-base outline-none focus:border-sky-400 focus:ring-2 focus:ring-sky-400/30" />
          </div>
          <button type="submit" className="min-h-11 w-full rounded-lg bg-sky-500 px-4 py-3 text-sm font-semibold text-slate-950 transition-colors hover:bg-sky-400 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-sky-400">Sign in</button>
        </form>
        <p className="mt-6 text-xs leading-5 text-slate-500">Private workspace. Access is limited to the owner.</p>
      </section>
    </main>
  );
}
