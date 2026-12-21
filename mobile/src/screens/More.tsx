import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, getToken, setToken } from "@shared/lib/api";
import { useApp, useAsync } from "@shared/lib/store";
import { Err, Loading, Seg, cls, money, num } from "../ui";

const TOOLS = [
  ["/scenario", "Scenario analysis", "Price × time × volatility what-ifs for the draft strategy"],
  ["/simulate?tab=mc", "Monte Carlo", "Distribution of outcomes for the draft strategy or the account"],
  ["/simulate?tab=ff", "Fast-forward sessions", "Move a simulated market day by day with your positions"],
  ["/compare", "Strategy comparison", "Rank strategies for a market view"],
  ["/backtest", "Backtesting", "Run rule templates on history (reconstructed prices)"],
  ["/risk", "Portfolio risk", "VaR / ES, stress tests, historical scenarios, limits"],
];
// Still desktop-only (complex editors that need a large screen).
const DESKTOP_ONLY = [
  ["Backtest rule builder, rule comparison, optimisation & walk-forward", "/backtest"],
  ["Custom market regimes (segments, shocks, Markov states, Heston)", "/simulator"],
  ["Risk limits editor, data providers, pricing & commission settings", "/settings"],
];

const goDesktop = (path = "/") => { try { localStorage.setItem("options-lab.ui", "desktop"); } catch { /* storage unavailable */ } window.location.href = path; };

export default function More() {
  return (
    <div>
      <div className="card list">
        <Link className="item" to="/history"><div><div className="t1">Trade history</div><div className="t2">Every fill with price source, costs and realized P&L</div></div><span className="r muted">›</span></Link>
        <Link className="item" to="/settings"><div><div className="t1">Settings</div><div className="t2">Option prices source, account rules</div></div><span className="r muted">›</span></Link>
      </div>
      <div className="card">
        <h2>Research & risk</h2>
        <div className="list">
          {TOOLS.map(([p, n, d]) => <Link key={p} className="item" to={p}><div><div className="t1">{n}</div><div className="t2">{d}</div></div><span className="r muted">›</span></Link>)}
        </div>
      </div>
      <div className="card">
        <h2>Desktop only</h2>
        <div className="small sec mb">Large editors that open the desktop page (best on a larger screen).</div>
        <div className="list">
          {DESKTOP_ONLY.map(([n, p]) => (
            <div key={p + n} className="item" onClick={() => goDesktop(p)}><div className="t1">{n}</div><span className="r muted">↗</span></div>
          ))}
        </div>
      </div>
      <div className="card list">
        {navigator.userAgent.includes("OptionsLabAndroid") && <a className="item" href="optionslab://settings" style={{ color: "inherit", textDecoration: "none" }}>
          <div><div className="t1">App settings</div><div className="t2">Server address used by the Android app</div></div><span className="r muted">›</span></a>}
        <div className="item" onClick={() => goDesktop("/")}><div className="t1">Open desktop version</div><span className="r muted">↗</span></div>
        {getToken() && <div className="item" onClick={() => { setToken(""); window.location.reload(); }}><div className="t1 neg">Sign out</div>
          <span className="r tiny muted">forgets the access token on this device</span></div>}
      </div>
      <div className="muted tiny" style={{ textAlign: "center" }}>Options Lab · virtual money only · not a brokerage. Install: browser menu → “Add to Home Screen”.</div>
    </div>
  );
}

export function History() {
  const { accountId } = useApp();
  const trades = useAsync(() => api.get(`/accounts/${accountId}/trades`), [accountId], !!accountId);
  const rows: any[] = trades.data || [];
  const realized = rows.reduce((s, t) => s + (t.realized_pnl || 0), 0);
  const costs = rows.reduce((s, t) => s + (t.commission || 0) + (t.fees || 0), 0);
  return (
    <div>
      <Err e={trades.error} />
      <Loading on={trades.loading && !trades.data} />
      {trades.data && (
        <div className="card">
          <div className="stats three">
            <div className="stat"><div className="k">Trades</div><div className="v">{rows.length}</div></div>
            <div className="stat"><div className="k">Realized P&L</div><div className={"v " + cls(realized)}>{money(realized, 0, true)}</div></div>
            <div className="stat"><div className="k">Commissions + fees</div><div className="v">{money(costs, 2)}</div></div>
          </div>
        </div>
      )}
      <div className="card">
        {trades.data && !rows.length && <div className="empty">No trades yet.</div>}
        <div className="list">
          {rows.map((t) => (
            <div key={t.id} className="item">
              <div>
                <div className="t1">{t.action.toUpperCase()} {t.quantity} {t.kind === "stock" ? `${t.symbol} sh` : `${t.symbol} ${t.strike} ${t.option_type === "call" ? "C" : "P"} ${t.expiration}`}</div>
                <div className="t2">{t.trade_date} · {t.strategy_name} · {t.price_source}{t.data_quality ? ` (${String(t.data_quality).replace(/_/g, " ")})` : ""}</div>
                {t.note && <div className="t2">{t.note}</div>}
              </div>
              <div className="r">
                <div className="mono">@ {num(t.price, 2)}</div>
                <div className={"t2 " + cls(t.cash_flow)}>{money(t.cash_flow, 2, true)}</div>
                {t.realized_pnl ? <div className={"t2 " + cls(t.realized_pnl)}>P&L {money(t.realized_pnl, 2, true)}</div> : null}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function SettingsScreen({ onSaved }: { onSaved: () => void }) {
  const { account, refreshAccounts } = useApp();
  const [s, setS] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const load = () => api.get("/settings").then((r) => setS(r.settings)).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);
  const flash = (m: string) => { setMsg(m); setTimeout(() => setMsg(null), 2000); };
  const saveSettings = async (next: any) => {
    try { setErr(null); const r = await api.put("/settings", next); setS(r.settings); flash("Saved."); onSaved(); }
    catch (e: any) { setErr(e.message); }
  };
  const patchAccount = async (k: string, v: any) => {
    if (!account) return;
    try { setErr(null); await api.patch(`/accounts/${account.id}`, { settings: { [k]: v } }); await refreshAccounts(); flash("Saved."); }
    catch (e: any) { setErr(e.message); }
  };
  const md = s?.market_data;
  const as = account?.settings || {};
  return (
    <div>
      <Err e={err} />
      {msg && <div className="alert ok">{msg}</div>}
      <Loading on={!s && !err} />
      {md && (
        <div className="card">
          <h2>Option prices</h2>
          <Seg value={md.options_source || "provider"} onChange={(v) => saveSettings({ ...s, market_data: { ...md, options_source: v } })}
            options={[{ value: "provider", label: "Download (Yahoo)" }, { value: "modelled", label: "Modelled" }]} />
          <div className="small sec mt">
            <b>Download</b>: real option quotes from the data provider. Use when the server runs on a home computer (Yahoo usually refuses option data to cloud servers).<br />
            <b>Modelled</b>: real share price, history and dividends; option prices computed from a volatility model and labelled MODELLED. No volume or open interest.
          </div>
          <div className="kv mt"><span className="sec">Primary data provider</span><span>{md.primary}</span></div>
          {md.primary === "simulated" && <div className="muted tiny">The primary provider is Simulated: its invented instruments have their own option model, so this switch has no effect until a real provider is primary.</div>}
        </div>
      )}
      {account && (
        <div className="card">
          <h2>Account rules · {account.name}</h2>
          <div className="col">
            <label className="f">Margin method
              <select value={as.margin_mode || "reg_t_strategy"} onChange={(e) => patchAccount("margin_mode", e.target.value)}>
                <option value="reg_t_strategy">Reg-T per strategy</option><option value="reg_t_pooled">Reg-T pooled by underlying</option>
                <option value="portfolio">Portfolio margin (approximation)</option></select></label>
            <label className="f">Short puts
              <select value={as.short_put_mode || "cash_secured"} onChange={(e) => patchAccount("short_put_mode", e.target.value)}>
                <option value="cash_secured">Cash-secured (strike × 100)</option><option value="reg_t">Reg-T naked margin</option></select></label>
            <label className="chk"><input type="checkbox" checked={!!as.allow_naked_calls} onChange={(e) => patchAccount("allow_naked_calls", e.target.checked)} />Allow naked short calls (unlimited loss)</label>
            <label className="chk"><input type="checkbox" checked={!!as.allow_constraint_override} onChange={(e) => patchAccount("allow_constraint_override", e.target.checked)} />Allow overriding account constraints per order</label>
          </div>
          <div className="muted tiny mt">Other settings (providers, pricing model, commissions, risk limits, simulated instruments) are in the desktop version.</div>
        </div>
      )}
    </div>
  );
}
