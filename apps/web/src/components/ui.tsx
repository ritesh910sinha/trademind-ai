import type { ReactNode } from "react";

export function Card({ title, children, actions }: { title?: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-800 p-5">
      {(title || actions) && (
        <div className="mb-3 flex items-center justify-between gap-3">
          {title && <h2 className="text-lg font-medium">{title}</h2>}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

export function Button({
  children, onClick, disabled, variant = "primary", type = "button",
}: {
  children: ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  variant?: "primary" | "secondary" | "danger";
  type?: "button" | "submit";
}) {
  const styles = {
    primary: "bg-emerald-600 text-white hover:bg-emerald-500",
    secondary: "border border-slate-700 hover:bg-slate-800",
    danger: "bg-red-600 text-white hover:bg-red-500",
  }[variant];
  return (
    <button type={type} onClick={onClick} disabled={disabled} className={`rounded px-3 py-1.5 text-sm font-medium disabled:opacity-50 ${styles}`}>
      {children}
    </button>
  );
}

export function ErrorText({ error }: { error: string | null }) {
  return error ? <p role="alert" className="mt-2 text-sm text-red-400">{error}</p> : null;
}

export function Table({ head, rows, empty = "Nothing yet." }: { head: string[]; rows: ReactNode[][]; empty?: string }) {
  if (!rows.length) return <p className="text-sm text-slate-400">{empty}</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-slate-400">
          <tr>{head.map((h) => <th key={h} className="py-1 pr-4 font-normal">{h}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-slate-800">
          {rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className="py-1.5 pr-4">{c}</td>)}</tr>)}
        </tbody>
      </table>
    </div>
  );
}

export function Badge({ children, tone = "slate" }: { children: ReactNode; tone?: "green" | "red" | "amber" | "slate" }) {
  const t = { green: "bg-emerald-500/15 text-emerald-300", red: "bg-red-500/15 text-red-300", amber: "bg-amber-500/15 text-amber-300", slate: "bg-slate-700/50 text-slate-300" }[tone];
  return <span className={`rounded px-2 py-0.5 text-xs font-medium ${t}`}>{children}</span>;
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="text-slate-400">{label}</span>
      <div className="mt-1">{children}</div>
    </label>
  );
}

export const inputClass = "w-full rounded border border-slate-700 bg-slate-900 px-2 py-1.5 text-sm";

export function LineChart({ points, height = 160 }: { points: number[]; height?: number }) {
  if (points.length < 2) return <p className="text-sm text-slate-400">Not enough data to chart.</p>;
  const w = 600;
  const min = Math.min(...points), max = Math.max(...points);
  const span = max - min || 1;
  const d = points.map((p, i) => `${(i / (points.length - 1)) * w},${height - ((p - min) / span) * (height - 10) - 5}`).join(" ");
  const up = points[points.length - 1] >= points[0];
  return (
    <svg viewBox={`0 0 ${w} ${height}`} className="w-full" role="img" aria-label="Equity curve">
      <polyline fill="none" stroke={up ? "#34d399" : "#f87171"} strokeWidth="2" points={d} />
    </svg>
  );
}
