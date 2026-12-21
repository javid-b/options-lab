import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@shared/lib/api";
import { useApp, useAsync } from "@shared/lib/store";
import { Err, GreeksRow, Loading, NumField, Quality, Sheet, Stat, Warn, cls, legText, money, num, pct } from "../ui";

export default function Portfolio() {
  const { accountId, account, setDraft, refreshAccounts, bump } = useApp();
  const nav = useNavigate();
  const pf = useAsync(() => api.get(`/accounts/${accountId}/portfolio`), [accountId], !!accountId);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [open, setOpen] = useState<Record<number, boolean>>({});
  const [leg, setLeg] = useState<any>(null);         // leg action sheet
  const [closeS, setCloseS] = useState<any>(null);   // strategy close confirm
  const [busy, setBusy] = useState(false);
  const reload = () => { pf.reload(); refreshAccounts(); bump(); };
  const act = async (fn: () => Promise<any>, done: string) => {
    setBusy(true);
    try { setErr(null); await fn(); setMsg(done); setTimeout(() => setMsg(null), 2500); reload(); }
    catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const d = pf.data;
  return (
    <div>
      <Err e={pf.error || err} />
      {msg && <div className="alert ok">{msg}</div>}
      <Loading on={pf.loading && !d} />
      {d && (
        <>
          <div className="card">
            <div className="row between"><span className="sec small">{account?.name} · valued {d.account.valuation_date}</span>
              <button className="sm" onClick={reload} disabled={pf.loading}>{pf.loading ? "…" : "Refresh"}</button></div>
            <div className="stats mt">
              <Stat k="Equity" v={money(d.account.equity, 0)} />
              <Stat k="Unrealized P&L" v={money(d.account.unrealized_pnl, 0, true)} tone={d.account.unrealized_pnl} />
              <Stat k="Buying power" v={money(d.account.buying_power, 0)} tone={d.account.buying_power < 0 ? -1 : undefined} />
              <Stat k="Collateral" v={money(d.account.cash_reserved, 0)} h={`margin use ${pct(d.account.margin_utilization, 1)}`} />
            </div>
            <div className="mt" /><GreeksRow g={d.greeks} />
            <div className="row mt">
              <button className="sm grow" onClick={() => nav("/risk")}>Risk analysis</button>
              <button className="sm grow" onClick={() => nav("/simulate?tab=mc")}>Monte Carlo</button>
              <button className="sm grow" onClick={() => nav("/simulate?tab=ff")}>Fast-forward</button>
            </div>
          </div>
          <Warn items={d.warnings} />
          {d.settlement_events?.length > 0 && <div className="alert info">Settled at expiration: {d.settlement_events.map((e: any) => `${e.event} (settle ${num(e.settlement, 2)})`).join(", ")}</div>}
          {!d.strategies.length && <div className="card empty">No open positions.<div className="mt"><button className="primary" onClick={() => nav("/trade")}>Build a trade</button></div></div>}
          {d.strategies.map((s: any) => (
            <div key={s.id} className="card">
              <div className="row between" onClick={() => setOpen({ ...open, [s.id]: !open[s.id] })}>
                <div>
                  <div className="t1" style={{ fontWeight: 650 }}>{s.name}</div>
                  <div className="small sec">{s.underlying} {num(s.underlying_price, 2)} <Quality q={s.underlying_quality} /> · opened {s.opened_at}</div>
                </div>
                <div style={{ textAlign: "right" }}>
                  <div className={"mono " + cls(s.unrealized)} style={{ fontWeight: 650 }}>{money(s.unrealized, 0, true)}</div>
                  <div className="tiny muted">{open[s.id] ? "▲" : "▼"} details</div>
                </div>
              </div>
              <div className="stats three mt">
                <Stat k="Value" v={money(s.market_value, 0)} />
                <Stat k="Collateral" v={money(s.requirement, 0)} />
                <Stat k="Worst case" v={s.unlimited_loss ? <span className="unlimited">UNLIMITED</span> : <span className="neg">{money(s.worst_case_from_now, 0)}</span>} />
              </div>
              {open[s.id] && (
                <>
                  <div className="list mt">
                    {s.legs.map((l: any) => (
                      <div key={l.id} className="item" onClick={() => setLeg({ ...l, strategy: s })}>
                        <div>
                          <div className="t1 mono">{legText(l)}</div>
                          <div className="t2">entry {num(l.entry_price)} · mark {num(l.mark)} <Quality q={l.mark_quality} /> {l.dte !== null && l.dte !== undefined ? `· ${l.dte}d` : ""}</div>
                          <div>{l.flags.map((f: string) => <span key={f} className={"flag " + (f.includes("assignment") ? "crit" : "")}>{f.replace(/_/g, " ")}</span>)}</div>
                        </div>
                        <div className="r">
                          <div className={"mono " + cls(l.unrealized)}>{money(l.unrealized, 0, true)}</div>
                          <div className="t2">Δ {num(l.greeks.delta, 1)} · Θ {num(l.greeks.theta, 2)}</div>
                        </div>
                      </div>
                    ))}
                  </div>
                  {s.entry && s.entry.max_profit !== undefined && <div className="muted tiny mt">At entry: max profit {s.entry.unlimited_profit ? "unlimited" : money(s.entry.max_profit, 0)},
                    max loss {s.entry.unlimited_loss ? "UNLIMITED" : money(s.entry.max_loss, 0)}, POP {pct(s.entry.probability_of_profit)} (model)</div>}
                  <div className="row mt">
                    <button className="sm grow" onClick={() => { setDraft({ symbol: s.underlying, legs: [], strategy_id: s.id, name: s.name }); nav("/trade"); }}>Add legs</button>
                    <button className="sm danger grow" onClick={() => setCloseS(s)}>Close strategy</button>
                  </div>
                </>
              )}
            </div>
          ))}
        </>
      )}
      <LegSheet leg={leg} busy={busy} onClose={() => setLeg(null)}
        onCloseLeg={(q) => { const l = leg; setLeg(null); act(() => api.post(`/accounts/${accountId}/legs/${l.id}/close`, { quantity: q }), "Leg closed."); }}
        onRoll={(exp, k) => { const l = leg; setLeg(null); act(() => api.post(`/accounts/${accountId}/legs/${l.id}/roll`, { expiration: exp, strike: k, acknowledge_unlimited: true }), "Leg rolled."); }} />
      <Sheet open={!!closeS} onClose={() => setCloseS(null)} title="Close strategy">
        {closeS && <div className="col">
          <div>Close all {closeS.legs.length} legs of <b>{closeS.name}</b> at market (buy back shorts at the ask, sell longs at the bid, per execution settings)?</div>
          <div className="row"><button className="grow" onClick={() => setCloseS(null)}>Cancel</button>
            <button className="danger grow" disabled={busy} onClick={() => { const s = closeS; setCloseS(null); act(() => api.post(`/accounts/${accountId}/strategies/${s.id}/close`), "Strategy closed."); }}>Close all legs</button></div>
        </div>}
      </Sheet>
    </div>
  );
}

function LegSheet({ leg, busy, onClose, onCloseLeg, onRoll }: { leg: any; busy: boolean; onClose: () => void;
  onCloseLeg: (q: number) => void; onRoll: (exp: string, strike: number) => void }) {
  const [mode, setMode] = useState<"info" | "close" | "roll">("info");
  const [q, setQ] = useState<number | null>(null);
  const [exp, setExp] = useState("");
  const [k, setK] = useState<number | null>(null);
  const exps = useAsync(() => api.get(`/market/expirations/${leg?.strategy?.underlying}`), [leg?.id, mode], !!leg && mode === "roll");
  if (!leg) return null;
  const reset = () => { setMode("info"); setQ(null); setExp(""); setK(null); };
  const close = () => { reset(); onClose(); };
  return (
    <Sheet open onClose={close} title={legText(leg)}>
      {mode === "info" && (
        <div className="col">
          <div className="stats three">
            <Stat k="Entry" v={num(leg.entry_price)} /><Stat k="Mark" v={num(leg.mark)} h={<Quality q={leg.mark_quality} />} />
            <Stat k="Unrealized" v={money(leg.unrealized, 0, true)} tone={leg.unrealized} h={pct(leg.return_pct, 1, true)} />
            <Stat k="IV" v={pct(leg.iv, 1)} /><Stat k="DTE" v={leg.dte ?? "—"} /><Stat k="Value" v={money(leg.market_value, 0)} />
          </div>
          <GreeksRow g={leg.greeks} />
          {leg.dividend_risk && <div className="alert warn small">Ex-dividend {leg.dividend_risk.ex_date} ({leg.dividend_risk.status}): dividend {money(leg.dividend_risk.amount)} vs time value {money(leg.dividend_risk.extrinsic)}.</div>}
          <div className="row">
            <button className="grow" onClick={() => { setQ(leg.quantity); setMode("close"); }}>Close…</button>
            {leg.kind === "option" && <button className="grow" onClick={() => { setK(leg.strike); setMode("roll"); }}>Roll…</button>}
          </div>
        </div>
      )}
      {mode === "close" && (
        <div className="col">
          <div>{leg.side === "buy" ? "Sell to close" : "Buy to close"} at market (bid/ask per execution settings).</div>
          <label className="f">Quantity (max {leg.quantity})<NumField value={q} min={1} max={leg.quantity} onChange={setQ} /></label>
          <div className="row"><button className="grow" onClick={() => setMode("info")}>Back</button>
            <button className="primary grow" disabled={busy || !q || q < 1 || q > leg.quantity} onClick={() => { const n = q as number; reset(); onCloseLeg(n); }}>Close {q ?? ""}</button></div>
        </div>
      )}
      {mode === "roll" && (
        <div className="col">
          <div className="small sec">Closes {leg.quantity} × {leg.expiration} {leg.strike} {leg.option_type} and opens the same side at the new expiration and strike, in the same strategy.</div>
          <label className="f">New expiration
            <select value={exp} onChange={(e) => setExp(e.target.value)}>
              <option value="">Select…</option>
              {(exps.data?.data || []).filter((e: any) => e.date > leg.expiration).map((e: any) => <option key={e.date} value={e.date}>{e.date} ({e.dte}d)</option>)}
            </select></label>
          <label className="f">New strike<NumField value={k} onChange={setK} /></label>
          <div className="row"><button className="grow" onClick={() => setMode("info")}>Back</button>
            <button className="primary grow" disabled={busy || !exp || !k} onClick={() => { const e = exp, s = k as number; reset(); onRoll(e, s); }}>Roll</button></div>
        </div>
      )}
    </Sheet>
  );
}
