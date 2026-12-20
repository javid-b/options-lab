import { useEffect, useMemo, useState } from "react";
import { Card, ErrorBox, Loading, NumIn, PctIn, Seg, Stat, Tabs, Warnings } from "../components/ui";
import { heat, Histogram, MultiLine, SERIES } from "../components/charts";
import { api } from "../lib/api";
import { useAsync } from "../lib/store";
import { cls, money, num, pct } from "../lib/format";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function load<T>(k: string, d: T): T { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch { return d; } }
function save(k: string, v: any) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* ignore */ } }

const DEFAULT_DATA = { start: "2018-01-01", end: "2024-12-31", capital: 100000, model: "baw", skew: 0.10, spread_pct: 0.04,
  min_spread: 0.05, div_yield: null as number | null, cash_interest: true,
  iv: { method: "realized", window: 20, multiplier: 1.1, index_symbol: "^VIX", constant: 0.2 },
  rate: { method: "constant", value: 0.04, symbol: "^IRX" } };

export default function Backtesting() {
  const [tab, setTab] = useState("build");
  const templates = useAsync(() => api.get("/backtest/templates"), []);
  const [rule, setRuleS] = useState<any>(load("ol.bt.rule", null));
  const [data, setDataS] = useState<any>(load("ol.bt.data", DEFAULT_DATA));
  const setRule = (r: any) => { setRuleS(r); save("ol.bt.rule", r); };
  const setData = (d: any) => { setDataS(d); save("ol.bt.data", d); };
  useEffect(() => { if (!rule && templates.data) setRule(templates.data[0]); }, [templates.data]); // eslint-disable-line
  return (
    <div>
      <div className="page-head"><div><h1>Strategy Backtesting</h1>
        <div className="sub">Define systematic rules and test them on historical data with reconstructed option prices.</div></div></div>
      <div className="alert warn">Option prices in backtests are <b>RECONSTRUCTED</b>: historical underlying closes + pricing model + an implied-volatility
        proxy + modelled bid/ask. They are not actual historical option quotes. Decisions and fills occur at daily closes.</div>
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "build", label: "Rule builder & run" }, { id: "compare", label: "Compare rules" },
        { id: "optimize", label: "Optimise & validate" }, { id: "saved", label: "Saved runs" }]} />
      {tab === "build" && rule && <BuildRun rule={rule} setRule={setRule} data={data} setData={setData} templates={templates.data || []} />}
      {tab === "compare" && <CompareRules data={data} setData={setData} templates={templates.data || []} />}
      {tab === "optimize" && rule && <Optimize rule={rule} data={data} setData={setData} />}
      {tab === "saved" && <Saved />}
    </div>
  );
}

// ---------------------------------------------------------------- data panel
function DataPanel({ data, setData }: { data: any; setData: (d: any) => void }) {
  const periods = useAsync(() => api.get("/backtest/periods"), []);
  const set = (k: string, v: any) => setData({ ...data, [k]: v });
  return (
    <div className="col">
      <div className="row">
        <label className="f">Period preset<select value="" onChange={(e) => { const p = periods.data?.find((x: any) => x.id === e.target.value); if (p) setData({ ...data, start: p.start, end: p.end }); }}>
          <option value="">Choose…</option>{(periods.data || []).map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
        <label className="f">Start<input type="date" value={data.start} onChange={(e) => set("start", e.target.value)} /></label>
        <label className="f">End<input type="date" value={data.end} onChange={(e) => set("end", e.target.value)} /></label>
        <label className="f">Capital $<NumIn value={data.capital} onChange={(v) => set("capital", v ?? 100000)} width={110} /></label>
        <label className="f">Pricing model<Seg value={data.model} onChange={(v) => set("model", v)} options={[{ value: "baw", label: "American (BAW)" }, { value: "bsm", label: "BSM (fast)" }]} /></label>
      </div>
      <div className="row">
        <label className="f">IV proxy<select value={data.iv.method} onChange={(e) => set("iv", { ...data.iv, method: e.target.value })}>
          <option value="realized">Realised volatility × premium</option><option value="index">Volatility index (e.g. ^VIX)</option><option value="constant">Constant</option></select></label>
        {data.iv.method === "realized" && <label className="f">Window (days)<NumIn value={data.iv.window} onChange={(v) => set("iv", { ...data.iv, window: v ?? 20 })} width={70} /></label>}
        {data.iv.method === "index" && <label className="f">Index symbol<input value={data.iv.index_symbol} onChange={(e) => set("iv", { ...data.iv, index_symbol: e.target.value.toUpperCase() })} style={{ width: 90 }} /></label>}
        {data.iv.method === "constant" ? <label className="f">Constant IV<PctIn value={data.iv.constant} onChange={(v) => set("iv", { ...data.iv, constant: v ?? 0.2 })} /></label>
          : <label className="f">Multiplier<NumIn value={data.iv.multiplier} step={0.05} onChange={(v) => set("iv", { ...data.iv, multiplier: v ?? 1 })} width={70} /></label>}
        <label className="f">Put skew<NumIn value={data.skew} step={0.02} onChange={(v) => set("skew", v ?? 0)} width={70} /></label>
        <label className="f">Rate<select value={data.rate.method} onChange={(e) => set("rate", { ...data.rate, method: e.target.value })}>
          <option value="constant">Constant</option><option value="series">Historical series (^IRX 13-week T-bill)</option></select></label>
        {data.rate.method === "constant" ? <label className="f">Rate<PctIn value={data.rate.value} step={0.25} onChange={(v) => set("rate", { ...data.rate, value: v ?? 0 })} /></label>
          : <label className="f">Symbol<input value={data.rate.symbol} onChange={(e) => set("rate", { ...data.rate, symbol: e.target.value.toUpperCase() })} style={{ width: 80 }} /></label>}
        <label className="f">Full bid/ask spread<PctIn value={data.spread_pct} step={0.5} onChange={(v) => set("spread_pct", v ?? 0)} /></label>
        <label className="f">Min spread $<NumIn value={data.min_spread} step={0.01} onChange={(v) => set("min_spread", v ?? 0)} width={70} /></label>
        <label className="f">Dividend yield<PctIn value={data.div_yield} step={0.1} onChange={(v) => set("div_yield", v)} /></label>
        <label className="chk" style={{ alignSelf: "flex-end" }}><input type="checkbox" checked={data.cash_interest} onChange={(e) => set("cash_interest", e.target.checked)} />Cash earns risk-free rate</label>
      </div>
      <div className="muted" style={{ fontSize: 11 }}>Blank dividend yield = provider's current trailing yield, applied to the whole period (an approximation).
        Commissions and fees come from Settings → Pricing & execution. ^VIX suits SPY; ^VXN suits QQQ.</div>
    </div>
  );
}

// --------------------------------------------------------------- rule editor
function RuleEditor({ rule, setRule, templates }: { rule: any; setRule: (r: any) => void; templates: any[] }) {
  const saved = useAsync(() => api.get("/backtest/rules"), []);
  const [msg, setMsg] = useState<string | null>(null);
  const set = (path: string[], v: any) => {
    const r = JSON.parse(JSON.stringify(rule));
    let o = r;
    path.slice(0, -1).forEach((k) => { o[k] = o[k] ?? {}; o = o[k]; });
    o[path[path.length - 1]] = v;
    setRule(r);
  };
  const setLeg = (i: number, patch: any) => setRule({ ...rule, legs: rule.legs.map((l: any, j: number) => j === i ? { ...l, ...patch } : l) });
  const setSel = (i: number, sel: any) => setLeg(i, { select: sel });
  const e = rule.entry, x = rule.exit, sz = rule.sizing;
  return (
    <div className="col">
      <div className="row">
        <label className="f">Load template<select value="" onChange={(ev) => { const t = templates.find((t: any) => t.id === ev.target.value); if (t) setRule({ ...t, symbol: rule.symbol }); }}>
          <option value="">Choose…</option>{templates.map((t: any) => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label>
        <label className="f">Load saved rule<select value="" onChange={(ev) => { const r = saved.data?.find((r: any) => String(r.id) === ev.target.value); if (r) setRule({ ...r.rule, _id: r.id }); }}>
          <option value="">Choose…</option>{(saved.data || []).map((r: any) => <option key={r.id} value={r.id}>{r.name} ({r.rule.symbol})</option>)}</select></label>
        <label className="f">Name<input value={rule.name} style={{ width: 340 }} onChange={(ev) => set(["name"], ev.target.value)} /></label>
        <label className="f">Underlying<input value={rule.symbol} style={{ width: 90 }} onChange={(ev) => set(["symbol"], ev.target.value.toUpperCase())} /></label>
        <button style={{ alignSelf: "flex-end" }} onClick={async () => {
          const r = await api.post("/backtest/rules", { id: rule._id, name: rule.name, rule }); setRule({ ...rule, _id: r.id }); setMsg("Rule saved."); saved.reload(); setTimeout(() => setMsg(null), 2000);
        }}>{rule._id ? "Update saved rule" : "Save rule"}</button>
        {rule._id && <button style={{ alignSelf: "flex-end" }} onClick={async () => { const r = await api.post("/backtest/rules", { name: rule.name + " (copy)", rule }); setRule({ ...rule, _id: r.id, name: rule.name + " (copy)" }); saved.reload(); }}>Save as new</button>}
        {msg && <span className="pos" style={{ alignSelf: "flex-end" }}>{msg}</span>}
      </div>
      <h3 className="mt">Legs</h3>
      <table className="t">
        <thead><tr><th className="l">#</th><th className="l">Type</th><th className="l">Side</th><th>Ratio</th><th className="l">Strike selection</th><th className="l">Parameters</th><th /></tr></thead>
        <tbody>{rule.legs.map((l: any, i: number) => (
          <tr key={i}><td className="l">{i + 1}</td>
            <td className="l"><select value={l.option_type} onChange={(ev) => setLeg(i, { option_type: ev.target.value })}><option value="call">Call</option><option value="put">Put</option></select></td>
            <td className="l"><select value={l.side} onChange={(ev) => setLeg(i, { side: ev.target.value })}><option value="buy">Buy</option><option value="sell">Sell</option></select></td>
            <td><NumIn value={l.ratio} min={1} onChange={(v) => setLeg(i, { ratio: Math.max(1, v || 1) })} width={60} /></td>
            <td className="l"><select value={l.select.method} onChange={(ev) => {
              const m = ev.target.value;
              setSel(i, m === "delta" ? { method: m, target: 0.25, min: 0.2, max: 0.3 } : m === "pct_otm" ? { method: m, value: 0.05 } : m === "offset" ? { method: m, from: 0, width: 5 } : { method: "atm" });
            }}><option value="delta">By delta</option><option value="pct_otm">% out of the money</option><option value="atm">At the money</option>
              {i > 0 && <option value="offset">$ offset from another leg</option>}</select></td>
            <td className="l"><div className="row" style={{ gap: 6 }}>
              {l.select.method === "delta" && <>|Δ| target <NumIn value={l.select.target} step={0.01} onChange={(v) => setSel(i, { ...l.select, target: v })} width={65} />
                min <NumIn value={l.select.min} step={0.01} onChange={(v) => setSel(i, { ...l.select, min: v })} width={65} />
                max <NumIn value={l.select.max} step={0.01} onChange={(v) => setSel(i, { ...l.select, max: v })} width={65} /></>}
              {l.select.method === "pct_otm" && <PctIn value={l.select.value} onChange={(v) => setSel(i, { ...l.select, value: v ?? 0 })} />}
              {l.select.method === "offset" && <>from leg <select value={l.select.from} onChange={(ev) => setSel(i, { ...l.select, from: Number(ev.target.value) })}>
                {rule.legs.slice(0, i).map((_: any, j: number) => <option key={j} value={j}>{j + 1}</option>)}</select>
                $ further OTM <NumIn value={l.select.width} step={1} onChange={(v) => setSel(i, { ...l.select, width: v })} width={65} /></>}
            </div></td>
            <td><button className="small danger" disabled={rule.legs.length < 2} onClick={() => setRule({ ...rule, legs: rule.legs.filter((_: any, j: number) => j !== i) })}>✕</button></td></tr>))}</tbody>
      </table>
      <div className="row"><button className="small" onClick={() => setRule({ ...rule, legs: [...rule.legs, { option_type: "put", side: "buy", ratio: 1, select: { method: "atm" } }] })}>+ Leg</button>
        <label className="chk"><input type="checkbox" checked={!!rule.hold_shares} onChange={(ev) => set(["hold_shares"], ev.target.checked)} />Hold 100 shares per contract (covered call / protective put)</label></div>
      <div className="grid g4 mt">
        <div className="col"><h3>Expiration</h3>
          <div className="row">
            <label className="f">Target DTE<NumIn value={rule.dte.target} onChange={(v) => set(["dte", "target"], v ?? 30)} width={65} /></label>
            <label className="f">Min<NumIn value={rule.dte.min} onChange={(v) => set(["dte", "min"], v ?? 1)} width={60} /></label>
            <label className="f">Max<NumIn value={rule.dte.max} onChange={(v) => set(["dte", "max"], v ?? 60)} width={60} /></label>
          </div>
          <label className="f">Expiration cycle<Seg value={rule.expiry_cycle} onChange={(v) => set(["expiry_cycle"], v)} options={[{ value: "monthly", label: "Monthly" }, { value: "weekly", label: "Weekly" }]} /></label>
        </div>
        <div className="col"><h3>Entry</h3>
          <div className="row">
            <label className="f">Frequency<select value={e.frequency} onChange={(ev) => set(["entry", "frequency"], ev.target.value)}>
              <option value="daily">Any day (when no position limit)</option><option value="weekly">Weekly</option><option value="monthly">First trading day of month</option><option value="every_n">Every N trading days</option></select></label>
            {e.frequency === "weekly" && <label className="f">Weekday<select value={e.weekday} onChange={(ev) => set(["entry", "weekday"], Number(ev.target.value))}>{["Mon", "Tue", "Wed", "Thu", "Fri"].map((d, i) => <option key={i} value={i}>{d}</option>)}</select></label>}
            {e.frequency === "every_n" && <label className="f">N<NumIn value={e.every_n} onChange={(v) => set(["entry", "every_n"], v ?? 5)} width={60} /></label>}
          </div>
          <div className="row">
            <label className="f">Max open<NumIn value={e.max_open} min={1} onChange={(v) => set(["entry", "max_open"], v ?? 1)} width={60} /></label>
            <label className="f">Re-entry cooldown (days)<NumIn value={e.cooldown_days} onChange={(v) => set(["entry", "cooldown_days"], v ?? 0)} width={60} /></label>
          </div>
          <div className="row">
            <label className="f">IV min<PctIn value={e.iv_min} onChange={(v) => set(["entry", "iv_min"], v)} width={60} /></label>
            <label className="f">IV max<PctIn value={e.iv_max} onChange={(v) => set(["entry", "iv_max"], v)} width={60} /></label>
          </div>
          <div className="row">
            <label className="f">IV rank min<PctIn value={e.iv_rank_min} onChange={(v) => set(["entry", "iv_rank_min"], v)} width={60} /></label>
            <label className="f">IV rank max<PctIn value={e.iv_rank_max} onChange={(v) => set(["entry", "iv_rank_max"], v)} width={60} /></label>
          </div>
          <div className="row">
            <label className="f">Trend filter<select value={e.trend || ""} onChange={(ev) => set(["entry", "trend"], ev.target.value || null)}>
              <option value="">None</option><option value="above_sma">Price above SMA</option><option value="below_sma">Price below SMA</option></select></label>
            {e.trend && <label className="f">SMA days<NumIn value={e.sma_days} onChange={(v) => set(["entry", "sma_days"], v ?? 50)} width={60} /></label>}
          </div>
        </div>
        <div className="col"><h3>Exit</h3>
          <label className="f">Profit target (% of premium; blank = none)<PctIn value={x.profit_target_pct} step={5} onChange={(v) => set(["exit", "profit_target_pct"], v)} /></label>
          <label className="f">Stop loss (loss as % of premium; blank = none)<PctIn value={x.stop_loss_pct} step={10} onChange={(v) => set(["exit", "stop_loss_pct"], v)} /></label>
          <label className="f">Max holding days<NumIn value={x.max_hold_days} onChange={(v) => set(["exit", "max_hold_days"], v)} width={70} /></label>
          <label className="f">Exit at DTE ≤<NumIn value={x.exit_dte} onChange={(v) => set(["exit", "exit_dte"], v)} width={70} /></label>
          <div className="muted" style={{ fontSize: 11 }}>Otherwise held to expiration and settled at intrinsic value.</div>
        </div>
        <div className="col"><h3>Sizing & exposure</h3>
          <label className="f">Position sizing<select value={sz.method} onChange={(ev) => set(["sizing", "method"], ev.target.value)}>
            <option value="fixed">Fixed contracts</option><option value="risk_pct">% of equity at maximum loss</option><option value="capital_pct">% of equity as buying power</option></select></label>
          {sz.method === "fixed" ? <label className="f">Contracts<NumIn value={sz.contracts} min={1} onChange={(v) => set(["sizing", "contracts"], v ?? 1)} width={70} /></label>
            : <label className="f">% of equity<PctIn value={sz.pct} step={0.5} onChange={(v) => set(["sizing", "pct"], v ?? 0.02)} /></label>}
          <label className="f">Max total buying-power use (% of equity)<PctIn value={rule.max_exposure_pct} step={5} onChange={(v) => set(["max_exposure_pct"], v ?? 0.5)} /></label>
        </div>
      </div>
    </div>
  );
}

function BuildRun({ rule, setRule, data, setData, templates }: any) {
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true); setErr(null);
    try { const { _id, ...r } = rule; setRes(await api.post("/backtest/run", { ...data, rule: r })); } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  return (
    <div>
      <Card className="mb" title="Rule"><RuleEditor rule={rule} setRule={setRule} templates={templates} /></Card>
      <Card className="mb" title="Data & assumptions" right={<button className="primary" disabled={busy} onClick={run}>{busy ? "Running…" : "Run backtest"}</button>}>
        <DataPanel data={data} setData={setData} />
      </Card>
      <ErrorBox error={err} />
      <Loading on={busy} text="Fetching history and running the backtest…" />
      {res && <BacktestResult res={res} />}
    </div>
  );
}

// ----------------------------------------------------------------- results
export function BacktestResult({ res }: { res: any }) {
  const m = res.metrics, b = res.benchmark;
  const eqData = res.dates.map((d: string, i: number) => ({ d, eq: res.equity[i], bh: res.benchmark_equity[i], dd: res.drawdown[i] * 100,
    S: res.underlying[i], iv: res.iv_proxy[i] !== null ? res.iv_proxy[i] * 100 : null }));
  const years = Object.keys(res.monthly_returns).sort();
  const maxAbsM = Math.max(0.001, ...years.flatMap((y) => Object.values(res.monthly_returns[y]).map((v: any) => Math.abs(v))));
  const [showTrades, setShowTrades] = useState(false);
  return (
    <div>
      <div className="alert info">{res.disclaimer} Sources: underlying — {res.sources.underlying}; IV proxy — {res.sources.iv}; rate — {res.sources.rate};
        dividend yield — {res.sources.dividend_yield}. {res.sources.survivorship}{res.saved_id ? ` Saved as run #${res.saved_id}.` : ""}</div>
      <Warnings items={res.warnings} />
      <Card className="mb" title={`${res.rule.name} · ${res.rule.symbol} · ${res.start} → ${res.end}`}>
        <div className="grid g6">
          <Stat label="Total return" value={pct(m.total_return, 1, true)} tone={m.total_return} hint={`buy & hold ${pct(b.total_return, 1, true)}`} />
          <Stat label="Annualised return" value={pct(m.annualized_return, 2, true)} tone={m.annualized_return} hint={`buy & hold ${pct(b.annualized_return, 2, true)}`} />
          <Stat label="Sharpe / Sortino" value={`${num(m.sharpe, 2)} / ${num(m.sortino, 2)}`} hint={`B&H ${num(b.sharpe, 2)} / ${num(b.sortino, 2)} · rf ${pct(res.risk_free_rate_used, 2)}`} />
          <Stat label="Max drawdown" value={pct(m.max_drawdown, 1)} tone={-1} hint={`${m.max_drawdown_duration_days} days under water · B&H ${pct(b.max_drawdown, 1)}`} />
          <Stat label="Annualised volatility" value={pct(m.annualized_volatility, 1)} hint={`B&H ${pct(b.annualized_volatility, 1)}`} />
          <Stat label="Options P&L (ex-interest)" value={money(m.options_pnl, 0, true)} tone={m.options_pnl}
            hint={`+ cash interest ${money(m.interest_pnl, 0)} = total ${money(m.total_pnl, 0, true)}`} />
          <Stat label="Trades / win rate" value={`${m.trades} / ${pct(m.win_rate, 1)}`} />
          <Stat label="Avg win / avg loss" value={<span><span className="pos">{money(m.avg_win, 0)}</span> / <span className="neg">{money(m.avg_loss, 0)}</span></span>}
            hint={`largest ${money(m.largest_win, 0)} / ${money(m.largest_loss, 0)}`} />
          <Stat label="Profit factor / expectancy" value={`${num(m.profit_factor, 2)} / ${money(m.expectancy, 0, true)}`} />
          <Stat label="Avg holding period" value={`${num(m.avg_holding_days, 1)} days`} hint={`time in market ${pct(m.time_in_market, 0)}`} />
          <Stat label="Capital utilisation" value={pct(m.capital_utilization, 1)} hint={`avg capital in use ${money(m.avg_capital_in_use, 0)}`} />
          <Stat label="Return on capital used" value={pct(m.return_on_capital, 1, true)} tone={m.return_on_capital} hint={`options P&L / avg capital in use; final equity ${money(m.end_value, 0)}`} />
        </div>
      </Card>
      <div className="grid g2 mb">
        <Card title="Equity curve vs buy-and-hold"><MultiLine data={eqData} xKey="d" lines={[{ key: "eq", name: "Strategy", color: SERIES[0] }, { key: "bh", name: `Buy & hold ${res.rule.symbol} (price only)`, color: SERIES[1] }]} yFmt={(v) => money(v, 0)} height={260} /></Card>
        <Card title="Drawdown (%)"><MultiLine data={eqData} xKey="d" lines={[{ key: "dd", name: "Drawdown", color: SERIES[7] }]} yFmt={(v) => v.toFixed(1) + "%"} refY={0} height={260} /></Card>
        <Card title={`${res.rule.symbol} close`}><MultiLine data={eqData} xKey="d" lines={[{ key: "S", name: res.rule.symbol, color: SERIES[2] }]} yFmt={(v) => num(v, 0)} height={200} /></Card>
        <Card title="IV proxy (%)"><MultiLine data={eqData} xKey="d" lines={[{ key: "iv", name: "IV proxy", color: SERIES[6] }]} yFmt={(v) => v.toFixed(0)} height={200} /></Card>
      </div>
      <Card className="mb" title="Monthly returns">
        <div className="scroll-x"><table className="t"><thead><tr><th className="l">Year</th>{MONTHS.map((mm) => <th key={mm}>{mm}</th>)}<th>Year</th></tr></thead>
          <tbody>{years.map((y) => {
            const row = res.monthly_returns[y];
            const yr = Object.values(row).reduce((a: number, v: any) => a * (1 + v), 1) - 1;
            return (<tr key={y}><td className="l">{y}</td>{MONTHS.map((_, i) => { const v = row[i + 1]; return <td key={i} style={v !== undefined ? heat(v, maxAbsM) : {}}>{v !== undefined ? pct(v, 1, true) : ""}</td>; })}
              <td className={cls(yr)}><b>{pct(yr, 1, true)}</b></td></tr>);
          })}</tbody></table></div>
      </Card>
      <div className="grid g3 mb">
        <Card title="Trade outcome distribution"><Histogram {...res.trade_pnl_histogram} splitAtZero refX={0} xFmt={(v) => money(v, 0)} height={200} /></Card>
        <Card title="Performance by market regime">
          <table className="t"><thead><tr><th className="l">Regime</th><th>Days</th><th>Strategy</th><th>Underlying</th><th>Trades</th><th>Win rate</th></tr></thead>
            <tbody>{["bull", "sideways", "bear"].map((g) => { const r = res.by_regime[g]; return (
              <tr key={g}><td className="l txt">{g}</td><td>{r.days}</td><td className={cls(r.strategy_return)}>{pct(r.strategy_return, 1, true)}</td>
                <td className={cls(r.underlying_return)}>{pct(r.underlying_return, 1, true)}</td><td>{r.trades}</td><td>{pct(r.win_rate, 0)}</td></tr>); })}</tbody></table>
          <div className="muted mt" style={{ fontSize: 11 }}>Regime of each day from the trailing 63-day underlying return (&gt; +5% bull, &lt; −5% bear), using past data only.</div>
        </Card>
        <Card title="Exits and skipped entries">
          <table className="t"><tbody>
            {Object.entries(res.exit_reasons).map(([k, v]: any) => <tr key={k}><td className="l txt">Exit: {k.replace(/_/g, " ")}</td><td>{v}</td></tr>)}
            {Object.entries(res.skipped_entries).map(([k, v]: any) => <tr key={k}><td className="l txt muted">Skipped: {k.replace(/_/g, " ")}</td><td className="muted">{v}</td></tr>)}
          </tbody></table>
        </Card>
      </div>
      <Card title={`Trades (${res.trades.length})`} right={<button className="small" onClick={() => setShowTrades(!showTrades)}>{showTrades ? "Hide" : "Show"}</button>}>
        {showTrades && <div className="scroll"><table className="t">
          <thead><tr><th className="l">#</th><th className="l">Entry</th><th className="l">Exit</th><th className="l">Expiry</th><th>Qty</th><th className="l">Strikes</th><th>Underlying</th><th>IV</th>
            <th>Premium</th><th>P&L</th><th>RoC</th><th>Days</th><th className="l">Exit reason</th><th className="l">Regime</th></tr></thead>
          <tbody>{res.trades.map((t: any) => (
            <tr key={t.id}><td className="l">{t.id}</td><td className="l">{t.entry_date}</td><td className="l">{t.exit_date}</td><td className="l">{t.expiration}</td><td>{t.contracts}</td>
              <td className="l">{t.legs.map((l: any) => `${l.side === "buy" ? "+" : "−"}${l.strike}${l.option_type === "call" ? "C" : "P"}`).join(" ")}{t.shares ? ` +${t.shares}sh` : ""}</td>
              <td>{num(t.underlying_entry, 2)} → {num(t.underlying_exit, 2)}</td><td>{pct(t.iv_entry, 1)}</td>
              <td>{money(t.premium, 0)} {t.net_premium_type === "credit" ? "cr" : "db"}</td><td className={cls(t.pnl)}>{money(t.pnl, 0, true)}</td>
              <td className={cls(t.return_on_capital)}>{pct(t.return_on_capital, 1, true)}</td><td>{t.holding_days}</td><td className="l txt">{t.reason.replace(/_/g, " ")}</td><td className="l txt">{t.regime_at_entry}</td></tr>))}</tbody></table></div>}
      </Card>
    </div>
  );
}

// ----------------------------------------------------------------- compare
function CompareRules({ data, setData, templates }: any) {
  const saved = useAsync(() => api.get("/backtest/rules"), []);
  const [sel, setSel] = useState<number[]>([]);
  const [tpl, setTpl] = useState<string[]>([]);
  const [symbol, setSymbol] = useState("SPY");
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true); setErr(null);
    try {
      const rules = templates.filter((t: any) => tpl.includes(t.id)).map(({ id, ...t }: any) => ({ ...t, symbol }));
      setRes(await api.post("/backtest/compare", { ...data, rule_ids: sel, rules }));
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const chart = useMemo(() => {
    if (!res) return [];
    return res.results[0].dates.map((d: string, i: number) => {
      const row: any = { d };
      res.results.forEach((r: any, j: number) => { row["r" + j] = r.equity[i]; row["dd" + j] = r.drawdown[i] * 100; });
      return row;
    });
  }, [res]);
  return (
    <div>
      <Card className="mb" title="Rules to compare (identical period, capital and assumptions)">
        <div className="row mb"><span className="sec">Saved rules:</span>
          {(saved.data || []).map((r: any) => <button key={r.id} className={"small " + (sel.includes(r.id) ? "on" : "")} onClick={() => setSel(sel.includes(r.id) ? sel.filter((x) => x !== r.id) : [...sel, r.id])}>{r.name} ({r.rule.symbol})</button>)}
          {!saved.data?.length && <span className="muted">none saved yet</span>}</div>
        <div className="row mb"><span className="sec">Templates on</span><input value={symbol} style={{ width: 80 }} onChange={(e) => setSymbol(e.target.value.toUpperCase())} />
          {templates.map((t: any) => <button key={t.id} className={"small " + (tpl.includes(t.id) ? "on" : "")} onClick={() => setTpl(tpl.includes(t.id) ? tpl.filter((x) => x !== t.id) : [...tpl, t.id])}>{t.name.split(" (")[0]}</button>)}</div>
        <DataPanel data={data} setData={setData} />
        <div className="row mt"><button className="primary" disabled={busy || sel.length + tpl.length < 2} onClick={run}>{busy ? "Running…" : `Compare ${sel.length + tpl.length} rules`}</button></div>
      </Card>
      <ErrorBox error={err} /><Loading on={busy} />
      {res && (<>
        <Warnings items={res.warnings} />
        <Card className="mb" title="Results">
          <div className="scroll-x"><table className="t"><thead><tr><th className="l">Rule</th><th>Total return</th><th>Options P&L</th><th>Annualised</th><th>Sharpe</th><th>Sortino</th><th>Max DD</th><th>Trades</th><th>Win rate</th><th>Profit factor</th><th>Avg win / loss</th><th>Bull</th><th>Sideways</th><th>Bear</th></tr></thead>
            <tbody>{res.results.map((r: any, j: number) => { const m = r.metrics; return (
              <tr key={j}><td className="l txt"><span style={{ display: "inline-block", width: 10, height: 10, borderRadius: 5, background: SERIES[j % 8], marginRight: 6 }} />{r.name} <span className="muted">{r.symbol}</span></td>
                <td className={cls(m.total_return)}>{pct(m.total_return, 1, true)}</td><td className={cls(m.options_pnl)}>{money(m.options_pnl, 0, true)}</td><td className={cls(m.annualized_return)}>{pct(m.annualized_return, 2, true)}</td>
                <td>{num(m.sharpe, 2)}</td><td>{num(m.sortino, 2)}</td><td className="neg">{pct(m.max_drawdown, 1)}</td><td>{m.trades}</td><td>{pct(m.win_rate, 0)}</td><td>{num(m.profit_factor, 2)}</td>
                <td>{money(m.avg_win, 0)} / {money(m.avg_loss, 0)}</td>
                {["bull", "sideways", "bear"].map((g) => <td key={g} className={cls(r.by_regime[g].strategy_return)}>{pct(r.by_regime[g].strategy_return, 1, true)}</td>)}</tr>); })}</tbody></table></div>
        </Card>
        <div className="grid g2">
          <Card title="Equity curves"><MultiLine data={chart} xKey="d" lines={res.results.map((r: any, j: number) => ({ key: "r" + j, name: r.name, color: SERIES[j % 8] }))} yFmt={(v) => money(v, 0)} height={300} /></Card>
          <Card title="Drawdowns (%)"><MultiLine data={chart} xKey="d" refY={0} lines={res.results.map((r: any, j: number) => ({ key: "dd" + j, name: r.name, color: SERIES[j % 8] }))} yFmt={(v) => v.toFixed(0) + "%"} height={300} /></Card>
        </div>
      </>)}
    </div>
  );
}

// ---------------------------------------------------------------- optimise
function parseList(s: string): any[] {
  return s.split(/[,\s]+/).filter(Boolean).map((x) => (x.toLowerCase() === "none" ? null : Number(x)));
}

function Optimize({ rule, data, setData }: any) {
  const [g, setG] = useState({ dte_target: "30, 45", delta_target: "0.15, 0.25, 0.35", profit_target_pct: "0.5, none", stop_loss_pct: "1, 2, none", max_hold_days: "", exit_dte: "" });
  const [objective, setObjective] = useState("sharpe");
  const [mode, setMode] = useState<"split" | "walk_forward">("split");
  const [isf, setIsf] = useState<number | null>(0.7);
  const [train, setTrain] = useState<number | null>(730);
  const [test, setTest] = useState<number | null>(182);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const grid: any = {};
  Object.entries(g).forEach(([k, v]) => { const l = parseList(v); if (l.length) grid[k] = l; });
  const n = Object.values(grid).reduce((a: number, l: any) => a * l.length, 1);
  const run = async () => {
    setBusy(true); setErr(null);
    try { const { _id, ...r } = rule; setRes(await api.post("/backtest/optimize", { ...data, rule: r, grid, objective, mode, is_fraction: isf, train_days: train, test_days: test, save_as: `${rule.name} ${mode}` })); }
    catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const labels: Record<string, string> = { dte_target: "Target DTE", delta_target: "|Δ| target", profit_target_pct: "Profit target (fraction)", stop_loss_pct: "Stop loss (fraction)", max_hold_days: "Max hold days", exit_dte: "Exit DTE" };
  const fmtP = (p: any) => Object.entries(p).map(([k, v]) => `${labels[k] || k}: ${v === null ? "none" : v}`).join(" · ");
  return (
    <div>
      <Card className="mb" title={`Optimise "${rule.name}" (${rule.symbol})`}>
        <div className="muted mb" style={{ fontSize: 11 }}>Values separated by commas; "none" disables a target/stop. Combinations: <b>{n}</b> (limit 300).
          Prefer few, economically meaningful values — a large grid makes it easier to fit noise.</div>
        <div className="row mb">{Object.keys(g).map((k) => <label key={k} className="f">{labels[k]}<input value={(g as any)[k]} style={{ width: 150 }} onChange={(e) => setG({ ...g, [k]: e.target.value })} /></label>)}</div>
        <div className="row mb">
          <label className="f">Objective (ranked on in-sample only)<select value={objective} onChange={(e) => setObjective(e.target.value)}>
            {["sharpe", "sortino", "total_return", "annualized_return", "profit_factor", "return_over_drawdown"].map((o) => <option key={o} value={o}>{o.replace(/_/g, " ")}</option>)}</select></label>
          <label className="f">Validation<Seg value={mode} onChange={setMode} options={[{ value: "split", label: "In-sample / out-of-sample" }, { value: "walk_forward", label: "Walk-forward" }]} /></label>
          {mode === "split" ? <label className="f">In-sample share<PctIn value={isf} step={5} onChange={setIsf} /></label> : <>
            <label className="f">Train window (days)<NumIn value={train} onChange={setTrain} width={80} /></label>
            <label className="f">Test window (days)<NumIn value={test} onChange={setTest} width={80} /></label></>}
        </div>
        <DataPanel data={data} setData={setData} />
        <div className="row mt"><button className="primary" disabled={busy || n < 1 || n > 300} onClick={run}>{busy ? "Optimising…" : `Run ${n} combinations`}</button>
          <span className="muted">Tip: the BSM model is several times faster for large grids.</span></div>
      </Card>
      <ErrorBox error={err} /><Loading on={busy} text="Running every combination on each window…" />
      {res && <OptimizeResult res={res} fmtP={fmtP} />}
    </div>
  );
}

function OptimizeResult({ res, fmtP }: { res: any; fmtP: (p: any) => string }) {
  if (res.mode === "walk_forward") {
    const data = res.dates.map((d: string, i: number) => ({ d, wf: res.equity[i], base: res.base_rule_equity[i] }));
    const o = res.oos_metrics, b = res.base_rule_metrics;
    return (<>
      <Warnings items={res.warnings} />
      <div className="alert info">{res.note}</div>
      <Card className="mb" title="Walk-forward out-of-sample result">
        <div className="grid g6 mb">
          <Stat label="WF total return" value={pct(o.total_return, 1, true)} tone={o.total_return} hint={`base rule ${pct(b.total_return, 1, true)}`} />
          <Stat label="WF annualised" value={pct(o.annualized_return, 2, true)} hint={`base ${pct(b.annualized_return, 2, true)}`} />
          <Stat label="WF Sharpe" value={num(o.sharpe, 2)} hint={`base ${num(b.sharpe, 2)}`} />
          <Stat label="WF max drawdown" value={pct(o.max_drawdown, 1)} hint={`base ${pct(b.max_drawdown, 1)}`} />
          <Stat label="WF trades / win rate" value={`${o.trades} / ${pct(o.win_rate, 0)}`} />
          <Stat label="Folds" value={res.folds.length} />
        </div>
        <MultiLine data={data} xKey="d" lines={[{ key: "wf", name: "Walk-forward (re-optimised each fold)", color: SERIES[0] }, { key: "base", name: "Base rule (no optimisation)", color: SERIES[1] }]} yFmt={(v) => money(v, 0)} height={280} />
      </Card>
      <Card title="Folds">
        <table className="t"><thead><tr><th className="l">Train</th><th className="l">Test</th><th className="l">Chosen parameters</th><th>Train score</th><th>Test return</th><th>Test Sharpe</th><th>Base test return</th></tr></thead>
          <tbody>{res.folds.map((f: any, i: number) => (
            <tr key={i}><td className="l">{f.train_start} → {f.train_end}</td><td className="l">{f.test_start} → {f.test_end}</td><td className="l txt">{fmtP(f.chosen_params)}</td>
              <td title={f.note || ""}>{f.train_score === null ? <span className="muted">— (base rule)</span> : num(f.train_score, 2)}</td><td className={cls(f.test.total_return)}>{pct(f.test.total_return, 1, true)}</td><td>{num(f.test.sharpe, 2)}</td>
              <td className={cls(f.base_rule_test.total_return)}>{pct(f.base_rule_test.total_return, 1, true)}</td></tr>))}</tbody></table>
      </Card>
    </>);
  }
  const d = res.diagnostics;
  const sc = (v: number) => (v < -1e17 ? "—" : num(v, 3));
  return (<>
    <Warnings items={res.warnings} />
    <div className="alert info">In-sample {res.start} → {res.split_date}; out-of-sample → {res.end}. {d.note}</div>
    <Card className="mb">
      <div className="grid g4">
        <Stat label="Best in-sample score" value={sc(d.best_is_score)} hint={fmtP(res.best_in_sample.params)} />
        <Stat label="Its out-of-sample score" value={sc(d.best_oos_score)} hint={`ranks #${d.best_oos_rank_of_is_winner} of ${res.n_combinations} out-of-sample`} />
        <Stat label="Median OOS score, top 10 in-sample" value={d.median_oos_score_top === null ? "—" : num(d.median_oos_score_top, 3)} />
        <Stat label="IS vs OOS score correlation" value={num(d.is_oos_rank_correlation_proxy, 2)} hint="near 0 or negative = little persistence" />
      </div>
    </Card>
    <Card title={`All ${res.n_combinations} combinations (sorted by in-sample ${res.objective.replace(/_/g, " ")})`}>
      <div className="scroll"><table className="t"><thead><tr><th>IS rank</th><th>OOS rank</th><th className="l">Parameters</th><th>IS score</th><th>IS return</th><th>IS max DD</th><th>IS trades</th><th>OOS score</th><th>OOS return</th><th>OOS max DD</th><th>OOS trades</th></tr></thead>
        <tbody>{res.results.map((r: any, i: number) => (
          <tr key={i}><td>{r.is_rank}</td><td>{r.oos_rank}</td><td className="l txt">{fmtP(r.params)}</td>
            <td>{sc(r.is_score)}</td><td className={cls(r.in_sample.total_return)}>{pct(r.in_sample.total_return, 1, true)}</td><td>{pct(r.in_sample.max_drawdown, 1)}</td><td>{r.in_sample.trades}</td>
            <td>{sc(r.oos_score)}</td><td className={cls(r.out_of_sample.total_return)}>{pct(r.out_of_sample.total_return, 1, true)}</td><td>{pct(r.out_of_sample.max_drawdown, 1)}</td><td>{r.out_of_sample.trades}</td></tr>))}</tbody></table></div>
    </Card>
  </>);
}

// -------------------------------------------------------------------- saved
function Saved() {
  const [kind, setKind] = useState("backtest");
  const list = useAsync(() => api.get("/results", { kind }), [kind]);
  const [open, setOpen] = useState<any>(null);
  const labels: Record<string, string> = { dte_target: "DTE", delta_target: "|Δ|", profit_target_pct: "PT", stop_loss_pct: "SL", max_hold_days: "max hold", exit_dte: "exit DTE" };
  const fmtP = (p: any) => Object.entries(p).map(([k, v]) => `${labels[k] || k} ${v === null ? "none" : v}`).join(" · ");
  return (
    <div>
      <div className="row mb"><Seg value={kind} onChange={(k) => { setKind(k); setOpen(null); }} options={[{ value: "backtest", label: "Backtests" }, { value: "backtest_comparison", label: "Comparisons" }, { value: "optimization", label: "Optimisations" }]} /></div>
      <Card className="mb">
        {!list.data?.length && <div className="muted">No saved results of this kind.</div>}
        <table className="t"><tbody>{(list.data || []).map((r: any) => (
          <tr key={r.id}><td className="l">#{r.id}</td><td className="l txt">{r.name}</td><td className="l">{r.created_at.slice(0, 16).replace("T", " ")}</td>
            <td><button className="small" onClick={async () => setOpen(await api.get(`/results/${r.id}`))}>Open</button>
              <button className="small danger" style={{ marginLeft: 4 }} onClick={async () => { await api.del(`/results/${r.id}`); list.reload(); }}>Delete</button></td></tr>))}</tbody></table>
      </Card>
      {open && open.kind === "backtest" && <BacktestResult res={open.result} />}
      {open && open.kind === "optimization" && <OptimizeResult res={open.result} fmtP={fmtP} />}
      {open && open.kind === "backtest_comparison" && <Card title={open.name}><table className="t"><thead><tr><th className="l">Rule</th><th>Return</th><th>Sharpe</th><th>Max DD</th><th>Trades</th></tr></thead>
        <tbody>{open.result.results.map((r: any, i: number) => <tr key={i}><td className="l txt">{r.name}</td><td>{pct(r.metrics.total_return, 1, true)}</td><td>{num(r.metrics.sharpe, 2)}</td><td>{pct(r.metrics.max_drawdown, 1)}</td><td>{r.metrics.trades}</td></tr>)}</tbody></table></Card>}
    </div>
  );
}
