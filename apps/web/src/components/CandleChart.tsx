import { useMemo, useRef, useState, type MouseEvent } from "react";

import { compactIN, inr } from "../client";

export interface Candle {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface Levels {
  entry?: number | null;
  stop?: number | null;
  target?: number | null;
}

const W = 960;
const PRICE_H = 330;
const VOL_H = 80;
const GAP = 14;
const AXIS = 64; // right-hand price axis
const H = PRICE_H + GAP + VOL_H + 22;

function sma(values: number[], n: number): (number | null)[] {
  let sum = 0;
  return values.map((v, i) => {
    sum += v;
    if (i >= n) sum -= values[i - n];
    return i >= n - 1 ? sum / n : null;
  });
}

function niceTicks(min: number, max: number, count = 5): number[] {
  const span = max - min || 1;
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const out: number[] = [];
  for (let t = Math.ceil(min / step) * step; t <= max; t += step) out.push(t);
  return out;
}

export default function CandleChart({ candles, levels, showSma = true }: { candles: Candle[]; levels?: Levels; showSma?: boolean }) {
  const ref = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<number | null>(null);

  const geo = useMemo(() => {
    const closes = candles.map((c) => c.close);
    const s20 = sma(closes, 20);
    const s50 = sma(closes, 50);
    const extras = [levels?.stop, levels?.target].filter((v): v is number => typeof v === "number" && v > 0);
    let lo = Math.min(...candles.map((c) => c.low), ...extras);
    let hi = Math.max(...candles.map((c) => c.high), ...extras);
    const pad = (hi - lo) * 0.06 || 1;
    lo -= pad;
    hi += pad;
    const plotW = W - AXIS;
    const step = plotW / Math.max(candles.length, 1);
    const x = (i: number) => i * step + step / 2;
    const y = (p: number) => ((hi - p) / (hi - lo)) * PRICE_H;
    const vmax = Math.max(...candles.map((c) => c.volume), 1);
    const vy = (v: number) => PRICE_H + GAP + VOL_H - (v / vmax) * VOL_H;
    const line = (series: (number | null)[]) =>
      series.map((v, i) => (v === null ? null : `${x(i).toFixed(1)},${y(v).toFixed(1)}`)).filter(Boolean).join(" ");
    return { s20, s50, lo, hi, step, x, y, vy, plotW, line };
  }, [candles, levels?.stop, levels?.target]);

  if (candles.length < 2) return <p className="py-20 text-center text-sm text-slate-400">Not enough price history to chart.</p>;

  const { s20, s50, lo, hi, step, x, y, vy, plotW, line } = geo;
  const body = Math.max(1, step * 0.62);
  const labelEvery = Math.ceil(candles.length / 8);
  const active = hover !== null ? candles[hover] : candles[candles.length - 1];
  const activePrev = hover !== null && hover > 0 ? candles[hover - 1] : candles[candles.length - 2];
  const chg = active.close - activePrev.close;

  function onMove(e: MouseEvent<SVGSVGElement>) {
    const box = ref.current?.getBoundingClientRect();
    if (!box) return;
    const px = ((e.clientX - box.left) / box.width) * W;
    const i = Math.floor(px / step);
    setHover(i >= 0 && i < candles.length && px < plotW ? i : null);
  }

  const levelLines: [string, number | null | undefined, string][] = [
    ["Target", levels?.target, "#34d399"],
    ["Entry", levels?.entry, "#94a3b8"],
    ["Stop", levels?.stop, "#f87171"],
  ];

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-400">
        <span className="text-slate-300">{new Date(active.date).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" })}</span>
        <span>O <b className="font-medium text-slate-200">{inr(active.open)}</b></span>
        <span>H <b className="font-medium text-slate-200">{inr(active.high)}</b></span>
        <span>L <b className="font-medium text-slate-200">{inr(active.low)}</b></span>
        <span>C <b className={`font-medium ${chg >= 0 ? "text-emerald-400" : "text-red-400"}`}>{inr(active.close)}</b></span>
        <span>Vol <b className="font-medium text-slate-200">{compactIN(active.volume)}</b></span>
        {showSma && (
          <>
            <span className="flex items-center gap-1"><i className="inline-block h-0.5 w-3 bg-sky-400" /> SMA 20</span>
            <span className="flex items-center gap-1"><i className="inline-block h-0.5 w-3 bg-amber-400" /> SMA 50</span>
          </>
        )}
      </div>
      <svg ref={ref} viewBox={`0 0 ${W} ${H}`} className="w-full select-none" role="img" aria-label="Price chart"
        onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
        {niceTicks(lo, hi).map((t) => (
          <g key={t}>
            <line x1={0} x2={plotW} y1={y(t)} y2={y(t)} stroke="#1e293b" strokeWidth={1} />
            <text x={plotW + 6} y={y(t) + 4} fontSize={11} fill="#64748b">{t.toFixed(t < 100 ? 2 : 0)}</text>
          </g>
        ))}
        {candles.map((c, i) =>
          i % labelEvery === 0 ? (
            <text key={`d${i}`} x={x(i)} y={H - 4} fontSize={11} fill="#64748b" textAnchor="middle">
              {new Date(c.date).toLocaleDateString("en-IN", { day: "2-digit", month: "short" })}
            </text>
          ) : null,
        )}
        {candles.map((c, i) => {
          const up = c.close >= c.open;
          const color = up ? "#10b981" : "#ef4444";
          const top = y(Math.max(c.open, c.close));
          const bottom = y(Math.min(c.open, c.close));
          return (
            <g key={i} opacity={hover === null || hover === i ? 1 : 0.85}>
              <line x1={x(i)} x2={x(i)} y1={y(c.high)} y2={y(c.low)} stroke={color} strokeWidth={1} />
              <rect x={x(i) - body / 2} y={top} width={body} height={Math.max(1, bottom - top)} fill={color} rx={0.5} />
              <rect x={x(i) - body / 2} y={vy(c.volume)} width={body} height={PRICE_H + GAP + VOL_H - vy(c.volume)}
                fill={color} opacity={0.35} />
            </g>
          );
        })}
        {showSma && <polyline points={line(s20)} fill="none" stroke="#38bdf8" strokeWidth={1.5} />}
        {showSma && <polyline points={line(s50)} fill="none" stroke="#fbbf24" strokeWidth={1.5} />}
        {levelLines.map(([label, v, color]) =>
          typeof v === "number" && v > lo && v < hi ? (
            <g key={label}>
              <line x1={0} x2={plotW} y1={y(v)} y2={y(v)} stroke={color} strokeDasharray="6 4" strokeWidth={1.2} />
              <rect x={plotW} y={y(v) - 9} width={AXIS} height={18} fill={color} rx={3} />
              <text x={plotW + 4} y={y(v) + 4} fontSize={11} fill="#020617" fontWeight={600}>{label} {v.toFixed(1)}</text>
            </g>
          ) : null,
        )}
        {hover !== null && (
          <line x1={x(hover)} x2={x(hover)} y1={0} y2={PRICE_H + GAP + VOL_H} stroke="#475569" strokeDasharray="3 3" />
        )}
        <line x1={0} x2={plotW} y1={PRICE_H + GAP / 2} y2={PRICE_H + GAP / 2} stroke="#1e293b" />
      </svg>
    </div>
  );
}
