import { useEffect, useMemo, useState } from "react";
import { MultiLine, SERIES } from "@shared/components/charts";
import { api } from "@shared/lib/api";
import { useApp, useAsync } from "@shared/lib/store";
import { Err, NumField, Seg, Stat, SymbolSearch, cls, legText, money, num, pct } from "../ui";

const PRESETS: Record<string, string[]> = {
  Bullish: ["long_call", "bull_call_spread", "short_put", "bull_put_spread", "synthetic_long", "long_stock"],
  Bearish: ["long_put", "bear_put_spread", "short_call", "bear_call_spread", "synthetic_short"],
  Neutral: ["iron_condor", "iron_butterfly", "short_strangle", "short_straddle", "call_butterfly", "call_calendar"],
  Volatile: ["long_straddle", "long_strangle", "call_ratio_spread", "put_ratio_spread"],
};
const RANK_LABELS: Record<string, string> = {
  highest_expected_return: "Highest expected return", lowest_max_loss: "Lowest maximum loss", highest_pop: "Highest probability of profit",
  best_risk_reward: "Best risk/reward", best_return_on_capital: "Best return on capital", lowest_capital: "Lowest capital requirement",
};

export default function Compare() {
  const { symbol, setSymbol, draft } = useApp();
  const meta = useAsync(() => api.get("/meta"), []);
  const maxPaths: number | null = meta.data?.limits?.max_mc_paths ?? null;
  const templates = useAsync(() => api.get("/strategy/templates"), []);
  const exps = useAsync(() => api.get(`/market/expirations/${symbol}`), [symbol], !!symbol);
  const [front, setFront] = useState("");
  const [back, setBack] = useState("");
  const [view, setView] = useState("Bullish");
  const [selected, setSelected] = useState<string[]>(PRESETS.Bullish);
  const [includeDraft, setIncludeDraft] = useState(false);
  const [move, setMove] = useState<number | null>(10);
  const [ivChg, setIvChg] = useState<number | null>(0);
  const [capital, setCapital] = useState<number | null>(100000);
  const [n, setN] = useState(2000);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [pick, setPick] = useState(false);
  useEffect(() => {
    const l = exps.data?.data || [];
    if (!l.length) return;
    if (!l.find((e: any) => e.date === front)) setFront((l.find((e: any) => e.dte >= 25) || l[0]).date);
    if (!l.find((e: any) => e.date === back)) setBack((l.find((e: any) => e.dte >= 55) || l[l.length - 1]).date);
  }, [exps.data]); // eslint-disable-line
  const nameOf = (id: string) => templates.data?.find((t: any) => t.id === id)?.name || id;

  const run = async () => {
    setBusy(true); setErr(null);
    try {
      const candidates: any[] = selected.map((t) => ({ template_id: t }));
      if (includeDraft && draft.legs.length && draft.symbol === symbol) candidates.push({ name: draft.name || "My draft", legs: draft.legs.map((l) => ({ ...l, entry_price: null })) });
      setRes(await api.post("/compare", { symbol, expirations: [front, back].filter(Boolean), candidates, move: (move ?? 0) / 100,
        horizon_days: null, volatility: null, iv_change: (ivChg ?? 0) / 100, capital: capital ?? 100000, n_paths: maxPaths ? Math.min(n, maxPaths) : n, seed: 42 }));
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const color = (i: number) => SERIES[i % 8];
  const curve = useMemo(() => res ? res.price_grid.map((x: number, i: number) => {
    const row: any = { x };
    res.results.forEach((r: any) => { row[r.name] = r.curve[i]; });
    return row;
  }) : [], [res]);

  return (
    <div>
      <div className="card"><SymbolSearch value={symbol} onPick={setSymbol} /></div>
      <Err e={exps.error} />
      {symbol && (
        <div className="card">
          <div className="col">
            <label className="f">Market view<Seg value={view} onChange={(v) => { setView(v); setSelected(PRESETS[v]); }}
              options={Object.keys(PRESETS).map((k) => ({ value: k, label: k }))} /></label>
            <div className="small">{selected.map(nameOf).join(" · ")} <button className="sm ghost" onClick={() => setPick(!pick)}>{pick ? "Done" : "Edit"}</button></div>
            {pick && (
              <div className="chips" style={{ flexWrap: "wrap" }}>
                {(templates.data || []).map((t: any) => (
                  <button key={t.id} className={"chip " + (selected.includes(t.id) ? "on" : "")}
                    onClick={() => setSelected(selected.includes(t.id) ? selected.filter((x) => x !== t.id) : [...selected, t.id])}>{t.name}</button>
                ))}
              </div>
            )}
            {draft.legs.length > 0 && draft.symbol === symbol && <label className="chk"><input type="checkbox" checked={includeDraft} onChange={(e) => setIncludeDraft(e.target.checked)} />Include my draft strategy</label>}
            <div className="fields">
              <label className="f">Expiration<select value={front} onChange={(e) => setFront(e.target.value)}>{(exps.data?.data || []).map((e: any) => <option key={e.date} value={e.date}>{e.date} ({e.dte}d)</option>)}</select></label>
              <label className="f">Back (calendars)<select value={back} onChange={(e) => setBack(e.target.value)}>{(exps.data?.data || []).map((e: any) => <option key={e.date} value={e.date}>{e.date} ({e.dte}d)</option>)}</select></label>
              <label className="f">Expected move %<NumField value={move} onChange={setMove} /></label>
              <label className="f">IV change (pts)<NumField value={ivChg} onChange={setIvChg} /></label>
              <label className="f">Capital $<NumField value={capital} onChange={setCapital} /></label>
              <label className="f">Paths<select value={n} onChange={(e) => setN(Number(e.target.value))}>{[1000, 2000, 5000, 10000].map((v) => <option key={v} value={v}>{v.toLocaleString()}</option>)}</select></label>
            </div>
            <button className="primary block" disabled={busy || !front || !selected.length} onClick={run}>{busy ? "Comparing…" : `Compare ${selected.length + (includeDraft ? 1 : 0)} strategies`}</button>
            <div className="muted tiny">Outcomes use your expected move to the horizon (front expiration) with volatility from implied vol; the market-implied (risk-neutral) probability is shown alongside.</div>
          </div>
        </div>
      )}
      <Err e={err} />
      {res && (
        <>
          <div className="alert info small">Spot {money(res.inputs.spot)} · horizon {res.inputs.horizon} · move {pct(res.inputs.move, 1, true)} · outcome vol {pct(res.inputs.volatility, 1)} · {res.inputs.n_paths} paths, seed {res.inputs.seed}.</div>
          {res.results.map((r: any, i: number) => (
            <div key={r.name} className="card">
              <div className="row between">
                <b><span style={{ display: "inline-block", width: 10, height: 10, borderRadius: 5, background: color(i), marginRight: 6 }} />{r.name}</b>
                {r.exceeds_capital && <span className="flag crit">exceeds capital</span>}
              </div>
              <div className="tiny muted mono">{r.legs.map(legText).join(" · ")}</div>
              <div className="stats three mt">
                <Stat k="Expected P&L" v={money(r.expected_pnl, 0, true)} tone={r.expected_pnl} h={`RoC ${pct(r.expected_roc, 1, true)}`} />
                <Stat k="POP (your view)" v={pct(r.pop_expectation)} h={`mkt-implied ${pct(r.pop_risk_neutral)}`} />
                <Stat k="Capital" v={money(r.capital_required, 0)} />
                <Stat k="Max profit" v={r.unlimited_profit ? <span className="pos">Unlimited</span> : money(r.max_profit, 0)} />
                <Stat k="Max loss" v={r.unlimited_loss ? <span className="unlimited">UNLIMITED</span> : <span className="neg">{money(r.max_loss, 0)}</span>} />
                <Stat k="5% worst (ES)" v={<span className="neg">{money(r.mc.expected_shortfall_5, 0)}</span>} h={`P5 ${money(r.mc.p5, 0)}`} />
              </div>
            </div>
          ))}
          <div className="card">
            <h2>Payoff at expiration</h2>
            <MultiLine data={curve} xKey="x" xType="number" height={230} refY={0} xFmt={(v: number) => num(v, 0)} yFmt={(v) => money(v, 0)}
              lines={res.results.map((r: any, i: number) => ({ key: r.name, name: r.name, color: color(i) }))} />
          </div>
          <div className="card">
            <h2>Rankings</h2>
            {Object.entries(res.rankings).map(([k, v]: any) => (
              <div key={k} className="kv"><span className="sec">{RANK_LABELS[k] || k}</span><span className="small" style={{ textAlign: "right" }}>{v.slice(0, 3).join(", ")}</span></div>
            ))}
            <div className="muted tiny mt">{res.notes.join(" ")}</div>
          </div>
        </>
      )}
    </div>
  );
}
