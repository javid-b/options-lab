import { useMemo, useState } from "react";
import { Card, ErrorBox, Modal, NumIn, Tabs } from "../components/ui";
import { api } from "../lib/api";
import { useApp, useAsync } from "../lib/store";
import { cls, money, num } from "../lib/format";

export default function TradeHistory() {
  const { accountId, account } = useApp();
  const [tab, setTab] = useState("trades");
  const trades = useAsync(() => api.get(`/accounts/${accountId}/trades`), [accountId], !!accountId);
  const journal = useAsync(() => api.get(`/accounts/${accountId}/journal`), [accountId], !!accountId);
  const [filter, setFilter] = useState("");
  const [action, setAction] = useState("");
  const [edit, setEdit] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const rows = useMemo(() => (trades.data || []).filter((t: any) =>
    (!filter || (t.symbol + " " + (t.strategy_name || "")).toUpperCase().includes(filter.toUpperCase())) && (!action || t.action === action)), [trades.data, filter, action]);
  const tot = rows.reduce((a: any, t: any) => ({ comm: a.comm + t.commission + t.fees, slip: a.slip + t.slippage_cost, real: a.real + t.realized_pnl }), { comm: 0, slip: 0, real: 0 });
  const saveJ = async () => {
    try {
      const body = { ...edit };
      if (edit.id) await api.put(`/journal/${edit.id}`, body); else await api.post(`/accounts/${accountId}/journal`, body);
      setEdit(null); journal.reload();
    } catch (e: any) { setErr(e.message); }
  };
  return (
    <div>
      <div className="page-head"><div><h1>Trade History & Journal</h1><div className="sub">{account?.name}</div></div></div>
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "trades", label: "Trades" }, { id: "journal", label: "Trade journal" }]} />
      <ErrorBox error={trades.error || journal.error || err} />
      {tab === "trades" ? (
        <Card>
          <div className="row mb">
            <input placeholder="Filter by symbol or strategy" value={filter} onChange={(e) => setFilter(e.target.value)} />
            <select value={action} onChange={(e) => setAction(e.target.value)}>
              <option value="">All actions</option>{["BTO", "STO", "BTC", "STC", "BUY", "SELL", "EXERCISE", "ASSIGN", "EXPIRE"].map((a) => <option key={a}>{a}</option>)}
            </select>
            <span className="sec">{rows.length} trades · commissions & fees {money(tot.comm)} · slippage vs mid {money(tot.slip)} · realized {money(tot.real, 2, true)}</span>
          </div>
          <div className="scroll">
            <table className="t">
              <thead><tr><th className="l">Date</th><th className="l">Strategy</th><th className="l">Action</th><th className="l">Instrument</th><th>Qty</th><th>Price</th>
                <th>Comm.</th><th>Fees</th><th>Slippage</th><th>Cash flow</th><th>Realized</th><th className="l">Price source</th><th className="l">Data</th><th className="l">Note</th></tr></thead>
              <tbody>{rows.map((t: any) => (
                <tr key={t.id}><td className="l">{t.trade_date}</td><td className="l txt">{t.strategy_name}</td><td className="l">{t.action}</td>
                  <td className="l txt">{t.symbol} {t.kind === "option" ? `${t.expiration} ${t.strike} ${t.option_type}` : "shares"}</td>
                  <td>{t.quantity}</td><td>{num(t.price)}</td><td>{money(t.commission)}</td><td>{money(t.fees)}</td><td>{money(t.slippage_cost)}</td>
                  <td className={cls(t.cash_flow)}>{money(t.cash_flow, 2, true)}</td><td className={cls(t.realized_pnl)}>{money(t.realized_pnl, 2, true)}</td>
                  <td className="l txt muted">{t.price_source}</td><td className="l"><span className={"badge q-" + t.data_quality}>{t.data_quality}</span></td>
                  <td className="l txt muted">{t.note}</td></tr>))}</tbody>
            </table>
            {!rows.length && <div className="empty">No trades.</div>}
          </div>
        </Card>
      ) : (
        <Card right={<button className="primary small" onClick={() => setEdit({ reason: "", market_expectation: "", expected_holding_period: "", expected_profit: null, max_acceptable_loss: null, actual_result: "", lessons: "" })}>New entry</button>}>
          {!journal.data?.length && <div className="empty">No journal entries. Add one when submitting a trade or here.</div>}
          {(journal.data || []).map((j: any) => (
            <div key={j.id} className="card mb" style={{ background: "var(--surface-2)" }}>
              <div className="row mb"><b>{j.strategy_name || "General note"}</b><span className="muted">{j.created_at?.slice(0, 10)}</span><span style={{ flex: 1 }} />
                <button className="small" onClick={() => setEdit({ ...j })}>Edit</button></div>
              <div className="grid g3">
                <div><h3>Reason</h3>{j.reason || <span className="muted">—</span>}</div>
                <div><h3>Market expectation</h3>{j.market_expectation || <span className="muted">—</span>}</div>
                <div><h3>Plan</h3>Holding: {j.expected_holding_period || "—"} · Expected profit {money(j.expected_profit, 0)} · Max acceptable loss {money(j.max_acceptable_loss, 0)}</div>
                <div><h3>Actual result</h3>{j.actual_result || <span className="muted">—</span>}</div>
                <div className="span2"><h3>Lessons learned</h3>{j.lessons || <span className="muted">—</span>}</div>
              </div>
            </div>
          ))}
        </Card>
      )}
      <Modal open={!!edit} onClose={() => setEdit(null)} title={edit?.id ? "Edit journal entry" : "New journal entry"}>
        {edit && <div className="grid g2">
          {[["reason", "Reason for entering"], ["market_expectation", "Market expectation"], ["actual_result", "Actual result"], ["lessons", "Lessons learned"]].map(([k, l]) => (
            <label key={k} className="f">{l}<textarea rows={3} value={edit[k] || ""} onChange={(e) => setEdit({ ...edit, [k]: e.target.value })} /></label>))}
          <label className="f">Expected holding period<input value={edit.expected_holding_period || ""} onChange={(e) => setEdit({ ...edit, expected_holding_period: e.target.value })} /></label>
          <div className="row">
            <label className="f">Expected profit $<NumIn value={edit.expected_profit} onChange={(v) => setEdit({ ...edit, expected_profit: v })} width={110} /></label>
            <label className="f">Max acceptable loss $<NumIn value={edit.max_acceptable_loss} onChange={(v) => setEdit({ ...edit, max_acceptable_loss: v })} width={110} /></label>
          </div>
          <div className="row span2" style={{ justifyContent: "flex-end" }}><button onClick={() => setEdit(null)}>Cancel</button><button className="primary" onClick={saveJ}>Save</button></div>
        </div>}
      </Modal>
    </div>
  );
}
