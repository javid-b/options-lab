import { useEffect, useMemo, useState } from "react";
import SymbolPicker from "../components/SymbolPicker";
import { Card, ErrorBox, Loading, NumIn, PctIn, Seg } from "../components/ui";
import { Histogram, MultiLine, SERIES } from "../components/charts";
import { api } from "../lib/api";
import { useApp, useAsync } from "../lib/store";
import { cls, legLabel, money, num, pct } from "../lib/format";

const PRESETS: Record<string, string[]> = {
  Bullish: ["long_call", "bull_call_spread", "short_put", "bull_put_spread", "synthetic_long", "long_stock"],
  Bearish: ["long_put", "bear_put_spread", "short_call", "bear_call_spread", "synthetic_short"],
  Neutral: ["iron_condor", "iron_butterfly", "short_strangle", "short_straddle", "call_butterfly", "call_calendar"],
  Volatile: ["long_straddle", "long_strangle", "call_ratio_spread", "put_ratio_spread"],
};

const RANK_LABELS: Record<string, string> = {
  highest_expected_return: "Highest expected return", lowest_max_loss: "Lowest maximum loss",
  highest_pop: "Highest probability of profit", best_risk_reward: "Best risk/reward", best_return_on_capital: "Best return on capital",
  lowest_capital: "Lowest capital requirement",
};

export default function StrategyComparison() {
  const { symbol, setSymbol, draft } = useApp();
  const templates = useAsync(() => api.get("/strategy/templates"), []);
  const exps = useAsync(() => api.get(`/market/expirations/${symbol}`), [symbol], !!symbol);
  const [front, setFront] = useState("");
  const [back, setBack] = useState("");
  const [selected, setSelected] = useState<string[]>(PRESETS.Bullish);
  const [includeDraft, setIncludeDraft] = useState(false);
  const [move, setMove] = useState<number | null>(0.10);
  const [hDays, setHDays] = useState<number | null>(null);
  const [vol, setVol] = useState<number | null>(null);
  const [ivChg, setIvChg] = useState<number | null>(0);
  const [capital, setCapital] = useState<number | null>(100000);
  const [n, setN] = useState(2000);
  const [seed, setSeed] = useState<number | null>(42);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [shown, setShown] = useState<string[]>([]);
  useEffect(() => {
    const l = exps.data?.data || [];
    if (l.length) {
      if (!l.find((e: any) => e.date === front)) setFront((l.find((e: any) => e.dte >= 25) || l[0]).date);
      if (!l.find((e: any) => e.date === back)) setBack((l.find((e: any) => e.dte >= 55) || l[l.length - 1]).date);
    }
  }, [exps.data]); // eslint-disable-line

  const run = async (save?: string) => {
    setBusy(true); setErr(null);
    try {
      const candidates: any[] = selected.map((t) => ({ template_id: t }));
      if (includeDraft && draft.legs.length && draft.symbol === symbol) candidates.push({ name: draft.name || "My draft", legs: draft.legs.map((l) => ({ ...l, entry_price: null })) });
      const r = await api.post("/compare", { symbol, expirations: [front, back].filter(Boolean), candidates, move: move ?? 0,
        horizon_days: hDays, volatility: vol, iv_change: ivChg ?? 0, capital: capital ?? 100000, n_paths: n, seed: seed ?? 42, save_as: save || null });
      setRes(r); setShown(r.results.map((x: any) => x.name));
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };

  const colorOf = (name: string) => SERIES[(res?.results.findIndex((r: any) => r.name === name) ?? 0) % 8];
  const curveData = useMemo(() => res ? res.price_grid.map((x: number, i: number) => {
    const row: any = { x };
    res.results.forEach((r: any) => { if (shown.includes(r.name)) row[r.name] = r.curve[i]; });
    return row;
  }) : [], [res, shown]);
  const scenData = res ? res.moves.map((m: number, i: number) => {
    const row: any = { m: pct(m, 0, true) };
    res.results.forEach((r: any) => { if (shown.includes(r.name)) row[r.name] = r.scenario_pnl[i]; });
    return row;
  }) : [];
  const timeData = res ? res.results[0].over_time.map((p: any, i: number) => {
    const row: any = { d: p.date };
    res.results.forEach((r: any) => { if (shown.includes(r.name)) row[r.name] = r.over_time[i].pnl; });
    return row;
  }) : [];
  const lines = (res?.results || []).filter((r: any) => shown.includes(r.name)).map((r: any) => ({ key: r.name, name: r.name, color: colorOf(r.name) }));

  return (
    <div>
      <div className="page-head"><div><h1>Strategy Comparison Laboratory</h1>
        <div className="sub">Compare strategies for the same market expectation, with identical inputs and identical simulated paths.</div></div></div>
      <Card className="mb">
        <div className="row mb">
          <label className="f">Underlying<SymbolPicker value={symbol} onPick={setSymbol} /></label>
          <label className="f">Expiration<select value={front} onChange={(e) => setFront(e.target.value)}>
            {(exps.data?.data || []).map((e: any) => <option key={e.date} value={e.date}>{e.date} ({e.dte}d)</option>)}</select></label>
          <label className="f">Back exp. (calendars)<select value={back} onChange={(e) => setBack(e.target.value)}>
            {(exps.data?.data || []).map((e: any) => <option key={e.date} value={e.date}>{e.date} ({e.dte}d)</option>)}</select></label>
          <label className="f">Expected move<PctIn value={move} onChange={setMove} /></label>
          <label className="f">Over (days)<NumIn value={hDays} onChange={setHDays} placeholder="to expiry" width={80} /></label>
          <label className="f">Volatility of outcome<PctIn value={vol} onChange={setVol} /></label>
          <label className="f">IV change at horizon<PctIn value={ivChg} onChange={setIvChg} /></label>
          <label className="f">Capital<NumIn value={capital} onChange={setCapital} width={110} /></label>
          <label className="f">MC paths<Seg value={n} onChange={setN} options={[500, 2000, 5000, 10000].map((v) => ({ value: v, label: v.toLocaleString() }))} /></label>
          <label className="f">Seed<NumIn value={seed} onChange={setSeed} width={70} /></label>
        </div>
        <div className="muted mb" style={{ fontSize: 11 }}>Blank volatility = current ATM implied vol. IV change is in percentage points (e.g. −5 = IV falls 5 points by the horizon).</div>
        <div className="row mb">
          <span className="sec">Quick sets:</span>
          {Object.keys(PRESETS).map((k) => <button key={k} className="small" onClick={() => setSelected(PRESETS[k])}>{k}</button>)}
          <label className="chk" style={{ marginLeft: 12 }}><input type="checkbox" checked={includeDraft} onChange={(e) => setIncludeDraft(e.target.checked)} disabled={!draft.legs.length || draft.symbol !== symbol} />
            Include my draft strategy {draft.legs.length ? `(${draft.legs.map(legLabel).join(", ")})` : ""}</label>
        </div>
        <div className="row" style={{ gap: 4 }}>
          {(templates.data || []).map((t: any) => (
            <button key={t.id} className={"small " + (selected.includes(t.id) ? "on" : "")}
              onClick={() => setSelected(selected.includes(t.id) ? selected.filter((x) => x !== t.id) : [...selected, t.id])}>{t.name}</button>
          ))}
        </div>
        <div className="row mt">
          <button className="primary" disabled={busy || !symbol || !front || (!selected.length && !includeDraft)} onClick={() => run()}>{busy ? "Comparing…" : `Compare ${selected.length + (includeDraft ? 1 : 0)} strategies`}</button>
          {res && <button onClick={() => { const nm = prompt("Save comparison as", `${symbol} ${pct(move, 0, true)} view`); if (nm) run(nm); }}>Save result</button>}
        </div>
      </Card>
      <ErrorBox error={err || exps.error} />
      <Loading on={busy} text="Pricing strategies and running identical simulations…" />
      {res && (
        <>
          <div className="alert info">Spot {money(res.inputs.spot)} · horizon {res.inputs.horizon} · expected move {pct(res.inputs.move, 1, true)} ·
            outcome volatility {pct(res.inputs.volatility, 1)} · IV change {num(res.inputs.iv_change * 100, 0, true)} pts · {res.inputs.n_paths} paths, seed {res.inputs.seed} ·
            entry at {res.inputs.model.toUpperCase()}-consistent natural prices with fee estimates.</div>
          <Card className="mb" title="Comparison table">
            <div className="scroll-x">
              <table className="t">
                <thead><tr><th className="l">Strategy</th><th>Premium (+credit/−debit)</th><th>Capital req.</th><th>Max profit</th><th>Max loss</th><th>Breakevens</th>
                  <th>POP (your view)</th><th>POP (risk-neutral)</th><th>Expected P&L</th><th>Expected ROC</th><th>MC P5</th><th>MC exp. shortfall 5%</th><th>Risk/reward</th></tr></thead>
                <tbody>{res.results.map((r: any) => (
                  <tr key={r.name}>
                    <td className="l txt"><span style={{ display: "inline-block", width: 10, height: 10, borderRadius: 5, background: colorOf(r.name), marginRight: 6 }} />{r.name}
                      {r.exceeds_capital && <span className="flag crit">exceeds capital</span>}
                      <div className="muted" style={{ fontSize: 10 }}>{r.legs.map(legLabel).join(" · ")}</div></td>
                    <td>{money(-r.net_premium, 0, true)}</td><td>{money(r.capital_required, 0)}</td>
                    <td>{r.unlimited_profit ? <span className="pos">Unlimited</span> : money(r.max_profit, 0)}</td>
                    <td>{r.unlimited_loss ? <span className="unlimited">UNLIMITED</span> : <span className="neg">{money(r.max_loss, 0)}</span>}</td>
                    <td>{r.breakevens.map((b: number) => num(b, 1)).join(" / ") || "—"}</td>
                    <td>{pct(r.pop_expectation)}</td><td className="muted">{pct(r.pop_risk_neutral)}</td>
                    <td className={cls(r.expected_pnl)}>{money(r.expected_pnl, 0, true)}</td>
                    <td className={cls(r.expected_roc)}>{pct(r.expected_roc, 1, true)}</td>
                    <td className={cls(r.mc.p5)}>{money(r.mc.p5, 0)}</td><td className="neg">{money(r.mc.expected_shortfall_5, 0)}</td>
                    <td>{num(r.risk_reward, 2)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
            <div className="muted mt" style={{ fontSize: 11 }}>{res.notes.join(" ")}</div>
          </Card>
          <div className="grid g3 mb">
            {Object.entries(res.rankings).map(([k, v]: any) => (
              <Card key={k} title={RANK_LABELS[k]}>
                <ol style={{ margin: 0, paddingLeft: 18 }}>{v.map((nm: string) => <li key={nm} style={{ marginBottom: 2 }}>{nm}</li>)}</ol>
              </Card>
            ))}
          </div>
          <Card className="mb" title="Show on charts" right={<div className="row" style={{ gap: 4 }}>
            {res.results.map((r: any) => <button key={r.name} className={"small " + (shown.includes(r.name) ? "on" : "")}
              onClick={() => setShown(shown.includes(r.name) ? shown.filter((x) => x !== r.name) : [...shown, r.name])}>{r.name}</button>)}</div>}>
            <div className="grid g2">
              <div><h3>P&L at horizon vs underlying price</h3>
                <MultiLine data={curveData} xKey="x" xType="number" lines={lines} refY={0} xFmt={(v) => num(v, 0)} yFmt={(v) => money(v, 0)} height={300} /></div>
              <div><h3>P&L for each price move (at horizon)</h3>
                <MultiLine data={scenData} xKey="m" lines={lines} refY={0} yFmt={(v) => money(v, 0)} height={300} /></div>
              <div><h3>Performance over time (price moves steadily to target)</h3>
                <MultiLine data={timeData} xKey="d" lines={lines} refY={0} yFmt={(v) => money(v, 0)} height={260} /></div>
              <div><h3>Sensitivity to IV (mid-horizon {res.results[0]?.iv_sensitivity_date}, price {num(res.results[0]?.iv_sensitivity_price, 2)})</h3>
                <table className="t"><thead><tr><th className="l">Strategy</th><th>IV −10 pts</th><th>IV unchanged</th><th>IV +10 pts</th><th>Vega now</th></tr></thead>
                  <tbody>{res.results.filter((r: any) => shown.includes(r.name)).map((r: any) => (
                    <tr key={r.name}><td className="l txt">{r.name}</td>
                      {["-10%", "+0%", "+10%"].map((k) => <td key={k} className={cls(r.iv_sensitivity[k])}>{money(r.iv_sensitivity[k], 0, true)}</td>)}
                      <td>{num(r.greeks.vega, 1)}</td></tr>))}</tbody></table>
              </div>
            </div>
          </Card>
          <Card title="Simulated P&L distributions (identical paths)">
            <div className="grid g3">
              {res.results.filter((r: any) => shown.includes(r.name)).map((r: any) => (
                <div key={r.name}><h3>{r.name}</h3>
                  <Histogram {...r.mc.histogram} splitAtZero refX={0} height={150} xFmt={(v) => money(v, 0)} />
                  <div className="sec" style={{ fontSize: 11 }}>MC mean {money(r.mc.mean_pnl, 0, true)} · POP {pct(r.mc.pop)} · worst {money(r.mc.worst, 0)} · P(loss &gt; 10% cap.) {pct(r.mc.prob_loss_gt_10pct_capital, 1)}</div>
                </div>
              ))}
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
