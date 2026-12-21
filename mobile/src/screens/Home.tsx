import { Link, useNavigate } from "react-router-dom";
import { api } from "@shared/lib/api";
import { useApp, useAsync } from "@shared/lib/store";
import { Err, Loading, Stat, Warn, cls, money, num, pct } from "../ui";

export default function Home() {
  const { accountId, account, tick } = useApp();
  const nav = useNavigate();
  const pf = useAsync(() => api.get(`/accounts/${accountId}/portfolio`), [accountId, tick], !!accountId);
  const trades = useAsync(() => api.get(`/accounts/${accountId}/trades`), [accountId, tick], !!accountId);
  const d = pf.data;
  const a = d?.account;
  return (
    <div>
      <Err e={pf.error} />
      <Loading on={pf.loading && !d} text="Loading account… (a free server can take about a minute to wake up)" />
      {a && (
        <>
          <div className="card">
            <div className="row between">
              <span className="sec small">{account?.name} · {account?.kind === "simulation" ? `simulation ${account.clock_date}` : "paper account"}</span>
              <span className="muted tiny">valued {a.valuation_date}</span>
            </div>
            <div className="big mt">{money(a.equity, 0)}</div>
            <div className={"small " + cls(a.total_pnl)}>{money(a.total_pnl, 0, true)} ({pct(a.total_return, 2, true)}) since start</div>
            <div className="stats mt">
              <Stat k="Unrealized P&L" v={money(a.unrealized_pnl, 0, true)} tone={a.unrealized_pnl} />
              <Stat k="Realized P&L" v={money(a.realized_pnl, 0, true)} tone={a.realized_pnl} h="net of costs" />
              <Stat k="Cash" v={money(a.cash, 0)} />
              <Stat k="Buying power" v={money(a.buying_power, 0)} tone={a.buying_power < 0 ? -1 : undefined} />
              <Stat k="Collateral reserved" v={money(a.cash_reserved, 0)} h={`margin use ${pct(a.margin_utilization, 1)}`} />
              <Stat k="Max potential loss" v={a.max_potential_loss_unlimited ? <span className="unlimited">UNLIMITED</span> : money(a.max_potential_loss, 0)} />
            </div>
          </div>
          <div className="card">
            <h2>Portfolio Greeks</h2>
            <div className="stats three">
              <Stat k="Net delta" v={num(d.greeks.delta, 1)} h="share-equiv." />
              <Stat k="Theta /day" v={money(d.greeks.theta, 2, true)} tone={d.greeks.theta} />
              <Stat k="Vega /pt" v={num(d.greeks.vega, 1)} />
            </div>
          </div>
          <Warn items={d.warnings} />
          <div className="card">
            <div className="row between"><h2 style={{ margin: 0 }}>Open strategies</h2><Link to="/portfolio" className="small" style={{ color: "var(--accent)" }}>All →</Link></div>
            {!d.strategies.length && <div className="empty">No open positions. <Link to="/trade" style={{ color: "var(--accent)" }}>Build a trade</Link></div>}
            <div className="list">
              {d.strategies.slice(0, 6).map((s: any) => (
                <div key={s.id} className="item" onClick={() => nav("/portfolio")}>
                  <div>
                    <div className="t1">{s.name}</div>
                    <div className="t2">{s.underlying} {num(s.underlying_price, 2)} · {s.legs.length} leg{s.legs.length === 1 ? "" : "s"}
                      {s.legs.some((l: any) => l.flags?.length) ? " · ⚠ flags" : ""}</div>
                  </div>
                  <div className="r">
                    <div className={"mono " + cls(s.unrealized)}>{money(s.unrealized, 0, true)}</div>
                    <div className="t2">value {money(s.market_value, 0)}</div>
                  </div>
                </div>
              ))}
            </div>
          </div>
          <div className="card">
            <div className="row between"><h2 style={{ margin: 0 }}>Recent trades</h2><Link to="/history" className="small" style={{ color: "var(--accent)" }}>All →</Link></div>
            {trades.data && !trades.data.length && <div className="empty">No trades yet.</div>}
            <div className="list">
              {(trades.data || []).slice(0, 5).map((t: any) => (
                <div key={t.id} className="item">
                  <div>
                    <div className="t1">{t.action.toUpperCase()} {t.quantity} {t.kind === "stock" ? `${t.symbol} sh` : `${t.symbol} ${t.strike} ${t.option_type === "call" ? "C" : "P"} ${String(t.expiration).slice(5)}`}</div>
                    <div className="t2">{t.trade_date} · {t.strategy_name}</div>
                  </div>
                  <div className="r"><div className="mono">@ {num(t.price, 2)}</div><div className={"t2 " + cls(t.cash_flow)}>{money(t.cash_flow, 0, true)}</div></div>
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
