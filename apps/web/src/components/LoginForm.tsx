import { useState, type FormEvent } from "react";

import { ApiError, login, type Me } from "../api";

export default function LoginForm({ onLoggedIn }: { onLoggedIn: (me: Me) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onLoggedIn(await login(email, password));
    } catch (err) {
      setError(
        err instanceof ApiError && err.code === "throttled"
          ? "Too many attempts. Wait a minute and try again."
          : err instanceof ApiError && err.code === "invalid_credentials"
            ? "Wrong email or password."
            : "Could not sign in. Is the API running?",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-4 rounded-lg border border-slate-800 p-6" aria-labelledby="login-heading">
      <h2 id="login-heading" className="text-lg font-medium">
        Sign in
      </h2>
      <label className="block">
        <span className="text-sm text-slate-400">Email</span>
        <input
          type="email"
          required
          autoComplete="username"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          className="mt-1 w-full rounded border border-slate-700 bg-slate-900 px-3 py-2"
        />
      </label>
      <label className="block">
        <span className="text-sm text-slate-400">Password</span>
        <input
          type="password"
          required
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className="mt-1 w-full rounded border border-slate-700 bg-slate-900 px-3 py-2"
        />
      </label>
      {error && (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      )}
      <button
        type="submit"
        disabled={busy}
        className="rounded bg-emerald-600 px-4 py-2 font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
      >
        {busy ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}
