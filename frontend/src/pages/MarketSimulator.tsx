import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import RegimeEditor, { defaultRegime, Regime, regimePayload } from "../components/RegimeEditor";
import { Card, ErrorBox, Loading, NumIn, PctIn, Seg, Stat, Tabs } from "../components/ui";
import { FanChart, Histogram, MultiLine, SERIES } from "../components/charts";
import { api } from "../lib/api";
import { useApp } from "../lib/store";
import { cls, legLabel, money, num, pct } from "../lib/format";

function AssetOverrides({ assets, onChange }: { assets: any[]; onChange: (a: any[]) => void }) {
  if (!assets.length) return null;
  const set = (i: number, k: string, v: any) => onChange(assets.map((a, j) => j === i ? { ...a, [k]: v } : a));
  return (
    <table className="t">
      <thead><tr><th className="l">Underlying</th><th>Start price</th><th>Initial ATM IV</th><th>Base realised vol</th><th>Dividend yield</th><th className="l">IV source</th></tr></thead>
      <tbody>{assets.map((a, i) => (
        <tr key={a.symbol}><td className="l">{a.symbol}</td>
          <td><NumIn value={a.spot} step={0.01} onChange={(v) => set(i, "spot", v)} /></td>
          <td><PctIn value={a.iv0} onChange={(v) => set(i, "iv0", v)} /></td>
          <td><PctIn value={a.base_vol} onChange={(v) => set(i, "base_vol", v)} /></td>
          <td><PctIn value={a.div} step={0.1} onChange={(v) => set(i, "div", v)} />{a.dividends?.length ? <div className="muted" style={{ fontSize: 10 }}>{a.dividends.length} ex-dates: {a.dividends.slice(0, 2).map((d: any) => `${d.date} $${d.amount}`).join(", ")}{a.dividends.length > 2 ? "…" : ""}</div> : null}</td>
          <td className="l txt muted">{a.iv_source}</td></tr>
      ))}</tbody>
    </table>
  );
}

export default function MarketSimulator() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") || "mc";
  return (
    <div>
      <div className="page-head"><div><h1>Market Simulator</h1>
        <div className="sub">Simulate future market regimes, Monte Carlo outcome distributions and fast-forward time on your positions.</div></div></div>
      <Tabs value={tab} onChange={(t) => setParams({ tab: t })} tabs={[{ id: "mc", label: "Monte Carlo" }, { id: "ff", label: "Fast-forward sessions" }]} />
      {tab === "mc" ? <MonteCarlo /> : <FastForward />}
    </div>
  );
}

// ================================================================= Monte Carlo
function MonteCarlo() {
  const { draft, accountId, account, refreshAccounts, setAccountId } = useApp();
  const [, setParams] = useSearchParams();
  const [source, setSource] = useState<"draft" | "account">(draft.legs.length ? "draft" : "account");
  const [regime, setRegime] = useState<Regime>(defaultRegime());
  const [n, setN] = useState(1000);
  const [seed, setSeed] = useState<number | null>(42);
  const [horizon, setHorizon] = useState("");
  const [assets, setAssets] = useState<any[]>([]);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [path, setPath] = useState(0);
  const [ivMode, setIvMode] = useState<"parallel" | "sticky_moneyness">("parallel");
  const [skew, setSkew] = useState<number | null>(0.1);
  const [termBeta, setTermBeta] = useState<number | null>(0.3);
  const [discreteDivs, setDiscreteDivs] = useState(true);
  const symbols = source === "draft" ? (draft.symbol ? [draft.symbol] : []) : [];

  useEffect(() => {
    if (source === "draft" && symbols.length) api.post("/sim/defaults", { symbols }).then(setAssets).catch(() => setAssets([]));
    else setAssets([]);
  }, [source, draft.symbol]); // eslint-disable-line

  const run = async (save?: string) => {
    setBusy(true); setErr(null);
    try {
      const body: any = { regime: regimePayload(regime), n_paths: n, seed: seed ?? 42, horizon: horizon || null,
        assets: assets.length ? assets : null, save_as: save || null, discrete_dividends: discreteDivs,
        iv_surface: { mode: ivMode, skew: skew ?? 0.1, term_beta: termBeta ?? 0 } };
      if (source === "draft") Object.assign(body, { symbol: draft.symbol, legs: draft.legs.map((l) => ({ ...l, entry_price: null })), account_id: accountId });
      else body.account_id = accountId;
      const r = await api.post("/sim/montecarlo", body);
      setRes(r); setPath(0);
      if (!assets.length) setAssets(r.config.assets);
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };

  const replay = async () => {
    if (!res) return;
    const sample = res.samples[path];
    try {
      const body: any = { name: `Path #${sample.path_index} · ${regime.preset}`, regime: regimePayload(regime), seed: seed ?? 42,
        path_index: sample.path_index, days: res.trading_days + 5, assets: res.config.assets, discrete_dividends: discreteDivs };
      if (source === "account") body.source_account_id = accountId;
      else { body.symbols = [draft.symbol]; body.starting_capital = res.capital; }
      const s = await api.post("/sim/sessions", body);
      if (source === "draft") {
        await api.post(`/accounts/${s.account_id}/orders`, { symbol: draft.symbol, name: draft.name || "Strategy",
          template_id: draft.template_id, legs: res.legs.map((l: any) => ({ ...l, entry_price: null })), acknowledge_unlimited: true });
      }
      await refreshAccounts();
      setParams({ tab: "ff", session: String(s.id) });
    } catch (e: any) { setErr(e.message); }
  };

  const st = res?.stats;
  const sym0 = res ? res.config.assets[0].symbol : "";
  const sample = res?.samples?.[path];
  return (
    <div>
      <Card className="mb">
        <div className="row mb">
          <label className="f">Simulate
            <Seg value={source} onChange={setSource} options={[{ value: "draft", label: `Draft strategy (${draft.symbol || "none"})` },
              { value: "account", label: `Positions in ${account?.name || "account"}` }]} />
          </label>
          <label className="f">Paths<Seg value={n} onChange={setN} options={[100, 1000, 5000, 10000, 50000].map((v) => ({ value: v, label: v.toLocaleString() }))} /></label>
          <label className="f">Random seed<NumIn value={seed} onChange={setSeed} width={80} /></label>
          <label className="f">Horizon<input type="date" value={horizon} onChange={(e) => setHorizon(e.target.value)} title="default: front expiration" /></label>
          <button className="primary" style={{ alignSelf: "flex-end" }} disabled={busy || (source === "draft" && !draft.legs.length)} onClick={() => run()}>{busy ? "Simulating…" : "Run Monte Carlo"}</button>
          {res && <button style={{ alignSelf: "flex-end" }} onClick={() => { const nm = prompt("Save result as", `${sym0} ${regime.preset} ${n} paths`); if (nm) run(nm); }}>Save result</button>}
        </div>
        {source === "draft" && draft.legs.length > 0 && <div className="sec mb" style={{ fontSize: 11 }}>{draft.legs.map(legLabel).join(" · ")}</div>}
        <RegimeEditor value={regime} onChange={setRegime} />
        <div className="row mt">
          <label className="f">Option IV dynamics<Seg value={ivMode} onChange={setIvMode} options={[{ value: "parallel", label: "Parallel shift" }, { value: "sticky_moneyness", label: "Sticky moneyness + term structure" }]} /></label>
          {ivMode === "sticky_moneyness" && <>
            <label className="f">Skew<NumIn value={skew} step={0.02} onChange={setSkew} width={65} /></label>
            <label className="f">Term beta<NumIn value={termBeta} step={0.1} onChange={setTermBeta} width={65} /></label></>}
          <label className="chk" style={{ alignSelf: "flex-end" }}><input type="checkbox" checked={discreteDivs} onChange={(e) => setDiscreteDivs(e.target.checked)} />Discrete dividends (projected ex-dates; price drops)</label>
        </div>
        <div className="muted" style={{ fontSize: 11 }}>Sticky moneyness: each option's IV follows a skewed surface as spot moves (puts drift along the skew), and short-dated IV reacts more to level changes ((30d/T)^β).</div>
        <div className="mt"><AssetOverrides assets={assets} onChange={setAssets} /></div>
      </Card>
      <ErrorBox error={err} />
      {busy && <Loading on text={`Simulating ${n.toLocaleString()} paths…`} />}
      {res && st && (
        <>
          <div className="alert info">{res.disclaimer} Basis: {res.basis}. Horizon {res.horizon} ({res.trading_days} trading days). Seed {res.config.seed}.</div>
          <Card className="mb">
            <div className="grid g6">
              <Stat label="Mean P&L" value={money(st.mean_pnl, 0, true)} tone={st.mean_pnl} hint={`± ${money(st.mean_pnl_std_error, 0)} (1 s.e.)`} />
              <Stat label="Median P&L" value={money(st.median_pnl, 0, true)} tone={st.median_pnl} />
              <Stat label="Prob. of profit" value={pct(st.probability_of_profit)} hint={`± ${pct(st.pop_std_error, 1)}`} />
              <Stat label="Prob. of loss" value={pct(st.probability_of_loss)} />
              <Stat label="Best / worst" value={<span><span className="pos">{money(st.best, 0)}</span> / <span className="neg">{money(st.worst, 0)}</span></span>} />
              <Stat label="Max drawdown (median / p95)" value={`${pct(st.max_drawdown_median)} / ${pct(st.max_drawdown_p95)}`} />
              <Stat label="P5 / P25" value={`${money(st.percentiles.p5, 0)} / ${money(st.percentiles.p25, 0)}`} />
              <Stat label="P75 / P95" value={`${money(st.percentiles.p75, 0)} / ${money(st.percentiles.p95, 0)}`} />
              <Stat label="P(loss > 10% capital)" value={pct(st.prob_loss_gt_10pct_capital, 2)} hint={`capital ${money(res.capital, 0)}`} />
              <Stat label="P(loss > 25% capital)" value={pct(st.prob_loss_gt_25pct_capital, 2)} />
              <Stat label="Expected return on capital" value={pct(st.expected_return_on_capital, 2, true)} tone={st.expected_return_on_capital} />
              <Stat label="Entry cost" value={money(res.entry_cost, 0)} hint={`fees ${money(res.fees)}`} />
            </div>
          </Card>
          <div className="grid g2 mb">
            <Card title="P&L distribution at horizon"><Histogram {...res.histograms.pnl} splitAtZero refX={0} xFmt={(v) => money(v, 0)} /></Card>
            <Card title={`${sym0} price distribution at horizon`}><Histogram {...res.histograms.underlying[sym0]} color="var(--series-1)" xFmt={(v) => num(v, 0)} refX={res.config.assets[0].spot} /></Card>
            <Card title="P&L over time (percentile fan)"><FanChart x={res.valuation_dates} bands={res.bands.pnl} yFmt={(v) => money(v, 0)} /></Card>
            <Card title={`${sym0} price paths (percentile fan)`}><FanChart x={res.valuation_dates} bands={res.bands.spot[sym0]} color="#00a888" yFmt={(v) => num(v, 2)} /></Card>
            <Card title="Portfolio value distribution"><Histogram {...res.histograms.portfolio_value} color="var(--series-7)" xFmt={(v) => money(v, 0)} /></Card>
            <Card title="Maximum drawdown distribution (% of equity)"><Histogram {...res.histograms.drawdown} color="var(--series-2)" xFmt={(v) => v.toFixed(1) + "%"} /></Card>
          </div>
          <div className="grid g2">
            <Card title="Contribution by leg (P&L at horizon)">
              <table className="t"><thead><tr><th className="l">Leg</th><th>Mean</th><th>Std dev</th><th>P5</th><th>P95</th></tr></thead>
                <tbody>{res.leg_contribution.map((l: any) => (
                  <tr key={l.leg}><td className="l txt">{l.description}</td><td className={cls(l.mean_pnl)}>{money(l.mean_pnl, 0, true)}</td>
                    <td>{money(l.std_pnl, 0)}</td><td>{money(l.p5, 0)}</td><td>{money(l.p95, 0)}</td></tr>
                ))}</tbody></table>
            </Card>
            <Card title="Individual path" right={<div className="row">
              <select value={path} onChange={(e) => setPath(Number(e.target.value))}>
                {res.samples.map((s: any, i: number) => <option key={i} value={i}>Path #{s.path_index} · P&L {money(s.final_pnl, 0, true)}</option>)}
              </select>
              <button className="primary small" onClick={replay}>Replay in fast-forward →</button></div>}>
              {sample && <MultiLine data={res.dates.map((d: string, i: number) => ({ d, spot: sample.spot[sym0][i] }))} xKey="d"
                lines={[{ key: "spot", name: sym0, color: "var(--series-3)" }]} yFmt={(v) => num(v, 2)} height={200} />}
              {sample && <div className="sec" style={{ fontSize: 11 }}>Final P&L {money(sample.final_pnl, 2, true)} · replaying uses the same seed and path index, so the market is identical.</div>}
            </Card>
          </div>
        </>
      )}
    </div>
  );
}

// ================================================================ Fast-forward
const SPEEDS = [1, 5, 10, 50, 100];

function FastForward() {
  const { accountId, account, accounts, refreshAccounts, setAccountId, setDraft, setSymbol } = useApp();
  const [params, setParams] = useSearchParams();
  const nav = useNavigate();
  const [sessions, setSessions] = useState<any[]>([]);
  const sid = params.get("session") ? Number(params.get("session")) : null;
  const [detail, setDetail] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(5);
  const [events, setEvents] = useState<any[]>([]);
  const [jumpDate, setJumpDate] = useState("");
  // create form
  const paperAccounts = accounts.filter((a) => a.kind === "paper");
  const [src, setSrc] = useState<"account" | "empty">("account");
  const [srcAcct, setSrcAcct] = useState<number | null>(null);
  const [name, setName] = useState("What-if");
  const [syms, setSyms] = useState("");
  const [capital, setCapital] = useState<number | null>(100000);
  const [days, setDays] = useState<number | null>(63);
  const [seed, setSeed] = useState<number | null>(42);
  const [pathIdx, setPathIdx] = useState<number | null>(0);
  const [regime, setRegime] = useState<Regime>(defaultRegime());
  const [creating, setCreating] = useState(false);
  const busy = useRef(false);

  const loadSessions = () => api.get("/sim/sessions").then(setSessions).catch(() => undefined);
  useEffect(() => { loadSessions(); }, []);
  useEffect(() => { if (!srcAcct && paperAccounts.length) setSrcAcct(account?.kind === "paper" ? account.id : paperAccounts[0].id); }, [accounts]); // eslint-disable-line
  useEffect(() => {
    if (!sid) { setDetail(null); return; }
    api.get(`/sim/sessions/${sid}`).then((d) => { setDetail(d); setEvents((d.history || []).flatMap((h: any) => h.events || [])); }).catch((e) => setErr(e.message));
  }, [sid]);

  const step = async (n: number) => {
    if (!sid || busy.current) return;
    busy.current = true;
    try {
      const r = await api.post(`/sim/sessions/${sid}/step`, { n });
      setDetail(r.detail);
      if (r.events?.length) setEvents((e) => [...e, ...r.events]);
      if (r.at_end) setPlaying(false);
      if (r.at_end || n > 1) loadSessions();
    } catch (e: any) { setErr(e.message); setPlaying(false); } finally { busy.current = false; }
  };
  const jump = async (target: string, date?: string) => {
    if (!sid) return;
    try {
      const r = await api.post(`/sim/sessions/${sid}/jump`, { target, date });
      setDetail(r.detail);
      loadSessions();
      if (r.events?.length) setEvents((e) => [...e, ...r.events]);
    } catch (e: any) { setErr(e.message); }
  };
  useEffect(() => { if (!playing) loadSessions(); }, [playing]); // eslint-disable-line
  useEffect(() => {
    if (!playing) return;
    const interval = Math.max(200, 1000 / speed);
    const n = Math.max(1, Math.round((speed * interval) / 1000));
    const h = setInterval(() => step(n), interval);
    return () => clearInterval(h);
  }, [playing, speed, sid]); // eslint-disable-line

  const create = async () => {
    setCreating(true); setErr(null);
    try {
      const body: any = { name, regime: regimePayload(regime), days: days ?? 63, seed: seed ?? 42, path_index: pathIdx ?? 0,
        symbols: syms.split(/[\s,]+/).filter(Boolean) };
      if (src === "account") body.source_account_id = srcAcct; else body.starting_capital = capital;
      const s = await api.post("/sim/sessions", body);
      await refreshAccounts(); await loadSessions();
      setParams({ tab: "ff", session: String(s.id) });
    } catch (e: any) { setErr(e.message); } finally { setCreating(false); }
  };

  const pf = detail?.portfolio;
  const di = detail?.day_index ?? 0;
  const symbols = detail ? Object.keys(detail.path.spot) : [];
  const priceData = useMemo(() => detail ? detail.path.dates.map((d: string, i: number) => {
    const row: any = { d };
    symbols.forEach((s) => { row[s] = i <= di ? detail.path.spot[s][i] : null; row[s + "_iv"] = i <= di ? detail.path.iv[s][i] * 100 : null; });
    return row;
  }) : [], [detail]); // eslint-disable-line
  const eqData = (detail?.history || []).map((h: any) => ({ d: h.date, equity: h.equity, unrealized: h.unrealized, realized: h.realized }));

  return (
    <div>
      <div className="grid g3 mb">
        <Card title="Sessions" className="span1">
          {!sessions.length && <div className="muted">No sessions yet.</div>}
          <table className="t"><tbody>{sessions.map((s) => (
            <tr key={s.id} style={{ cursor: "pointer", background: s.id === sid ? "var(--surface-3)" : undefined }} onClick={() => setParams({ tab: "ff", session: String(s.id) })}>
              <td className="l txt">{s.name}<div className="muted">{s.symbols.join(", ")} · {s.regime}</div></td>
              <td>day {s.day_index}/{s.days}<div className="muted">{s.date}</div></td>
              <td><button className="small danger" onClick={async (e) => { e.stopPropagation(); if (confirm("Archive this session?")) { await api.del(`/sim/sessions/${s.id}`); loadSessions(); refreshAccounts(); if (s.id === sid) setParams({ tab: "ff" }); } }}>✕</button></td>
            </tr>))}</tbody></table>
        </Card>
        <Card title="New session" className="span2">
          <div className="row mb">
            <label className="f">Name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
            <label className="f">Start from<Seg value={src} onChange={setSrc} options={[{ value: "account", label: "Copy of account positions" }, { value: "empty", label: "Empty account" }]} /></label>
            {src === "account" ? <label className="f">Account<select value={srcAcct ?? ""} onChange={(e) => setSrcAcct(Number(e.target.value))}>
              {paperAccounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
              : <label className="f">Starting capital<NumIn value={capital} onChange={setCapital} width={110} /></label>}
            <label className="f">Extra symbols<input value={syms} placeholder="e.g. SPY QQQ" onChange={(e) => setSyms(e.target.value)} /></label>
            <label className="f">Trading days<NumIn value={days} onChange={setDays} width={70} /></label>
            <label className="f">Seed<NumIn value={seed} onChange={setSeed} width={70} /></label>
            <label className="f">Path #<NumIn value={pathIdx} onChange={setPathIdx} width={60} /></label>
            <button className="primary" style={{ alignSelf: "flex-end" }} disabled={creating} onClick={create}>{creating ? "Creating…" : "Start session"}</button>
          </div>
          <RegimeEditor value={regime} onChange={setRegime} />
          <p className="muted mt" style={{ fontSize: 11 }}>A session runs in its own simulation account (a sandbox). Your paper account is never changed by a simulated future.
            Copied positions are re-based at current marks.</p>
        </Card>
      </div>
      <ErrorBox error={err} />
      {detail && pf && (
        <>
          <Card className="mb">
            <div className="row">
              <b>{detail.name}</b>
              <span className="badge q-simulated">Simulated · seed {detail.seed} · path #{detail.path_index}</span>
              <span className="mono">Day {di} / {detail.path.dates.length - 1} · {detail.path.dates[di]}</span>
              <span style={{ flex: 1 }} />
              <button className={playing ? "on" : "primary"} disabled={detail.at_end} onClick={() => setPlaying(!playing)}>{playing ? "❚❚ Pause" : "▶ Play"}</button>
              <Seg value={speed} onChange={setSpeed} options={SPEEDS.map((s) => ({ value: s, label: s + "x" }))} />
              <button disabled={detail.at_end || playing} onClick={() => step(1)}>+1 day</button>
              <button disabled={detail.at_end || playing} onClick={() => step(5)}>+1 week</button>
              <button disabled={detail.at_end || playing} onClick={() => step(21)}>+1 month</button>
              <button disabled={detail.next_expiration_index === null || playing} onClick={() => jump("expiration")}>⏭ Next expiration</button>
              <input type="date" value={jumpDate} onChange={(e) => setJumpDate(e.target.value)} />
              <button disabled={!jumpDate || playing} onClick={() => jump("date", jumpDate)}>Jump</button>
              <button disabled={detail.at_end || playing} onClick={() => jump("end")}>End</button>
              <button disabled={playing} onClick={async () => { const d = await api.post(`/sim/sessions/${sid}/extend`, { days: 21 }); setDetail(d); }}>Extend +21d</button>
            </div>
            <div className="grid g6 mt">
              <Stat label="Equity" value={money(pf.account.equity, 0)} hint={`start ${money(pf.account.starting_capital, 0)}`} />
              <Stat label="Total P&L" value={money(pf.account.total_pnl, 0, true)} tone={pf.account.total_pnl} hint={pct(pf.account.total_return, 2, true)} />
              <Stat label="Realized / unrealized" value={<span><span className={cls(pf.account.realized_pnl)}>{money(pf.account.realized_pnl, 0)}</span> / <span className={cls(pf.account.unrealized_pnl)}>{money(pf.account.unrealized_pnl, 0)}</span></span>} />
              <Stat label="Cash / buying power" value={`${money(pf.account.cash, 0)} / ${money(pf.account.buying_power, 0)}`} hint={`reserved ${money(pf.account.cash_reserved, 0)}`} />
              <Stat label="Δ / Θ per day" value={`${num(pf.greeks.delta, 1)} / ${num(pf.greeks.theta, 2)}`} />
              <Stat label="Vega / Γ" value={`${num(pf.greeks.vega, 1)} / ${num(pf.greeks.gamma, 3)}`} />
            </div>
          </Card>
          <div className="grid g2 mb">
            <Card title="Underlying price (revealed up to today)">
              <MultiLine data={priceData} xKey="d" lines={symbols.map((s, i) => ({ key: s, name: s, color: SERIES[i % 8] }))} yFmt={(v) => num(v, 2)} height={220} />
            </Card>
            <Card title="Implied volatility level (ATM, %)">
              <MultiLine data={priceData} xKey="d" lines={symbols.map((s, i) => ({ key: s + "_iv", name: s + " IV", color: SERIES[i % 8] }))} yFmt={(v) => v.toFixed(1)} height={220} />
            </Card>
            <Card title="Account equity">
              <MultiLine data={eqData} xKey="d" lines={[{ key: "equity", name: "Equity", color: "var(--series-1)" }]} yFmt={(v) => money(v, 0)} height={200} />
            </Card>
            <Card title="Realized vs unrealized P&L">
              <MultiLine data={eqData} xKey="d" refY={0} lines={[{ key: "realized", name: "Realized", color: "var(--series-3)" }, { key: "unrealized", name: "Unrealized", color: "var(--series-2)" }]} yFmt={(v) => money(v, 0)} height={200} />
            </Card>
          </div>
          <div className="grid g3">
            <Card title="Positions (repriced each step)" className="span2" right={
              <button className="primary small" onClick={() => { setAccountId(detail.account_id); setSymbol(symbols[0]); setDraft({ symbol: symbols[0], legs: [] }); nav("/builder"); }}>
                Trade in this session →</button>}>
              <PositionsTable pf={pf} accountId={detail.account_id} onChange={async () => setDetail(await api.get(`/sim/sessions/${sid}`))} />
            </Card>
            <Card title="Events (expiration, exercise, assignment, dividends)">
              {!events.length && <div className="muted">No events yet.</div>}
              <table className="t"><tbody>{events.slice().reverse().map((e, i) => (
                <tr key={i}><td className="l">{e.date}</td><td className="l txt" title={e.reason || ""}>{e.event.replace(/_/g, " ")}{e.strike ? ` · ${e.side === "buy" ? "long" : "short"} ${e.quantity ?? ""} ${e.symbol ?? ""} ${e.strike} ${e.option_type}` : e.symbol ? ` ${e.symbol}` : ""}</td>
                  <td>{e.event === "dividend" ? `${money(e.cash_flow, 2, true)} (${num(e.amount, 2)}/sh)` : `@ ${num(e.settlement, 2)}`}{e.shares && e.event !== "dividend" ? ` · ${e.shares > 0 ? "+" : ""}${e.shares} sh` : ""}</td></tr>
              ))}</tbody></table>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}

export function PositionsTable({ pf, accountId, onChange }: { pf: any; accountId: number; onChange: () => void }) {
  const [err, setErr] = useState<string | null>(null);
  const act = async (fn: () => Promise<any>) => { try { setErr(null); await fn(); onChange(); } catch (e: any) { setErr(e.message); } };
  if (!pf.strategies.length) return <div className="muted">No open positions.</div>;
  return (
    <div className="scroll-x">
      <ErrorBox error={err} />
      <table className="t">
        <thead><tr><th className="l">Strategy / leg</th><th>Qty</th><th>Entry</th><th>Mark</th><th className="l">Data</th><th>IV</th><th>DTE</th>
          <th>Unrealized</th><th>Δ</th><th>Θ</th><th>Vega</th><th className="l">Flags</th><th /></tr></thead>
        <tbody>
          {pf.strategies.map((s: any) => [
            <tr key={"s" + s.id} style={{ background: "var(--surface-2)" }}>
              <td className="l txt"><b>{s.name}</b> <span className="muted">{s.underlying} @ {num(s.underlying_price, 2)}</span></td>
              <td /><td /><td>{money(s.market_value, 0)}</td><td /><td /><td />
              <td className={cls(s.unrealized)}>{money(s.unrealized, 0, true)}</td>
              <td>{num(s.greeks.delta, 1)}</td><td>{num(s.greeks.theta, 2)}</td><td>{num(s.greeks.vega, 1)}</td>
              <td className="l">{s.unlimited_loss && <span className="flag crit">unlimited loss</span>}</td>
              <td><button className="small danger" onClick={() => act(() => api.post(`/accounts/${accountId}/strategies/${s.id}/close`))}>Close all</button></td>
            </tr>,
            ...s.legs.map((l: any) => (
              <tr key={l.id}>
                <td className="l txt" style={{ paddingLeft: 20 }}>{l.side === "buy" ? "Long" : "Short"} {l.kind === "stock" ? "stock" : `${l.expiration} ${l.strike} ${l.option_type}`}</td>
                <td>{l.quantity}</td><td>{num(l.entry_price, 2)}</td><td>{num(l.mark, 2)}</td>
                <td className="l"><span className={"badge q-" + l.mark_quality}>{l.mark_quality}</span></td>
                <td>{pct(l.iv, 1)}</td><td>{l.dte ?? "—"}</td>
                <td className={cls(l.unrealized)}>{money(l.unrealized, 0, true)}</td>
                <td>{num(l.greeks.delta, 1)}</td><td>{num(l.greeks.theta, 2)}</td><td>{num(l.greeks.vega, 1)}</td>
                <td className="l">{l.flags.map((f: string) => <span key={f} className={"flag " + (f.includes("assignment") ? "crit" : "")}>{f.replace(/_/g, " ")}</span>)}</td>
                <td><button className="small" onClick={() => {
                  const q = prompt(`Close how many (max ${l.quantity})?`, String(l.quantity));
                  if (q) act(() => api.post(`/accounts/${accountId}/legs/${l.id}/close`, { quantity: Number(q) }));
                }}>Close</button></td>
              </tr>
            )),
          ])}
        </tbody>
      </table>
    </div>
  );
}
