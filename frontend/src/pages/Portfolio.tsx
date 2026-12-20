import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Card, ErrorBox, Loading, Modal, NumIn, Stat, Tabs, Warnings } from "../components/ui";
import { MarginLimitsTab, RiskTab } from "./PortfolioRisk";
import { heat } from "../components/charts";
import { api } from "../lib/api";
import { useApp, useAsync } from "../lib/store";
import { cls, money, num, pct } from "../lib/format";

export function AccountSummary({ a, greeks }: { a: any; greeks: any }) {
  return (
    <div className="grid g6">
      <Stat label="Equity (portfolio value)" value={money(a.equity, 0)} hint={`start ${money(a.starting_capital, 0)}`} />
      <Stat label="Total P&L" value={money(a.total_pnl, 0, true)} tone={a.total_pnl} hint={`return ${pct(a.total_return, 2, true)}`} />
      <Stat label="Realized P&L" value={money(a.realized_pnl, 0, true)} tone={a.realized_pnl} hint="net of commissions & fees" />
      <Stat label="Unrealized P&L" value={money(a.unrealized_pnl, 0, true)} tone={a.unrealized_pnl} />
      <Stat label="Cash" value={money(a.cash, 0)} hint={`positions ${money(a.positions_value, 0)}`} />
      <Stat label="Buying power" value={money(a.buying_power, 0)} tone={a.buying_power < 0 ? -1 : undefined} />
      <Stat label="Cash reserved (collateral)" value={money(a.cash_reserved, 0)} />
      <Stat label="Margin utilisation" value={pct(a.margin_utilization, 1)} hint={a.settings?.margin_mode ? `mode: ${String(a.settings.margin_mode).replace(/_/g, " ")}` : undefined} />
      <Stat label="Max potential loss" value={a.max_potential_loss_unlimited ? <span className="unlimited">UNLIMITED</span> : money(a.max_potential_loss, 0)}
        hint="worst case from current marks" />
      <Stat label="Net delta" value={num(greeks.delta, 1)} hint="share-equivalents" />
      <Stat label="Theta / day" value={money(greeks.theta, 2, true)} tone={greeks.theta} />
      <Stat label="Vega / gamma" value={`${num(greeks.vega, 1)} / ${num(greeks.gamma, 3)}`} hint="$ per vol pt / Δ per $1" />
    </div>
  );
}

export default function Portfolio() {
  const { accountId, account, setDraft, refreshAccounts, bump } = useApp();
  const nav = useNavigate();
  const pf = useAsync(() => api.get(`/accounts/${accountId}/portfolio`), [accountId], !!accountId);
  const stress = useAsync(() => api.post(`/accounts/${accountId}/stress`, {}), [accountId, pf.data], !!accountId && !!pf.data?.strategies?.length);
  const [err, setErr] = useState<string | null>(null);
  const [roll, setRoll] = useState<any>(null);
  const [tab, setTab] = useState("positions");
  const [closeLeg, setCloseLeg] = useState<any>(null);
  const reload = () => { pf.reload(); refreshAccounts(); bump(); };
  const act = async (fn: () => Promise<any>) => { try { setErr(null); await fn(); reload(); } catch (e: any) { setErr(e.message); } };
  const d = pf.data;
  const maxAbs = stress.data ? Math.max(1, ...stress.data.rows.flatMap((r: any) => r.cells.map((c: any) => Math.abs(c.pnl)))) : 1;
  return (
    <div>
      <div className="page-head"><div><h1>My Portfolio</h1><div className="sub">{account?.name} · {account?.kind === "simulation" ? "simulation account" : "paper account"}{d ? ` · valued ${d.account.valuation_date}` : ""}</div></div>
        <span style={{ flex: 1 }} /><button onClick={reload}>Refresh marks</button>
        <button onClick={() => nav("/simulator?tab=mc")}>Monte Carlo of portfolio</button>
        <button onClick={() => nav("/simulator?tab=ff")}>Fast-forward…</button></div>
      <ErrorBox error={pf.error || err} />
      <Loading on={pf.loading && !d} />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "positions", label: "Positions & exposure" }, { id: "risk", label: "Risk analysis" }, { id: "limits", label: "Margin & limits" }]} />
      {d && tab === "risk" && accountId && <RiskTab accountId={accountId} />}
      {d && tab === "limits" && accountId && <><Card className="mb"><AccountSummary a={d.account} greeks={d.greeks} /></Card><MarginLimitsTab accountId={accountId} pf={d} onChange={reload} /></>}
      {d && tab === "positions" && (
        <>
          <Warnings items={d.warnings} />
          {d.settlement_events?.length > 0 && <div className="alert info">Settled expirations: {d.settlement_events.map((e: any) => `${e.event} (settle ${num(e.settlement, 2)})`).join(", ")}</div>}
          <Card className="mb"><AccountSummary a={d.account} greeks={d.greeks} /></Card>
          <Card className="mb" title="Open strategies" right={<button className="primary small" onClick={() => nav("/builder")}>New strategy</button>}>
            {!d.strategies.length && <div className="empty">No open positions.</div>}
            {d.strategies.map((s: any) => (
              <div key={s.id} className="card mb" style={{ background: "var(--surface-2)" }}>
                <div className="row mb">
                  <b>{s.name}</b><span className="sec">{s.underlying} {num(s.underlying_price, 2)}</span>
                  <span className={"badge q-" + s.underlying_quality}>{s.underlying_quality}</span>
                  <span className="muted">opened {s.opened_at}</span>
                  <span style={{ flex: 1 }} />
                  <span>Value <b className="mono">{money(s.market_value, 0)}</b></span>
                  <span>Unrealized <b className={"mono " + cls(s.unrealized)}>{money(s.unrealized, 0, true)}</b></span>
                  <span>Realized <b className={"mono " + cls(s.realized)}>{money(s.realized, 0, true)}</b></span>
                  <span>Collateral <b className="mono">{money(s.requirement, 0)}</b></span>
                  <span>Worst case {s.unlimited_loss ? <span className="unlimited">UNLIMITED</span> : <b className="mono neg">{money(s.worst_case_from_now, 0)}</b>}</span>
                  <button className="small" onClick={() => { setDraft({ symbol: s.underlying, legs: [], strategy_id: s.id, name: s.name }); nav("/builder"); }}>Add legs</button>
                  <button className="small danger" onClick={() => confirm(`Close all legs of ${s.name} at market?`) && act(() => api.post(`/accounts/${accountId}/strategies/${s.id}/close`))}>Close strategy</button>
                </div>
                <div className="scroll-x">
                  <table className="t">
                    <thead><tr><th className="l">Leg</th><th>Qty</th><th>Entry</th><th>Mark</th><th className="l">Mark data</th><th>IV</th><th>DTE</th><th>Value</th>
                      <th>Unrealized</th><th>Return</th><th>Δ</th><th>Γ</th><th>Θ/day</th><th>Vega</th><th className="l">Risk flags</th><th /></tr></thead>
                    <tbody>{s.legs.map((l: any) => (
                      <tr key={l.id}>
                        <td className="l txt">{l.side === "buy" ? "Long" : "Short"} {l.kind === "stock" ? "shares" : `${l.expiration} ${l.strike} ${l.option_type}`}{l.multiplier !== 100 && l.kind === "option" ? ` (×${l.multiplier})` : ""}</td>
                        <td>{l.quantity}</td><td>{num(l.entry_price)}</td><td>{num(l.mark)}</td>
                        <td className="l"><span className={"badge q-" + l.mark_quality}>{l.mark_quality}</span></td>
                        <td>{pct(l.iv, 1)}</td><td>{l.dte ?? "—"}</td><td>{money(l.market_value, 0)}</td>
                        <td className={cls(l.unrealized)}>{money(l.unrealized, 0, true)}</td><td className={cls(l.return_pct)}>{pct(l.return_pct, 1, true)}</td>
                        <td>{num(l.greeks.delta, 1)}</td><td>{num(l.greeks.gamma, 3)}</td><td>{num(l.greeks.theta, 2)}</td><td>{num(l.greeks.vega, 1)}</td>
                        <td className="l">{l.flags.map((f: string) => <span key={f} className={"flag " + (f.includes("assignment") ? "crit" : "")}
                          title={f === "dividend_assignment_risk" && l.dividend_risk ? `Ex-dividend ${l.dividend_risk.ex_date} (${l.dividend_risk.status}): dividend ${money(l.dividend_risk.amount)} > time value ${money(l.dividend_risk.extrinsic)} — likely early assignment the day before` : undefined}>{f.replace(/_/g, " ")}</span>)}</td>
                        <td className="row" style={{ gap: 4, justifyContent: "flex-end" }}>
                          <button className="small" onClick={() => setCloseLeg({ ...l, qty: l.quantity })}>Close</button>
                          {l.kind === "option" && <button className="small" onClick={() => setRoll({ ...l, newExp: "", newStrike: l.strike, symbol: s.underlying })}>Roll</button>}
                        </td>
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
                {s.entry && s.entry.max_profit !== undefined && <div className="muted mt" style={{ fontSize: 11 }}>At entry: max profit {s.entry.unlimited_profit ? "unlimited" : money(s.entry.max_profit, 0)},
                  max loss {s.entry.unlimited_loss ? "UNLIMITED" : money(s.entry.max_loss, 0)}, breakevens {(s.entry.breakevens || []).map((b: number) => num(b, 2)).join(" / ")},
                  POP {pct(s.entry.probability_of_profit)} (model) {s.entry.override_used ? "· entered with constraint OVERRIDE" : ""}{s.entry.note ? " · " + s.entry.note : ""}</div>}
              </div>
            ))}
          </Card>
          <div className="grid g3 mb">
            <Card title="Exposure by underlying">
              <table className="t"><thead><tr><th className="l">Underlying</th><th>Strategies</th><th>Value</th><th>Δ</th><th>$Δ</th></tr></thead>
                <tbody>{Object.entries(d.exposure.by_underlying).map(([k, v]: any) => (
                  <tr key={k}><td className="l">{k}</td><td>{v.strategies}</td><td>{money(v.market_value, 0)}</td><td>{num(v.delta, 1)}</td><td>{money(v.dollar_delta, 0)}</td></tr>))}</tbody></table>
            </Card>
            <Card title="Exposure by expiration">
              <table className="t"><thead><tr><th className="l">Expiration</th><th>Net contracts</th><th>Δ</th><th>Θ</th><th>Vega</th></tr></thead>
                <tbody>{Object.entries(d.exposure.by_expiration).sort().map(([k, v]: any) => (
                  <tr key={k}><td className="l">{k}</td><td>{num(v.contracts, 0)}</td><td>{num(v.delta, 1)}</td><td>{num(v.theta, 2)}</td><td>{num(v.vega, 1)}</td></tr>))}</tbody></table>
            </Card>
            <Card title="Exposure by type">
              <table className="t"><tbody>
                <tr><td className="l txt">Net call contracts</td><td>{num(d.exposure.by_type.call, 0)}</td></tr>
                <tr><td className="l txt">Net put contracts</td><td>{num(d.exposure.by_type.put, 0)}</td></tr>
                <tr><td className="l txt">Net shares</td><td>{num(d.exposure.by_type.stock, 0)}</td></tr>
                <tr><td className="l txt">Dollar delta</td><td>{money(d.dollar_delta, 0)}</td></tr>
              </tbody></table>
            </Card>
          </div>
          {stress.data && (
            <Card title="Portfolio stress test (all underlyings move together; IV shift in points)">
              <table className="t"><thead><tr><th className="l">IV shift</th>{stress.data.moves.map((m: number) => <th key={m}>{pct(m, 0, true)}</th>)}</tr></thead>
                <tbody>{stress.data.rows.map((r: any) => (
                  <tr key={r.iv_shift}><td className="l">{num(r.iv_shift * 100, 0, true)} pts</td>
                    {r.cells.map((c: any) => <td key={c.move} style={heat(c.pnl, maxAbs)} title={pct(c.pct_equity, 2, true) + " of equity"}>{money(c.pnl, 0, true)}</td>)}</tr>))}</tbody></table>
              <div className="muted mt" style={{ fontSize: 11 }}>Instantaneous theoretical revaluation from current marks. Correlation is assumed perfect across underlyings in this table.</div>
            </Card>
          )}
        </>
      )}
      <Modal open={!!closeLeg} onClose={() => setCloseLeg(null)} title="Close leg">
        {closeLeg && <div className="col">
          <div>{closeLeg.side === "buy" ? "Sell to close" : "Buy to close"} {closeLeg.kind === "stock" ? "shares" : `${closeLeg.expiration} ${closeLeg.strike} ${closeLeg.option_type}`} at market (bid/ask per execution settings).</div>
          <label className="f">Quantity (max {closeLeg.quantity})<NumIn value={closeLeg.qty} min={1} max={closeLeg.quantity} onChange={(v) => setCloseLeg({ ...closeLeg, qty: v })} /></label>
          <div className="row"><button onClick={() => setCloseLeg(null)}>Cancel</button>
            <button className="primary" onClick={() => { const l = closeLeg; setCloseLeg(null); act(() => api.post(`/accounts/${accountId}/legs/${l.id}/close`, { quantity: l.qty })); }}>Close</button></div>
        </div>}
      </Modal>
      <Modal open={!!roll} onClose={() => setRoll(null)} title="Roll option leg">
        {roll && <RollForm roll={roll} setRoll={setRoll} onSubmit={() => { const r = roll; setRoll(null);
          act(() => api.post(`/accounts/${accountId}/legs/${r.id}/roll`, { expiration: r.newExp, strike: r.newStrike, acknowledge_unlimited: true })); }} />}
      </Modal>
    </div>
  );
}

function RollForm({ roll, setRoll, onSubmit }: any) {
  const exps = useAsync(() => api.get(`/market/expirations/${roll.symbol}`), [roll.symbol]);
  return (
    <div className="col">
      <div>Closes {roll.quantity} × {roll.expiration} {roll.strike} {roll.option_type} and opens the same side at a new expiration/strike, in the same strategy.</div>
      <div className="row">
        <label className="f">New expiration<select value={roll.newExp} onChange={(e) => setRoll({ ...roll, newExp: e.target.value })}>
          <option value="">Select…</option>{(exps.data?.data || []).filter((e: any) => e.date > roll.expiration).map((e: any) => <option key={e.date} value={e.date}>{e.date} ({e.dte}d)</option>)}</select></label>
        <label className="f">New strike<NumIn value={roll.newStrike} step={0.5} onChange={(v) => setRoll({ ...roll, newStrike: v })} /></label>
      </div>
      <div className="row"><button onClick={() => setRoll(null)}>Cancel</button><button className="primary" disabled={!roll.newExp} onClick={onSubmit}>Roll</button></div>
    </div>
  );
}
