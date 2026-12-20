import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";

/** Ticker / company search with debounced provider lookup. Enter accepts the typed ticker directly. */
export default function SymbolPicker({ value, onPick, width = 220 }: { value: string; onPick: (s: string) => void;
  width?: number }) {
  const [q, setQ] = useState(value);
  const [res, setRes] = useState<any[]>([]);
  const [open, setOpen] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const t = useRef<any>(null);
  useEffect(() => setQ(value), [value]);
  useEffect(() => {
    if (!open || q.trim().length < 1) { setRes([]); return; }
    clearTimeout(t.current);
    t.current = setTimeout(async () => {
      try { setErr(null); const r = await api.get("/market/search", { q }); setRes(r.data || []); }
      catch (e: any) { setErr(e.message); setRes([]); }
    }, 300);
  }, [q, open]);
  const pick = (s: string) => { setOpen(false); setQ(s.toUpperCase()); onPick(s.toUpperCase()); };
  return (
    <div style={{ position: "relative", width }}>
      <input style={{ width: "100%" }} value={q} placeholder="Ticker or company (e.g. SPY, Nvidia)"
        onChange={(e) => { setQ(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 200)}
        onKeyDown={(e) => { if (e.key === "Enter" && q.trim()) pick(res.find((r) => r.symbol === q.toUpperCase())?.symbol || q.trim()); }} />
      {open && (res.length > 0 || err) && (
        <div style={{ position: "absolute", top: "100%", left: 0, right: 0, zIndex: 50, background: "var(--surface-2)",
          border: "1px solid var(--border)", borderRadius: 6, marginTop: 2, maxHeight: 320, overflowY: "auto",
          minWidth: 320 }}>
          {err && <div className="alert err" style={{ margin: 6 }}>{err}</div>}
          {res.map((r) => (
            <div key={r.symbol} onMouseDown={() => pick(r.symbol)} style={{ padding: "6px 10px", cursor: "pointer",
              display: "flex", gap: 8, borderBottom: "1px solid var(--border)" }}>
              <b className="mono" style={{ width: 64 }}>{r.symbol}</b>
              <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.name}</span>
              <span className="muted" style={{ fontSize: 10, textTransform: "uppercase" }}>{r.asset_type}{r.exchange ? " · " + r.exchange : ""}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
