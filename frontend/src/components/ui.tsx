import React from "react";
import { cls, money, timeAgo } from "../lib/format";

export function Card({ title, right, children, className = "", style }: { title?: React.ReactNode; right?: React.ReactNode;
  children: React.ReactNode; className?: string; style?: React.CSSProperties }) {
  return (
    <div className={"card " + className} style={style}>
      {(title || right) && (
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
          {title ? <h2 style={{ margin: 0 }}>{title}</h2> : <span />}
          {right}
        </div>
      )}
      {children}
    </div>
  );
}

export function Stat({ label, value, hint, tone }: { label: React.ReactNode; value: React.ReactNode; hint?: React.ReactNode;
  tone?: number | null }) {
  return (
    <div className="stat">
      <span className="label">{label}</span>
      <span className={"value " + (tone !== undefined ? cls(tone) : "")}>{value}</span>
      {hint && <span className="hint">{hint}</span>}
    </div>
  );
}

const QLABEL: Record<string, string> = {
  realtime: "Real-time", delayed: "Delayed", end_of_day: "End of day", historical: "Historical",
  simulated: "Simulated", reconstructed: "Reconstructed", modelled: "Modelled", model: "Model price", unavailable: "Unavailable",
  settlement: "Settlement", stale: "Stale",
};

export function Quality({ q, asOf, provider, stale }: { q?: string; asOf?: string; provider?: string; stale?: boolean }) {
  if (!q) return null;
  const key = stale ? "stale" : q;
  return (
    <span className="row" style={{ gap: 6 }}>
      <span className={"badge q-" + key} title={provider ? `Source: ${provider}` : undefined}>{QLABEL[key] || key}</span>
      {asOf && <span className="muted" style={{ fontSize: 11 }} title={asOf}>updated {timeAgo(asOf)}</span>}
    </span>
  );
}

export function ErrorBox({ error }: { error?: string | null }) {
  if (!error) return null;
  return <div className="alert err">{error}</div>;
}

export function Warnings({ items }: { items?: string[] }) {
  if (!items || !items.length) return null;
  return <div className="alert warn">{items.map((w, i) => <div key={i}>{w}</div>)}</div>;
}

export function Loading({ on, text = "Loading…" }: { on: boolean; text?: string }) {
  if (!on) return null;
  return <div className="muted" style={{ padding: 8 }}>{text}</div>;
}

export function Modal({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string;
  children: React.ReactNode }) {
  if (!open) return null;
  return (
    <div className="modal-bg" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
          <h2 style={{ margin: 0 }}>{title}</h2>
          <button className="ghost" onClick={onClose}>Close</button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function Seg<T extends string | number>({ value, options, onChange }: { value: T;
  options: { value: T; label: React.ReactNode }[]; onChange: (v: T) => void }) {
  return (
    <div className="seg">
      {options.map((o) => (
        <button key={String(o.value)} className={o.value === value ? "on" : ""} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Tabs({ value, tabs, onChange }: { value: string; tabs: { id: string; label: string }[];
  onChange: (v: string) => void }) {
  return (
    <div className="tabs">
      {tabs.map((t) => <button key={t.id} className={t.id === value ? "on" : ""} onClick={() => onChange(t.id)}>{t.label}</button>)}
    </div>
  );
}

export function NumIn({ value, onChange, step = 1, min, max, width = 90, placeholder }: { value: number | null | undefined;
  onChange: (v: number | null) => void; step?: number; min?: number; max?: number; width?: number; placeholder?: string }) {
  return (
    <input type="number" style={{ width }} value={value ?? ""} step={step} min={min} max={max} placeholder={placeholder}
      onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} />
  );
}

/** Percentage input: shows percent, stores decimal. */
export function PctIn({ value, onChange, step = 1, width = 80 }: { value: number | null | undefined;
  onChange: (v: number | null) => void; step?: number; width?: number }) {
  const shown = value === null || value === undefined ? "" : +(value * 100).toFixed(2);
  return (
    <span className="row" style={{ gap: 3 }}>
      <input type="number" style={{ width }} value={shown} step={step}
        onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value) / 100)} />
      <span className="muted">%</span>
    </span>
  );
}

export function Money({ v, dp = 2, signed = true }: { v: any; dp?: number; signed?: boolean }) {
  return <span className={cls(v)}>{money(v, dp, signed)}</span>;
}

export function NotImplemented({ phase, children }: { phase: string; children?: React.ReactNode }) {
  return (
    <div className="alert info">
      <b>Not implemented yet — {phase}.</b> {children}
    </div>
  );
}
