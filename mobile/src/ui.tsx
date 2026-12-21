import React, { useEffect, useState } from "react";
import { api } from "@shared/lib/api";
import { cls, money, num, pct, timeAgo } from "@shared/lib/format";

export function Stat({ k, v, h, tone }: { k: React.ReactNode; v: React.ReactNode; h?: React.ReactNode; tone?: number | null }) {
  return (
    <div className="stat">
      <div className="k">{k}</div>
      <div className={"v " + (tone !== undefined && tone !== null ? cls(tone) : "")}>{v}</div>
      {h !== undefined && h !== null && h !== "" && <div className="h">{h}</div>}
    </div>
  );
}

const QLABEL: Record<string, string> = {
  realtime: "Real-time", delayed: "Delayed", end_of_day: "End of day", historical: "Historical", simulated: "Simulated",
  reconstructed: "Reconstructed", modelled: "Modelled", model: "Model price", unavailable: "Unavailable",
  settlement: "Settlement", stale: "Stale",
};

export function Quality({ q, asOf, stale }: { q?: string; asOf?: string; stale?: boolean }) {
  if (!q) return null;
  const key = stale ? "stale" : q;
  return (
    <span className="row" style={{ gap: 6, display: "inline-flex" }}>
      <span className={"badge q-" + key}>{QLABEL[key] || key.replace(/_/g, " ")}</span>
      {asOf && <span className="muted tiny">{timeAgo(asOf)}</span>}
    </span>
  );
}

export function Err({ e }: { e?: string | null }) {
  return e ? <div className="alert err">{e}</div> : null;
}

export function Warn({ items }: { items?: string[] }) {
  if (!items || !items.length) return null;
  return <div className="alert warn">{items.map((w, i) => <div key={i}>{w}</div>)}</div>;
}

export function Loading({ on, text = "Loading…" }: { on: boolean; text?: string }) {
  return on ? <div className="empty">{text}</div> : null;
}

export function Seg<T extends string | number>({ value, options, onChange }: {
  value: T; options: { value: T; label: React.ReactNode }[]; onChange: (v: T) => void }) {
  return (
    <div className="seg">
      {options.map((o) => <button key={String(o.value)} className={o.value === value ? "on" : ""} onClick={() => onChange(o.value)}>{o.label}</button>)}
    </div>
  );
}

export function Sheet({ open, onClose, title, children }: { open: boolean; onClose: () => void; title?: React.ReactNode; children: React.ReactNode }) {
  useEffect(() => {
    if (!open) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, [open]);
  if (!open) return null;
  return (
    <div className="sheet-bg" onClick={onClose}>
      <div className="sheet" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
        <div className="grab" />
        {title && <h3>{title}</h3>}
        {children}
      </div>
    </div>
  );
}

/** Numeric input that keeps the text while typing (e.g. "1." or "") and reports numbers or null. */
export function NumField({ value, onChange, step, min, max, placeholder }: {
  value: number | null | undefined; onChange: (v: number | null) => void; step?: number; min?: number; max?: number; placeholder?: string }) {
  const [txt, setTxt] = useState(value === null || value === undefined ? "" : String(value));
  useEffect(() => {
    const cur = txt === "" ? null : Number(txt);
    if (cur !== value) setTxt(value === null || value === undefined ? "" : String(value));
  }, [value]); // eslint-disable-line
  return (
    <input inputMode="decimal" value={txt} step={step} min={min} max={max} placeholder={placeholder}
      onChange={(e) => {
        const t = e.target.value.replace(",", ".");
        setTxt(t);
        if (t === "") onChange(null);
        else if (!isNaN(Number(t))) onChange(Number(t));
      }} />
  );
}

export function MaxVal({ v, unlimited }: { v: any; unlimited: boolean }) {
  return unlimited ? <span className="unlimited">UNLIMITED</span> : <span className={cls(v)}>{money(v, 0, true)}</span>;
}

export function legText(l: any) {
  if (l.kind === "stock") return `${l.side === "buy" ? "Long" : "Short"} ${l.quantity} sh`;
  return `${l.side === "buy" ? "+" : "−"}${l.quantity} ${l.strike} ${l.option_type === "call" ? "C" : "P"} ${String(l.expiration).slice(5)}`;
}

/** Symbol search with debounced provider lookup. */
export function SymbolSearch({ value, onPick, placeholder = "Ticker or company" }: {
  value: string; onPick: (s: string) => void; placeholder?: string }) {
  const [q, setQ] = useState(value);
  const [res, setRes] = useState<any[]>([]);
  const [open, setOpen] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => setQ(value), [value]);
  useEffect(() => {
    if (!open || q.trim().length < 1 || q.toUpperCase() === value) { setRes([]); return; }
    const t = setTimeout(async () => {
      try { setErr(null); const r = await api.get("/market/search", { q }); setRes((r.data || []).slice(0, 8)); }
      catch (e: any) { setErr(e.message); setRes([]); }
    }, 300);
    return () => clearTimeout(t);
  }, [q, open]); // eslint-disable-line
  const pick = (s: string) => { setOpen(false); setRes([]); setQ(s.toUpperCase()); onPick(s.toUpperCase()); };
  return (
    <div>
      <input value={q} placeholder={placeholder} autoCapitalize="characters" autoCorrect="off" spellCheck={false}
        onFocus={() => setOpen(true)} onChange={(e) => { setQ(e.target.value); setOpen(true); }}
        onKeyDown={(e) => { if (e.key === "Enter" && q.trim()) pick(res[0]?.symbol || q.trim()); }} />
      {err && <div className="alert err mt">{err}</div>}
      {open && res.length > 0 && (
        <div className="results">
          {res.map((r) => (
            <div key={r.symbol} className="item" onClick={() => pick(r.symbol)}>
              <div><div className="t1">{r.symbol}</div><div className="t2">{r.name}</div></div>
              <div className="r tiny muted">{r.asset_type}{r.exchange ? ` · ${r.exchange}` : ""}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function GreeksRow({ g, spot }: { g: any; spot?: number }) {
  return (
    <div className="stats three">
      <Stat k="Delta (sh)" v={num(g.delta, 1)} h={spot ? money(g.delta * spot, 0) : undefined} />
      <Stat k="Theta /day" v={money(g.theta, 2, true)} tone={g.theta} />
      <Stat k="Vega /pt" v={num(g.vega, 1)} />
      <Stat k="Gamma" v={num(g.gamma, 3)} />
      {g.rho !== undefined && <Stat k="Rho /1%" v={num(g.rho, 1)} />}
    </div>
  );
}

export { cls, money, num, pct };
