import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { FanChart, Histogram, MultiLine, SERIES } from "@shared/components/charts";
import { api } from "@shared/lib/api";
import { useApp, useAsync } from "@shared/lib/store";
import { Err, Loading, NumField, Seg, Sheet, Stat, cls, legText, money, num, pct } from "../ui";

/** Regime request: preset id only; the server fills segments, shocks, IV dynamics and model from the preset. */
const regimeOf = (preset: string, corr: "historical" | number = 0.7) => ({ preset, model: "gbm", correlation: corr });

function PresetPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const presets = useAsync(() => api.get("/sim/regimes"), []);
  const p = (presets.data || []).find((x: any) => x.id === value);
  return (
    <label className="f">Market regime
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {(presets.data || []).filter((x: any) => x.id !== "custom").map((x: any) => <option key={x.id} value={x.id}>{x.name}</option>)}
      </select>
      {p?.description && <span className="muted tiny">{p.description}</span>}
    </label>
  );
}

export default function Simulate() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") || "mc";
  return (
    <div>
      <div className="card" style={{ padding: 8 }}>
        <Seg value={tab} onChange={(t) => setParams({ tab: t })} options={[{ value: "mc", label: "Monte Carlo" }, { value: "ff", label: "Fast-forward" }]} />
      </div>
      {tab === "mc" ? <MonteCarlo /> : <FastForward />}
    </div>
  );
}

// ================================================================= Monte Carlo
function MonteCarlo() {
  const { draft, accountId, account, refreshAccounts } = useApp();
  const [, setParams] = useSearchParams();
  const meta = useAsync(() => api.get("/meta"), []);
  const maxPaths: number | null = meta.data?.limits?.max_mc_paths ?? null;
  const hasDraft = draft.legs.length > 0 && draft.legs.every((l) => l.kind === "stock" || (l.strike && l.expiration));
  const [source, setSource] = useState<"draft" | "account">(hasDraft ? "draft" : "account");
  const [preset, setPreset] = useState("gradual_bull");
  const [n, setN] = useState(1000);
  const [seed, setSeed] = useState<number | null>(42);
  const [ivMode, setIvMode] = useState<"parallel" | "sticky_moneyness">("parallel");
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [path, setPath] = useState(0);
  const pathOpts = [100, 1000, 5000, 10000, 50000].filter((v) => !maxPaths || v <= maxPaths);

  const run = async () => {
    setBusy(true); setErr(null);
    try {
      const body: any = { regime: regimeOf(preset), n_paths: n, seed: seed ?? 42, discrete_dividends: true,
        iv_surface: { mode: ivMode, skew: 0.1, term_beta: 0.3 } };
      if (source === "draft") Object.assign(body, { symbol: draft.symbol, legs: draft.legs.map((l) => ({ ...l, entry_price: null })), account_id: accountId });
      else body.account_id = accountId;
      setRes(await api.post("/sim/montecarlo", body)); setPath(0);
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };

  const replay = async () => {
    if (!res) return;
    const sample = res.samples[path];
    try {
      setErr(null);
      const body: any = { name: `Path #${sample.path_index} · ${preset}`, regime: regimeOf(preset), seed: seed ?? 42,
        path_index: sample.path_index, days: res.trading_days + 5, assets: res.config.assets, discrete_dividends: true };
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
      <div className="card">
        <div className="col">
          <label className="f">Simulate
            <Seg value={source} onChange={setSource} options={[{ value: "draft", label: "Draft strategy" }, { value: "account", label: "Account positions" }]} />
          </label>
          {source === "draft" && (hasDraft ? <div className="small mono">{draft.symbol}: {draft.legs.map(legText).join(" · ")}</div>
            : <div className="alert warn small">No complete draft strategy. Build one on the Trade tab, or simulate the account.</div>)}
          {source === "account" && <div className="small sec">All open positions in {account?.name}.</div>}
          <PresetPicker value={preset} onChange={setPreset} />
          <label className="f">Paths<Seg value={n} onChange={setN} options={pathOpts.map((v) => ({ value: v, label: v >= 1000 ? `${v / 1000}k` : String(v) }))} /></label>
          <div className="fields">
            <label className="f">Random seed<NumField value={seed} onChange={setSeed} /></label>
            <label className="f">Option IV
              <select value={ivMode} onChange={(e) => setIvMode(e.target.value as any)}>
                <option value="parallel">Parallel shift</option><option value="sticky_moneyness">Skew + term structure</option></select></label>
          </div>
          <button className="primary block" disabled={busy || (source === "draft" && !hasDraft)} onClick={run}>{busy ? `Simulating ${n.toLocaleString()} paths…` : "Run Monte Carlo"}</button>
          <div className="muted tiny">Horizon: front expiration of the strategy. Real-world price paths from the regime; options repriced with the risk-neutral model at each simulated price and IV. Same seed = same result.</div>
        </div>
      </div>
      <Err e={err} />
      {res && st && (
        <>
          <div className="alert info small">{res.disclaimer} Horizon {res.horizon} ({res.trading_days} trading days) · seed {res.config.seed} · basis {res.basis}.</div>
          <div className="card">
            <div className="stats">
              <Stat k="Mean P&L" v={money(st.mean_pnl, 0, true)} tone={st.mean_pnl} h={`± ${money(st.mean_pnl_std_error, 0)} (1 s.e.)`} />
              <Stat k="Median P&L" v={money(st.median_pnl, 0, true)} tone={st.median_pnl} />
              <Stat k="Prob. of profit" v={pct(st.probability_of_profit)} h={`± ${pct(st.pop_std_error, 1)}`} />
              <Stat k="Prob. of loss" v={pct(st.probability_of_loss)} />
              <Stat k="Best" v={<span className="pos">{money(st.best, 0)}</span>} />
              <Stat k="Worst" v={<span className="neg">{money(st.worst, 0)}</span>} />
              <Stat k="P5 / P95" v={`${money(st.percentiles.p5, 0)} / ${money(st.percentiles.p95, 0)}`} />
              <Stat k="Max drawdown" v={`${pct(st.max_drawdown_median)} med.`} h={`p95 ${pct(st.max_drawdown_p95)}`} />
              <Stat k="P(loss > 10% capital)" v={pct(st.prob_loss_gt_10pct_capital, 2)} h={`capital ${money(res.capital, 0)}`} />
              <Stat k="Expected return on capital" v={pct(st.expected_return_on_capital, 2, true)} tone={st.expected_return_on_capital} />
            </div>
          </div>
          <div className="card"><h2>P&L at horizon</h2><Histogram {...res.histograms.pnl} splitAtZero refX={0} xFmt={(v) => money(v, 0)} height={180} /></div>
          <div className="card"><h2>P&L over time (percentiles)</h2><FanChart x={res.valuation_dates} bands={res.bands.pnl} yFmt={(v) => money(v, 0)} height={200} /></div>
          <div className="card"><h2>{sym0} price paths</h2><FanChart x={res.valuation_dates} bands={res.bands.spot[sym0]} color="#00a888" yFmt={(v) => num(v, 0)} height={200} /></div>
          <div className="card"><h2>{sym0} price at horizon</h2><Histogram {...res.histograms.underlying[sym0]} xFmt={(v) => num(v, 0)} refX={res.config.assets[0].spot} height={160} /></div>
          <div className="card">
            <h2>Contribution by leg</h2>
            <div className="list">
              {res.leg_contribution.map((l: any) => (
                <div key={l.leg} className="item"><div><div className="t1 small">{l.description}</div><div className="t2">P5 {money(l.p5, 0)} · P95 {money(l.p95, 0)} · σ {money(l.std_pnl, 0)}</div></div>
                  <div className={"r mono " + cls(l.mean_pnl)}>{money(l.mean_pnl, 0, true)}</div></div>
              ))}
            </div>
          </div>
          <div className="card">
            <h2>Individual path</h2>
            <select value={path} onChange={(e) => setPath(Number(e.target.value))}>
              {res.samples.map((s: any, i: number) => <option key={i} value={i}>Path #{s.path_index} · final P&L {money(s.final_pnl, 0, true)}</option>)}
            </select>
            {sample && <MultiLine data={res.dates.map((d: string, i: number) => ({ d, spot: sample.spot[sym0][i] }))} xKey="d" height={180}
              lines={[{ key: "spot", name: sym0, color: "var(--series-3)" }]} yFmt={(v) => num(v, 0)} xFmt={(v: string) => v.slice(5)} />}
            <button className="block mt" onClick={replay}>Replay this path day by day →</button>
            <div className="muted tiny mt">Creates a fast-forward session with the same seed and path, so the market is identical. Your paper account is not changed.</div>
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
  const sid = params.get("session") ? Number(params.get("session")) : null;
  const [sessions, setSessions] = useState<any[]>([]);
  const [detail, setDetail] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(5);
  const [events, setEvents] = useState<any[]>([]);
  const [showNew, setShowNew] = useState(false);
  const [legAct, setLegAct] = useState<any>(null);
  const busy = useRef(false);

  const loadSessions = () => api.get("/sim/sessions").then(setSessions).catch(() => undefined);
  useEffect(() => { loadSessions(); }, []);
  useEffect(() => {
    setPlaying(false);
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
    } catch (e: any) { setErr(e.message); setPlaying(false); } finally { busy.current = false; }
  };
  const jump = async (target: string) => {
    if (!sid) return;
    try {
      const r = await api.post(`/sim/sessions/${sid}/jump`, { target });
      setDetail(r.detail);
      if (r.events?.length) setEvents((e) => [...e, ...r.events]);
    } catch (e: any) { setErr(e.message); }
  };
  useEffect(() => { if (!playing) loadSessions(); }, [playing]); // eslint-disable-line
  useEffect(() => {
    if (!playing) return;
    const interval = Math.max(250, 1000 / speed);
    const n = Math.max(1, Math.round((speed * interval) / 1000));
    const h = setInterval(() => step(n), interval);
    return () => clearInterval(h);
  }, [playing, speed, sid]); // eslint-disable-line
  const reload = async () => { if (sid) setDetail(await api.get(`/sim/sessions/${sid}`)); };
  const act = async (fn: () => Promise<any>) => { try { setErr(null); await fn(); await reload(); } catch (e: any) { setErr(e.message); } };

  const pf = detail?.portfolio;
  const di = detail?.day_index ?? 0;
  const symbols: string[] = detail ? Object.keys(detail.path.spot) : [];
  const priceData = useMemo(() => detail ? detail.path.dates.map((d: string, i: number) => {
    const row: any = { d };
    symbols.forEach((s) => { row[s] = i <= di ? detail.path.spot[s][i] : null; });
    return row;
  }) : [], [detail]); // eslint-disable-line
  const eqData = (detail?.history || []).map((h: any) => ({ d: h.date, equity: h.equity }));

  if (!sid) return (
    <div>
      <Err e={err} />
      <div className="card">
        <div className="row between mb"><h2 style={{ margin: 0 }}>Sessions</h2><button className="sm primary" onClick={() => setShowNew(true)}>New session</button></div>
        {!sessions.length && <div className="empty">No sessions yet. A session copies your positions into a sandbox account and moves the market forward day by day.</div>}
        <div className="list">
          {sessions.map((s) => (
            <div key={s.id} className="item" onClick={() => setParams({ tab: "ff", session: String(s.id) })}>
              <div><div className="t1">{s.name}</div><div className="t2">{s.symbols.join(", ")} · {s.regime}</div></div>
              <div className="r"><div className="mono small">day {s.day_index}/{s.days}</div><div className="t2">{s.date}</div></div>
            </div>
          ))}
        </div>
      </div>
      <NewSession open={showNew} onClose={() => setShowNew(false)} accounts={accounts} account={account}
        onCreated={async (id) => { setShowNew(false); await refreshAccounts(); await loadSessions(); setParams({ tab: "ff", session: String(id) }); }} />
    </div>
  );

  return (
    <div>
      <button className="sm ghost mb" onClick={() => setParams({ tab: "ff" })}>‹ All sessions</button>
      <Err e={err} />
      <Loading on={!detail} />
      {detail && pf && (
        <>
          <div className="card">
            <div className="row between"><b>{detail.name}</b><span className="badge q-simulated">Simulated</span></div>
            <div className="small sec">seed {detail.seed} · path #{detail.path_index} · day {di}/{detail.path.dates.length - 1} · <b className="mono">{detail.path.dates[di]}</b></div>
            <div className="row mt">
              <button className={"grow " + (playing ? "" : "primary")} disabled={detail.at_end} onClick={() => setPlaying(!playing)}>{playing ? "❚❚ Pause" : "▶ Play"}</button>
              <div style={{ flex: 2 }}><Seg value={speed} onChange={setSpeed} options={SPEEDS.map((s) => ({ value: s, label: s + "x" }))} /></div>
            </div>
            <div className="row mt">
              <button className="sm grow" disabled={detail.at_end || playing} onClick={() => step(1)}>+1 day</button>
              <button className="sm grow" disabled={detail.at_end || playing} onClick={() => step(5)}>+1 week</button>
              <button className="sm grow" disabled={detail.at_end || playing} onClick={() => step(21)}>+1 month</button>
            </div>
            <div className="row mt">
              <button className="sm grow" disabled={detail.next_expiration_index === null || playing} onClick={() => jump("expiration")}>⏭ Next expiry</button>
              <button className="sm grow" disabled={detail.at_end || playing} onClick={() => jump("end")}>End</button>
              <button className="sm grow" disabled={playing} onClick={() => act(async () => { await api.post(`/sim/sessions/${sid}/extend`, { days: 21 }); })}>+21d horizon</button>
            </div>
          </div>
          <div className="card">
            <div className="stats">
              <Stat k="Equity" v={money(pf.account.equity, 0)} h={`start ${money(pf.account.starting_capital, 0)}`} />
              <Stat k="Total P&L" v={money(pf.account.total_pnl, 0, true)} tone={pf.account.total_pnl} h={pct(pf.account.total_return, 2, true)} />
              <Stat k="Realized" v={money(pf.account.realized_pnl, 0, true)} tone={pf.account.realized_pnl} />
              <Stat k="Unrealized" v={money(pf.account.unrealized_pnl, 0, true)} tone={pf.account.unrealized_pnl} />
              <Stat k="Cash" v={money(pf.account.cash, 0)} h={`reserved ${money(pf.account.cash_reserved, 0)}`} />
              <Stat k="Δ / Θ per day" v={`${num(pf.greeks.delta, 1)} / ${num(pf.greeks.theta, 2)}`} />
            </div>
          </div>
          <div className="card"><h2>Underlying (revealed to today)</h2>
            <MultiLine data={priceData} xKey="d" height={190} lines={symbols.map((s, i) => ({ key: s, name: s, color: SERIES[i % 8] }))} yFmt={(v) => num(v, 0)} xFmt={(v: string) => v.slice(5)} /></div>
          <div className="card"><h2>Account equity</h2>
            <MultiLine data={eqData} xKey="d" height={170} lines={[{ key: "equity", name: "Equity", color: "var(--series-1)" }]} yFmt={(v) => money(v, 0)} xFmt={(v: string) => v.slice(5)} /></div>
          <div className="card">
            <div className="row between mb"><h2 style={{ margin: 0 }}>Positions</h2>
              <button className="sm" onClick={() => { setAccountId(detail.account_id); setSymbol(symbols[0]); setDraft({ symbol: symbols[0], legs: [] }); nav("/trade"); }}>Trade in session →</button></div>
            {!pf.strategies.length && <div className="empty">No open positions.</div>}
            {pf.strategies.map((s: any) => (
              <div key={s.id} className="card flat">
                <div className="row between"><b className="small">{s.name}</b><span className={"mono " + cls(s.unrealized)}>{money(s.unrealized, 0, true)}</span></div>
                <div className="list">
                  {s.legs.map((l: any) => (
                    <div key={l.id} className="item" onClick={() => setLegAct(l)}>
                      <div><div className="t1 mono small">{legText(l)}</div>
                        <div className="t2">mark {num(l.mark)} · {l.dte ?? "—"}d · Δ {num(l.greeks.delta, 1)}</div>
                        <div>{l.flags.map((f: string) => <span key={f} className={"flag " + (f.includes("assignment") ? "crit" : "")}>{f.replace(/_/g, " ")}</span>)}</div></div>
                      <div className={"r mono " + cls(l.unrealized)}>{money(l.unrealized, 0, true)}</div>
                    </div>
                  ))}
                </div>
                <button className="sm danger block mt" onClick={() => act(() => api.post(`/accounts/${detail.account_id}/strategies/${s.id}/close`))}>Close strategy</button>
              </div>
            ))}
          </div>
          <div className="card">
            <h2>Events</h2>
            {!events.length && <div className="empty">No expirations, assignments or dividends yet.</div>}
            <div className="list">
              {events.slice().reverse().map((e, i) => (
                <div key={i} className="item"><div><div className="t1 small">{e.event.replace(/_/g, " ")}{e.strike ? ` · ${e.side === "buy" ? "long" : "short"} ${e.quantity ?? ""} ${e.symbol ?? ""} ${e.strike} ${e.option_type}` : e.symbol ? ` ${e.symbol}` : ""}</div><div className="t2">{e.date}{e.reason ? ` · ${e.reason}` : ""}</div></div>
                  <div className="r small mono">{e.event === "dividend" ? money(e.cash_flow, 2, true) : `@ ${num(e.settlement, 2)}`}{e.shares && e.event !== "dividend" ? ` · ${e.shares > 0 ? "+" : ""}${e.shares} sh` : ""}</div></div>
              ))}
            </div>
          </div>
          <button className="danger block" onClick={async () => { await api.del(`/sim/sessions/${sid}`); await refreshAccounts(); await loadSessions(); setParams({ tab: "ff" }); }}>Archive session</button>
        </>
      )}
      <Sheet open={!!legAct} onClose={() => setLegAct(null)} title={legAct ? legText(legAct) : ""}>
        {legAct && <div className="col">
          <div className="small sec">Close at the simulated market (bid/ask from the session's model).</div>
          <button className="primary" onClick={() => { const l = legAct; setLegAct(null); act(() => api.post(`/accounts/${detail.account_id}/legs/${l.id}/close`, { quantity: l.quantity })); }}>Close all {legAct.quantity}</button>
          <button onClick={() => setLegAct(null)}>Cancel</button>
        </div>}
      </Sheet>
    </div>
  );
}

function NewSession({ open, onClose, accounts, account, onCreated }: { open: boolean; onClose: () => void; accounts: any[]; account: any; onCreated: (id: number) => void }) {
  const paper = accounts.filter((a) => a.kind === "paper");
  const [src, setSrc] = useState<"account" | "empty">("account");
  const [srcAcct, setSrcAcct] = useState<number | null>(null);
  const [name, setName] = useState("What-if");
  const [syms, setSyms] = useState("");
  const [capital, setCapital] = useState<number | null>(100000);
  const [days, setDays] = useState<number | null>(63);
  const [seed, setSeed] = useState<number | null>(42);
  const [preset, setPreset] = useState("gradual_bull");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (!srcAcct && paper.length) setSrcAcct(account?.kind === "paper" ? account.id : paper[0].id); }, [accounts]); // eslint-disable-line
  const create = async () => {
    setBusy(true); setErr(null);
    try {
      const body: any = { name, regime: regimeOf(preset), days: days ?? 63, seed: seed ?? 42, path_index: 0,
        symbols: syms.split(/[\s,]+/).filter(Boolean).map((s) => s.toUpperCase()) };
      if (src === "account") body.source_account_id = srcAcct; else body.starting_capital = capital;
      const s = await api.post("/sim/sessions", body);
      onCreated(s.id);
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  return (
    <Sheet open={open} onClose={onClose} title="New fast-forward session">
      <div className="col">
        <Err e={err} />
        <label className="f">Name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
        <Seg value={src} onChange={setSrc} options={[{ value: "account", label: "Copy account positions" }, { value: "empty", label: "Empty account" }]} />
        {src === "account"
          ? <label className="f">Account<select value={srcAcct ?? ""} onChange={(e) => setSrcAcct(Number(e.target.value))}>{paper.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
          : <label className="f">Starting capital<NumField value={capital} onChange={setCapital} /></label>}
        <label className="f">Extra symbols<input value={syms} placeholder="e.g. SPY QQQ" autoCapitalize="characters" onChange={(e) => setSyms(e.target.value)} /></label>
        <PresetPicker value={preset} onChange={setPreset} />
        <div className="fields">
          <label className="f">Trading days<NumField value={days} onChange={setDays} /></label>
          <label className="f">Seed<NumField value={seed} onChange={setSeed} /></label>
        </div>
        <button className="primary" disabled={busy} onClick={create}>{busy ? "Creating…" : "Start session"}</button>
        <div className="muted tiny">The session runs in its own simulation account. Your paper account is never changed by a simulated future. Copied positions are re-based at current marks.</div>
      </div>
    </Sheet>
  );
}
