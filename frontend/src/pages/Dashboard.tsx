import { useNavigate } from "react-router-dom";
import { Card, ErrorBox, Loading, Warnings } from "../components/ui";
import { api } from "../lib/api";
import { useApp, useAsync } from "../lib/store";
import { cls, money, num } from "../lib/format";
import { AccountSummary } from "./Portfolio";

export default function Dashboard() {
  const { accountId, account, tick } = useApp();
  const nav = useNavigate();
  const pf = useAsync(() => api.get(`/accounts/${accountId}/portfolio`), [accountId, tick], !!accountId);
  const trades = useAsync(() => api.get(`/accounts/${accountId}/trades`), [accountId, tick], !!accountId);
  const sessions = useAsync(() => api.get("/sim/sessions"), [tick]);
  const d = pf.data;
  return (
    <div>
      <div className="page-head"><div><h1>Dashboard</h1><div className="sub">{account?.name}{d ? ` · valued ${d.account.valuation_date}` : ""}</div></div></div>
      <ErrorBox error={pf.error} />
      <Loading on={pf.loading && !d} />
      {d && (
        <>
          <Warnings items={d.warnings} />
          <Card className="mb"><AccountSummary a={d.account} greeks={d.greeks} /></Card>
          <div className="grid g3 mb">
            <Card title="Open positions" className="span2" right={<button className="small" onClick={() => nav("/portfolio")}>Manage →</button>}>
              {!d.strategies.length ? <div className="empty">No open positions. <a onClick={() => nav("/builder")} style={{ cursor: "pointer" }}>Build a strategy</a>.</div> : (
                <table className="t"><thead><tr><th className="l">Strategy</th><th className="l">Underlying</th><th>Legs</th><th>Value</th><th>Unrealized</th><th>Δ</th><th>Θ/day</th><th>Worst case</th></tr></thead>
                  <tbody>{d.strategies.map((s: any) => (
                    <tr key={s.id}><td className="l txt">{s.name}</td><td className="l">{s.underlying} {num(s.underlying_price, 2)}</td><td>{s.legs.length}</td>
                      <td>{money(s.market_value, 0)}</td><td className={cls(s.unrealized)}>{money(s.unrealized, 0, true)}</td>
                      <td>{num(s.greeks.delta, 1)}</td><td>{num(s.greeks.theta, 2)}</td>
                      <td>{s.unlimited_loss ? <span className="unlimited">UNLIMITED</span> : money(s.worst_case_from_now, 0)}</td></tr>))}</tbody></table>)}
            </Card>
            <Card title="Upcoming expirations (7 days)">
              {!d.upcoming_expirations.length ? <div className="muted">None.</div> : (
                <table className="t"><tbody>{d.upcoming_expirations.map((u: any) => (
                  <tr key={u.leg_id}><td className="l">{u.expiration}</td><td className="l txt">{u.side === "buy" ? "Long" : "Short"} {u.symbol} {u.strike} {u.option_type}</td>
                    <td>{u.dte}d</td><td>{u.itm ? <span className={"flag " + (u.side === "sell" ? "crit" : "")}>ITM</span> : <span className="muted">OTM</span>}</td></tr>))}</tbody></table>)}
            </Card>
          </div>
          <div className="grid g2">
            <Card title="Recent activity" right={<button className="small" onClick={() => nav("/history")}>All trades →</button>}>
              {!trades.data?.length ? <div className="muted">No trades yet.</div> : (
                <table className="t"><thead><tr><th className="l">Date</th><th className="l">Action</th><th className="l">Instrument</th><th>Qty</th><th>Price</th><th>Cash flow</th></tr></thead>
                  <tbody>{trades.data.slice(0, 10).map((t: any) => (
                    <tr key={t.id}><td className="l">{t.trade_date}</td><td className="l">{t.action}</td>
                      <td className="l txt">{t.symbol} {t.kind === "option" ? `${t.expiration} ${t.strike} ${t.option_type}` : "shares"}</td>
                      <td>{t.quantity}</td><td>{num(t.price)}</td><td className={cls(t.cash_flow)}>{money(t.cash_flow, 2, true)}</td></tr>))}</tbody></table>)}
            </Card>
            <Card title="Simulation sessions" right={<button className="small" onClick={() => nav("/simulator?tab=ff")}>Open simulator →</button>}>
              {!sessions.data?.length ? <div className="muted">No simulation sessions.</div> : (
                <table className="t"><thead><tr><th className="l">Session</th><th className="l">Regime</th><th>Progress</th><th className="l">Sim date</th></tr></thead>
                  <tbody>{sessions.data.map((s: any) => (
                    <tr key={s.id} style={{ cursor: "pointer" }} onClick={() => nav(`/simulator?tab=ff&session=${s.id}`)}>
                      <td className="l txt">{s.name}</td><td className="l">{s.regime}</td><td>{s.day_index}/{s.days}</td><td className="l">{s.date}</td></tr>))}</tbody></table>)}
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
