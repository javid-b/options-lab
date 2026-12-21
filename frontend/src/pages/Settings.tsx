import { useEffect, useState } from "react";
import { Card, ErrorBox, NumIn, PctIn, Seg, Tabs } from "../components/ui";
import { api } from "../lib/api";
import { useApp } from "../lib/store";
import { money, pct } from "../lib/format";

const KEYED = ["tradier", "massive", "alphavantage", "fmp"];

export default function Settings() {
  const { accounts, refreshAccounts, accountId, setAccountId } = useApp();
  const [tab, setTab] = useState("data");
  const [s, setS] = useState<any>(null);
  const [prov, setProv] = useState<any>(null);
  const [keyStore, setKeyStore] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [keys, setKeys] = useState<Record<string, string>>({});
  const load = () => api.get("/settings").then((r) => { setS(r.settings); setProv(r.providers); setKeyStore(r.key_storage); });
  useEffect(() => { load().catch((e) => setErr(e.message)); }, []);
  const save = async (patch?: any) => {
    try {
      setErr(null);
      const r = await api.put("/settings", patch ?? s);
      setS(r.settings); setMsg("Saved."); await load(); setTimeout(() => setMsg(null), 2000);
    } catch (e: any) { setErr(e.message); }
  };
  const saveKey = async (p: string) => {
    try { await api.put(`/settings/keys/${p}`, { key: keys[p] || "" }); setKeys({ ...keys, [p]: "" }); setMsg(`${p} key updated.`); load(); }
    catch (e: any) { setErr(e.message); }
  };
  if (!s) return <div><h1>Settings</h1><ErrorBox error={err} /></div>;
  const md = s.market_data, ex = s.execution, pr = s.pricing;
  const setMd = (k: string, v: any) => setS({ ...s, market_data: { ...md, [k]: v } });
  const setProvCfg = (p: string, k: string, v: any) => setS({ ...s, market_data: { ...md, providers: { ...md.providers, [p]: { ...(md.providers[p] || {}), [k]: v } } } });
  const setEx = (k: string, v: any) => setS({ ...s, execution: { ...ex, [k]: v } });
  return (
    <div>
      <div className="page-head"><div><h1>Settings</h1><div className="sub">All settings persist in the local database; API keys are stored separately ({keyStore === "os_keychain" ? "OS keychain" : "local file"}).</div></div></div>
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "data", label: "Data providers" }, { id: "pricing", label: "Pricing & execution" },
        { id: "accounts", label: "Accounts" }, { id: "synthetic", label: "Simulated instruments" }]} />
      <ErrorBox error={err} />
      {msg && <div className="alert ok">{msg}</div>}
      {tab === "data" && (
        <>
          <Card className="mb" title="Option prices">
            <Seg value={md.options_source || "provider"} onChange={(v) => save({ ...s, market_data: { ...md, options_source: v } })}
              options={[{ value: "provider", label: "Download from data provider (Yahoo)" },
                        { value: "modelled", label: "Modelled from live share price" }]} />
            <div className="muted mt" style={{ fontSize: 11 }}>
              <b>Download</b>: option chains (bid/ask, volume, open interest) come from the providers below. Use this when the app runs on a
              computer at home: Yahoo usually refuses option data to cloud servers.<br />
              <b>Modelled</b>: share price, history and dividends are still real, but option prices are computed: expirations follow the standard
              listing schedule, at-the-money volatility comes from the matching Cboe volatility index (^VIX, ^VXN, ^RVX, ^VXD) or recent realised
              volatility × {"1.10"}, plus a skew and term structure, priced as American options with a modelled bid/ask (half-spread 1.5% of mid + $0.01).
              Volume and open interest are not shown. Everything is labelled MODELLED. Not used for Simulated instruments, which have their own model.
            </div>
          </Card>
          <Card className="mb" title="Provider selection">
            <div className="row mb">
              <label className="f">Primary provider<select value={md.primary} onChange={(e) => setMd("primary", e.target.value)}>
                {prov.providers.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
              <label className="f">Fallback order (comma separated)<input style={{ width: 340 }} value={md.fallbacks.join(", ")}
                onChange={(e) => setMd("fallbacks", e.target.value.split(/[\s,]+/).filter(Boolean))} /></label>
              <button className="primary" style={{ alignSelf: "flex-end" }} onClick={() => save()}>Save</button>
              <button style={{ alignSelf: "flex-end" }} onClick={async () => { await api.post("/settings/cache/clear"); setMsg("Cache cleared."); }}>Clear market-data cache</button>
            </div>
            <div className="muted" style={{ fontSize: 11 }}>Requests try the primary provider, then fallbacks that support the request and have a key. The Simulated provider is never
              used as an automatic fallback for real symbols. If every provider fails, cached data is shown with a STALE label.</div>
            {keyStore !== "os_keychain" && <div className="alert warn mt">No OS keychain is available: API keys are stored in data/secrets.json (file permissions restricted to your user).
              Alternatively set environment variables OPTIONS_LAB_TRADIER_KEY, OPTIONS_LAB_MASSIVE_KEY, OPTIONS_LAB_ALPHAVANTAGE_KEY, OPTIONS_LAB_FMP_KEY.</div>}
          </Card>
          <Card title="Providers">
            <div className="scroll-x">
              <table className="t">
                <thead><tr><th className="l">Provider</th><th className="l">Data</th><th className="l">Capabilities</th><th className="l">Cost</th><th className="l">Key</th><th className="l">Options</th><th className="l">Rate limit</th></tr></thead>
                <tbody>{prov.providers.map((p: any) => (
                  <tr key={p.id}>
                    <td className="l txt"><b>{p.name}</b>{p.id === md.primary && <span className="flag" style={{ marginLeft: 6 }}>primary</span>}
                      <div className="muted" style={{ fontSize: 10, whiteSpace: "normal", maxWidth: 260 }}>{p.notes || p.error}</div></td>
                    <td className="l">{p.quality && <span className={"badge q-" + p.quality}>{p.quality.replace(/_/g, " ")}</span>}</td>
                    <td className="l txt" style={{ whiteSpace: "normal", maxWidth: 200 }}>{(p.capabilities || []).join(", ")}</td>
                    <td className="l txt" style={{ whiteSpace: "normal", maxWidth: 240 }}>{p.cost}</td>
                    <td className="l">{KEYED.includes(p.id) ? (
                      <div className="col">
                        <span className={p.key?.configured ? "pos" : "muted"}>{p.key?.configured ? `configured ••••${p.key.last4} (${p.key.source})` : "not configured"}</span>
                        <div className="row" style={{ gap: 4 }}><input type="password" placeholder="API key / token" value={keys[p.id] || ""} onChange={(e) => setKeys({ ...keys, [p.id]: e.target.value })} style={{ width: 150 }} />
                          <button className="small" onClick={() => saveKey(p.id)}>{keys[p.id] ? "Save" : "Remove"}</button></div>
                      </div>) : <span className="muted">none needed</span>}</td>
                    <td className="l">
                      {p.id === "tradier" && <select value={md.providers.tradier?.environment || "sandbox"} onChange={(e) => setProvCfg("tradier", "environment", e.target.value)}>
                        <option value="sandbox">Sandbox (delayed)</option><option value="production">Production (real-time, brokerage acct)</option></select>}
                      {p.id === "massive" && <select value={md.providers.massive?.plan || "basic"} onChange={(e) => setProvCfg("massive", "plan", e.target.value)}>
                        {["basic", "starter", "developer", "advanced"].map((x) => <option key={x} value={x}>{x}</option>)}</select>}
                      {p.id === "alphavantage" && <label className="chk"><input type="checkbox" checked={!!md.providers.alphavantage?.premium} onChange={(e) => setProvCfg("alphavantage", "premium", e.target.checked)} />Premium plan</label>}
                    </td>
                    <td className="l txt muted">{p.rate_limit ? `${p.rate_limit.per_minute}/min${p.rate_limit.per_day ? `, ${p.rate_limit.used_today}/${p.rate_limit.per_day} today` : ""}` : ""}</td>
                  </tr>))}</tbody>
              </table>
            </div>
            <div className="row mt"><button className="primary" onClick={() => save()}>Save provider options</button></div>
          </Card>
        </>
      )}
      {tab === "pricing" && (
        <div className="grid g2">
          <Card title="Pricing assumptions">
            <div className="col">
              <label className="f">Risk-free rate (set to the current 3-month T-bill yield)<PctIn value={pr.risk_free_rate} step={0.05} onChange={(v) => setS({ ...s, pricing: { ...pr, risk_free_rate: v ?? 0 } })} /></label>
              <label className="f">Pricing model
                <Seg value={pr.model} onChange={(m) => setS({ ...s, pricing: { ...pr, model: m } })} options={[{ value: "baw", label: "American – BAW (default)" },
                  { value: "binomial", label: "American – binomial (slow)" }, { value: "bsm", label: "European – BSM" }]} /></label>
              <div className="muted" style={{ fontSize: 11 }}>US equity/ETF options are American style. BAW is validated against a 2,000-step binomial tree and QuantLib reference values.</div>
              <h3 className="mt">Dividend yield overrides (decimal, e.g. 0.013)</h3>
              <input placeholder="SPY=0.012, AAPL=0.004" defaultValue={Object.entries(md.dividend_overrides || {}).map(([k, v]) => `${k}=${v}`).join(", ")}
                onBlur={(e) => { const o: any = {}; e.target.value.split(",").forEach((p) => { const [k, v] = p.split("=").map((x) => x.trim()); if (k && v) o[k.toUpperCase()] = Number(v); }); setMd("dividend_overrides", o); }} />
            </div>
          </Card>
          <Card title="Execution & costs">
            <div className="col">
              <label className="f">Fill model<Seg value={ex.fill_model} onChange={(v) => setEx("fill_model", v)} options={[{ value: "natural", label: "Natural: buy at ask, sell at bid" }, { value: "mid_slippage", label: "Mid + slippage" }]} /></label>
              <div className="row">
                <label className="f">Slippage (% of half-spread, mid model)<PctIn value={ex.slippage_pct_of_half_spread} onChange={(v) => setEx("slippage_pct_of_half_spread", v ?? 0)} /></label>
                <label className="f">Extra slippage (ticks)<NumIn value={ex.extra_slippage_ticks} onChange={(v) => setEx("extra_slippage_ticks", v ?? 0)} width={70} /></label>
                <label className="f">Tick size<NumIn value={ex.tick_size} step={0.01} onChange={(v) => setEx("tick_size", v ?? 0.01)} width={70} /></label>
              </div>
              <div className="row">
                <label className="f">Commission / contract $<NumIn value={ex.commission_per_contract} step={0.05} onChange={(v) => setEx("commission_per_contract", v ?? 0)} width={80} /></label>
                <label className="f">Regulatory fees / contract $<NumIn value={ex.regulatory_fee_per_contract} step={0.01} onChange={(v) => setEx("regulatory_fee_per_contract", v ?? 0)} width={80} /></label>
                <label className="f">Per order $<NumIn value={ex.commission_per_order} step={0.5} onChange={(v) => setEx("commission_per_order", v ?? 0)} width={80} /></label>
                <label className="f">Per share $<NumIn value={ex.commission_per_share} step={0.001} onChange={(v) => setEx("commission_per_share", v ?? 0)} width={80} /></label>
              </div>
              <label className="f">Modelled spread when no quote (% of theoretical)<PctIn value={ex.modeled_spread_pct} step={0.5} onChange={(v) => setEx("modeled_spread_pct", v ?? 0.03)} /></label>
              <label className="f">ITM long options at expiration<Seg value={ex.exercise_policy} onChange={(v) => setEx("exercise_policy", v)} options={[{ value: "exercise", label: "Exercise (deliver shares)" }, { value: "close_at_intrinsic", label: "Close at intrinsic" }]} /></label>
              <div className="muted" style={{ fontSize: 11 }}>Short ITM options are always assigned at expiration (OCC exercise-by-exception, ≥ $0.01 ITM).</div>
              <label className="f">Early assignment in simulations<Seg value={ex.early_assignment || "rational"} onChange={(v) => setEx("early_assignment", v)} options={[{ value: "rational", label: "Rational (dividends, deep ITM puts)" }, { value: "off", label: "Off" }]} /></label>
              <label className="chk"><input type="checkbox" checked={!!ex.early_exercise_longs} onChange={(e) => setEx("early_exercise_longs", e.target.checked)} />Also exercise my own long options early when rational</label>
              <div className="muted" style={{ fontSize: 11 }}>Rational: an ITM call is exercised on the last day before ex-dividend if the dividend exceeds its time value; an ITM put when its value falls to intrinsic. Paper accounts show these as risk flags.</div>
            </div>
          </Card>
          <div className="span2 row"><button className="primary" onClick={() => save()}>Save pricing & execution</button></div>
        </div>
      )}
      {tab === "accounts" && <AccountsTab accounts={accounts} refresh={refreshAccounts} setAccountId={setAccountId} accountId={accountId} defaults={s.account_defaults}
        saveDefaults={(d: any) => save({ ...s, account_defaults: d })} />}
      {tab === "synthetic" && <SyntheticTab s={s} save={save} />}
    </div>
  );
}

function AccountsTab({ accounts, refresh, setAccountId, accountId, defaults, saveDefaults }: any) {
  const [name, setName] = useState("New paper account");
  const [cap, setCap] = useState<number | null>(defaults.starting_capital);
  const [err, setErr] = useState<string | null>(null);
  const act = async (fn: () => Promise<any>) => { try { setErr(null); await fn(); await refresh(); } catch (e: any) { setErr(e.message); } };
  const patch = (a: any, k: string, v: any) => act(() => api.patch(`/accounts/${a.id}`, { settings: { [k]: v } }));
  return (
    <>
      <ErrorBox error={err} />
      <Card className="mb" title="Accounts">
        <table className="t">
          <thead><tr><th className="l">Name</th><th className="l">Type</th><th>Starting capital</th><th>Cash</th><th className="l">Naked calls</th><th className="l">Short puts</th><th className="l">Margin method</th><th className="l">Constraint override</th><th /></tr></thead>
          <tbody>{accounts.map((a: any) => (
            <tr key={a.id}>
              <td className="l txt">{a.name}{a.id === accountId && <span className="flag" style={{ marginLeft: 6 }}>active</span>}</td>
              <td className="l">{a.kind}</td><td>{money(a.starting_capital, 0)}</td><td>{money(a.cash, 0)}</td>
              <td className="l"><label className="chk"><input type="checkbox" checked={!!a.settings.allow_naked_calls} onChange={(e) => patch(a, "allow_naked_calls", e.target.checked)} />allow</label></td>
              <td className="l"><select value={a.settings.short_put_mode} onChange={(e) => patch(a, "short_put_mode", e.target.value)}>
                <option value="cash_secured">Cash-secured (strike × 100)</option><option value="reg_t">Reg-T naked margin</option></select></td>
              <td className="l"><select value={a.settings.margin_mode || "reg_t_strategy"} onChange={(e) => patch(a, "margin_mode", e.target.value)}>
                <option value="reg_t_strategy">Reg-T per strategy</option><option value="reg_t_pooled">Reg-T pooled</option><option value="portfolio">Portfolio margin (approx.)</option></select></td>
              <td className="l"><label className="chk"><input type="checkbox" checked={!!a.settings.allow_constraint_override} onChange={(e) => patch(a, "allow_constraint_override", e.target.checked)} />allow</label></td>
              <td className="row" style={{ justifyContent: "flex-end", gap: 4 }}>
                <button className="small" onClick={() => setAccountId(a.id)}>Use</button>
                {a.kind === "paper" && <button className="small danger" onClick={() => {
                  const c = prompt("Reset account: deletes all positions, trades and journal. New starting capital:", String(a.starting_capital));
                  if (c) act(() => api.post(`/accounts/${a.id}/reset`, { starting_capital: Number(c) }));
                }}>Reset</button>}
                <button className="small danger" onClick={() => confirm(`Archive ${a.name}?`) && act(() => api.del(`/accounts/${a.id}`))}>Archive</button>
              </td>
            </tr>))}</tbody>
        </table>
        <div className="muted mt" style={{ fontSize: 11 }}>Unlimited-loss positions always need an explicit acknowledgement. The constraint override lets an order bypass buying-power /
          naked-call checks only after a second confirmation in the order ticket; such trades are marked in the history.</div>
      </Card>
      <Card title="Create paper account">
        <div className="row">
          <label className="f">Name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label className="f">Starting capital $<NumIn value={cap} onChange={setCap} width={120} /></label>
          <button className="primary" style={{ alignSelf: "flex-end" }} onClick={() => act(async () => { const r = await api.post("/accounts", { name, starting_capital: cap }); setAccountId(r.id); })}>Create</button>
          <span style={{ flex: 1 }} />
          <label className="f">Default starting capital<NumIn value={defaults.starting_capital} width={120} onChange={(v) => saveDefaults({ ...defaults, starting_capital: v ?? 100000 })} /></label>
        </div>
      </Card>
    </>
  );
}

function SyntheticTab({ s, save }: any) {
  const [inst, setInst] = useState<Record<string, any>>(s.synthetic_instruments || {});
  const [sym, setSym] = useState("");
  const set = (k: string, f: string, v: any) => setInst({ ...inst, [k]: { ...inst[k], [f]: v } });
  return (
    <Card title="Synthetic instruments (Simulated provider)">
      <div className="alert info">Used only when the primary provider is "Simulated (offline)". These are invented instruments — their spot, volatility and skew are your
        assumptions, every quote is labelled SIMULATED, and volume / open interest are not generated.</div>
      <table className="t">
        <thead><tr><th className="l">Symbol</th><th className="l">Name</th><th>Spot</th><th>ATM IV</th><th>Skew</th><th>Dividend yield</th><th /></tr></thead>
        <tbody>{Object.entries(inst).map(([k, v]: any) => (
          <tr key={k}><td className="l">{k}</td><td className="l"><input value={v.name || ""} onChange={(e) => set(k, "name", e.target.value)} /></td>
            <td><NumIn value={v.spot} step={0.01} onChange={(x) => set(k, "spot", x)} /></td>
            <td><PctIn value={v.iv} onChange={(x) => set(k, "iv", x)} /></td>
            <td><NumIn value={v.skew} step={0.01} onChange={(x) => set(k, "skew", x ?? 0)} width={70} /></td>
            <td><PctIn value={v.div_yield} step={0.1} onChange={(x) => set(k, "div_yield", x ?? 0)} /></td>
            <td>{k !== "DEMO" && <button className="small danger" onClick={() => { const n = { ...inst }; delete n[k]; setInst(n); }}>✕</button>}</td></tr>))}</tbody>
      </table>
      <div className="row mt">
        <input placeholder="New symbol" value={sym} onChange={(e) => setSym(e.target.value.toUpperCase())} />
        <button disabled={!sym || !!inst[sym]} onClick={() => { setInst({ ...inst, [sym]: { name: `${sym} (simulated)`, spot: 100, iv: 0.25, skew: 0.1, div_yield: 0 } }); setSym(""); }}>Add</button>
        <span style={{ flex: 1 }} />
        <button className="primary" onClick={() => save({ ...s, synthetic_instruments: inst })}>Save instruments</button>
      </div>
      <div className="muted mt" style={{ fontSize: 11 }}>Current risk-free rate {pct(s.pricing.risk_free_rate, 2)}. Skew: IV rises by roughly skew × IV for each unit of log-moneyness / √T below spot.</div>
    </Card>
  );
}
