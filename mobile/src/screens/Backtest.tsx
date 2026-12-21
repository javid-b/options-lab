import { useEffect, useState } from "react";
import { Histogram, MultiLine, SERIES } from "@shared/components/charts";
import { api } from "@shared/lib/api";
import { useAsync } from "@shared/lib/store";
import { Err, Loading, NumField, Seg, Stat, SymbolSearch, Warn, cls, money, num, pct } from "../ui";

function load<T>(k: string, d: T): T { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch { return d; } }
function save(k: string, v: any) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* storage unavailable */ } }

const DATA = { start: "2020-01-01", end: "2024-12-31", capital: 100000, model: "baw", skew: 0.10, spread_pct: 0.04, min_spread: 0.05,
  div_yield: null as number | null, cash_interest: true,
  iv: { method: "realized", window: 20, multiplier: 1.1, index_symbol: "^VIX", constant: 0.2 }, rate: { method: "constant", value: 0.04, symbol: "^IRX" } };

export default function Backtest() {
  const [tab, setTab] = useState<"run" | "saved">("run");
  return (
    <div>
      <div className="alert warn small">Backtest option prices are <b>RECONSTRUCTED</b>: historical closes + pricing model + volatility proxy + modelled bid/ask. Not historical option quotes. Decisions and fills at daily closes.</div>
      <div className="card" style={{ padding: 8 }}><Seg value={tab} onChange={setTab} options={[{ value: "run", label: "Run" }, { value: "saved", label: "Saved runs" }]} /></div>
      {tab === "run" ? <Run /> : <Saved />}
    </div>
  );
}

function Run() {
  const templates = useAsync(() => api.get("/backtest/templates"), []);
  const periods = useAsync(() => api.get("/backtest/periods"), []);
  const meta = useAsync(() => api.get("/meta"), []);
  const [rule, setRuleS] = useState<any>(load("ol.m.bt.rule", null));
  const [data, setDataS] = useState<any>(load("ol.m.bt.data", DATA));
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [keep, setKeep] = useState(true);
  const setRule = (r: any) => { setRuleS(r); save("ol.m.bt.rule", r); };
  const setData = (d: any) => { setDataS(d); save("ol.m.bt.data", d); };
  useEffect(() => { if (!rule && templates.data) setRule(templates.data[0]); }, [templates.data]); // eslint-disable-line
  const maxYears = meta.data?.limits?.max_backtest_years;
  const ex = rule?.exit || {};
  const setExit = (k: string, v: any) => setRule({ ...rule, exit: { ...rule.exit, [k]: v } });

  const run = async () => {
    setBusy(true); setErr(null);
    try { const { _id, ...r } = rule; setRes(await api.post("/backtest/run", { ...data, rule: r, save: keep })); }
    catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  if (!rule) return <Loading on />;
  return (
    <div>
      <div className="card">
        <div className="col">
          <label className="f">Rule template
            <select value={rule.id} onChange={(e) => { const t = templates.data?.find((x: any) => x.id === e.target.value); if (t) setRule({ ...t, symbol: rule.symbol }); }}>
              {(templates.data || []).map((t: any) => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label>
          <label className="f">Underlying<SymbolSearch value={rule.symbol} onPick={(s) => setRule({ ...rule, symbol: s })} /></label>
          <div className="fields">
            <label className="f">Target DTE<NumField value={rule.dte?.target} onChange={(v) => setRule({ ...rule, dte: { ...rule.dte, target: v ?? rule.dte.target } })} /></label>
            {rule.legs?.[0]?.select?.method === "delta" && <label className="f">Short/long |Δ|<NumField value={rule.legs[0].select.target}
              onChange={(v) => setRule({ ...rule, legs: rule.legs.map((l: any, i: number) => i === 0 ? { ...l, select: { ...l.select, target: v ?? l.select.target } } : l) })} /></label>}
            <label className="f">Profit target %<NumField value={ex.profit_target_pct === null ? null : Math.round((ex.profit_target_pct ?? 0) * 100)} onChange={(v) => setExit("profit_target_pct", v === null ? null : v / 100)} placeholder="none" /></label>
            <label className="f">Stop loss %<NumField value={ex.stop_loss_pct === null ? null : Math.round((ex.stop_loss_pct ?? 0) * 100)} onChange={(v) => setExit("stop_loss_pct", v === null ? null : v / 100)} placeholder="none" /></label>
            <label className="f">Exit at DTE<NumField value={ex.exit_dte} onChange={(v) => setExit("exit_dte", v)} placeholder="none" /></label>
            <label className="f">Contracts<NumField value={rule.sizing?.contracts} onChange={(v) => setRule({ ...rule, sizing: { ...rule.sizing, contracts: Math.max(1, v ?? 1) } })} /></label>
          </div>
          <div className="muted tiny">Entry filters, leg structure and sizing methods are edited in the desktop rule builder.</div>
        </div>
      </div>
      <div className="card">
        <div className="col">
          <label className="f">Period
            <select value="" onChange={(e) => { const p = periods.data?.find((x: any) => x.id === e.target.value); if (p) setData({ ...data, start: p.start, end: p.end }); }}>
              <option value="">{data.start} → {data.end} (choose a preset…)</option>{(periods.data || []).map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
          <div className="fields">
            <label className="f">Start<input type="date" value={data.start} onChange={(e) => setData({ ...data, start: e.target.value })} /></label>
            <label className="f">End<input type="date" value={data.end} onChange={(e) => setData({ ...data, end: e.target.value })} /></label>
            <label className="f">Capital $<NumField value={data.capital} onChange={(v) => setData({ ...data, capital: v ?? 100000 })} /></label>
            <label className="f">Volatility proxy<select value={data.iv.method} onChange={(e) => setData({ ...data, iv: { ...data.iv, method: e.target.value } })}>
              <option value="realized">Realised vol × 1.1</option><option value="index">Vol index (^VIX)</option><option value="constant">Constant 20%</option></select></label>
          </div>
          <label className="chk"><input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} />Save the run (viewable on desktop and phone)</label>
          {maxYears && <div className="muted tiny">This server allows periods up to {maxYears} years.</div>}
          <button className="primary block" disabled={busy || !rule.symbol} onClick={run}>{busy ? "Running…" : "Run backtest"}</button>
        </div>
      </div>
      <Err e={err} />
      <Loading on={busy} text="Fetching history and running the backtest… (slower on the free server)" />
      {res && <Result res={res} />}
    </div>
  );
}

function Saved() {
  const list = useAsync(() => api.get("/results", { kind: "backtest" }), []);
  const [open, setOpen] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  if (open) return (<div><button className="sm ghost mb" onClick={() => setOpen(null)}>‹ Saved runs</button><Result res={open.result} /></div>);
  return (
    <div className="card">
      <Err e={list.error || err} />
      {list.data && !list.data.length && <div className="empty">No saved backtests.</div>}
      <div className="list">
        {(list.data || []).map((r: any) => (
          <div key={r.id} className="item">
            <div onClick={async () => { try { setOpen(await api.get(`/results/${r.id}`)); } catch (e: any) { setErr(e.message); } }}>
              <div className="t1 small">{r.name}</div><div className="t2">#{r.id} · {r.created_at.slice(0, 16).replace("T", " ")}</div></div>
            <button className="sm danger r" onClick={async () => { await api.del(`/results/${r.id}`); list.reload(); }}>Delete</button>
          </div>
        ))}
      </div>
    </div>
  );
}

function Result({ res }: { res: any }) {
  const m = res.metrics, b = res.benchmark;
  const eq = res.dates.map((d: string, i: number) => ({ d, eq: res.equity[i], bh: res.benchmark_equity[i], dd: res.drawdown[i] * 100 }));
  const years = Object.keys(res.monthly_returns).sort();
  const [showTrades, setShowTrades] = useState(false);
  return (
    <div>
      <div className="alert info small">{res.disclaimer} Underlying: {res.sources.underlying}; IV proxy: {res.sources.iv}. {res.sources.survivorship}{res.saved_id ? ` Saved as run #${res.saved_id}.` : ""}</div>
      <Warn items={res.warnings} />
      <div className="card">
        <div className="small sec mb">{res.rule.name} · {res.rule.symbol} · {res.start} → {res.end}</div>
        <div className="stats">
          <Stat k="Total return" v={pct(m.total_return, 1, true)} tone={m.total_return} h={`buy & hold ${pct(b.total_return, 1, true)}`} />
          <Stat k="Annualised" v={pct(m.annualized_return, 2, true)} tone={m.annualized_return} h={`B&H ${pct(b.annualized_return, 2, true)}`} />
          <Stat k="Sharpe / Sortino" v={`${num(m.sharpe, 2)} / ${num(m.sortino, 2)}`} h={`B&H ${num(b.sharpe, 2)}`} />
          <Stat k="Max drawdown" v={pct(m.max_drawdown, 1)} tone={-1} h={`${m.max_drawdown_duration_days} days under water`} />
          <Stat k="Options P&L" v={money(m.options_pnl, 0, true)} tone={m.options_pnl} h={`+ interest ${money(m.interest_pnl, 0)}`} />
          <Stat k="Trades / win rate" v={`${m.trades} / ${pct(m.win_rate, 0)}`} />
          <Stat k="Avg win / loss" v={<span><span className="pos">{money(m.avg_win, 0)}</span> / <span className="neg">{money(m.avg_loss, 0)}</span></span>} />
          <Stat k="Profit factor" v={num(m.profit_factor, 2)} h={`expectancy ${money(m.expectancy, 0, true)}`} />
        </div>
      </div>
      <div className="card"><h2>Equity vs buy & hold</h2>
        <MultiLine data={eq} xKey="d" height={210} xFmt={(v: string) => v.slice(0, 7)} yFmt={(v) => money(v, 0)}
          lines={[{ key: "eq", name: "Strategy", color: SERIES[0] }, { key: "bh", name: `Buy & hold ${res.rule.symbol}`, color: SERIES[1] }]} /></div>
      <div className="card"><h2>Drawdown %</h2>
        <MultiLine data={eq} xKey="d" height={150} refY={0} xFmt={(v: string) => v.slice(0, 7)} yFmt={(v) => v.toFixed(0) + "%"} lines={[{ key: "dd", name: "Drawdown", color: SERIES[7] }]} /></div>
      <div className="card"><h2>Trade outcomes</h2><Histogram {...res.trade_pnl_histogram} splitAtZero refX={0} xFmt={(v) => money(v, 0)} height={160} /></div>
      <div className="card">
        <h2>Yearly returns</h2>
        {years.map((y) => {
          const yr = Object.values(res.monthly_returns[y]).reduce((a: number, v: any) => a * (1 + v), 1) - 1;
          return <div key={y} className="kv"><span>{y}</span><b className={cls(yr)}>{pct(yr, 1, true)}</b></div>;
        })}
      </div>
      <div className="card">
        <h2>By market regime</h2>
        {["bull", "sideways", "bear"].map((g) => { const r = res.by_regime[g]; return (
          <div key={g} className="kv"><span className="sec">{g} · {r.days}d · {r.trades} trades</span>
            <span><span className={cls(r.strategy_return)}>{pct(r.strategy_return, 1, true)}</span> <span className="muted tiny">vs {pct(r.underlying_return, 1, true)}</span></span></div>); })}
      </div>
      <div className="card">
        <div className="row between"><h2 style={{ margin: 0 }}>Trades ({res.trades.length})</h2><button className="sm" onClick={() => setShowTrades(!showTrades)}>{showTrades ? "Hide" : "Show"}</button></div>
        {showTrades && <div className="list mt">{res.trades.map((t: any) => (
          <div key={t.id} className="item"><div>
            <div className="t1 small">{t.entry_date} → {t.exit_date} · {t.legs.map((l: any) => `${l.side === "buy" ? "+" : "−"}${l.strike}${l.option_type === "call" ? "C" : "P"}`).join(" ")}</div>
            <div className="t2">{num(t.underlying_entry, 2)} → {num(t.underlying_exit, 2)} · {t.reason.replace(/_/g, " ")} · {t.holding_days}d</div></div>
            <div className={"r mono " + cls(t.pnl)}>{money(t.pnl, 0, true)}</div></div>))}</div>}
      </div>
    </div>
  );
}
