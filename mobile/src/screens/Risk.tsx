import { useState } from "react";
import { Histogram, heat } from "@shared/components/charts";
import { api } from "@shared/lib/api";
import { useApp, useAsync } from "@shared/lib/store";
import { Err, Loading, Seg, Stat, SymbolSearch, Warn, cls, money, num, pct } from "../ui";

export default function Risk() {
  const { accountId, account } = useApp();
  const meta = useAsync(() => api.get("/meta"), []);
  const pf = useAsync(() => api.get(`/accounts/${accountId}/portfolio`), [accountId], !!accountId);
  const [bench, setBench] = useState("SPY");
  const [horizon, setHorizon] = useState(1);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const n = Math.min(10000, meta.data?.limits?.max_mc_paths ?? 10000);
  const run = async () => {
    setBusy(true); setErr(null);
    try { setRes(await api.get(`/accounts/${accountId}/risk`, { benchmark: bench, horizon, n })); }
    catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const lim = pf.data?.risk_limits;
  const margin = pf.data?.margin;
  const maxAbs = res?.stress ? Math.max(1, ...res.stress.rows.flatMap((r: any) => r.cells.map((c: any) => Math.abs(c.pnl)))) : 1;
  const vh = res?.var?.[String(horizon)];
  return (
    <div>
      {lim && (
        <div className="card">
          <div className="row between mb"><h2 style={{ margin: 0 }}>Risk limits · {account?.name}</h2>
            <span className={"badge " + (lim.enabled ? "q-realtime" : "q-historical")}>{lim.enabled ? "enforced" : "monitoring"}</span></div>
          {(lim.rows || []).map((r: any) => {
            const isCount = r.key === "max_short_option_contracts";
            const val = r.value === null ? (r.detail?.startsWith("UNLIMITED") ? "UNLIMITED" : "—") : isCount ? r.value : pct(r.value, 1);
            const has = r.limit !== null && r.limit !== undefined;
            return (
              <div key={r.key} className="kv">
                <span className="sec small">{r.label}</span>
                <span className="small"><b className={r.breach ? "neg" : ""}>{val}</b>{has ? <span className="muted"> / {isCount ? r.limit : pct(r.limit, 0)} {r.breach ? "✗" : "✓"}</span> : <span className="muted"> · no limit</span>}</span>
              </div>
            );
          })}
          {margin && <div className="kv"><span className="sec small">Margin ({String(margin.mode).replace(/_/g, " ")})</span><b className="small mono">{money(margin.total, 0)}</b></div>}
          <div className="muted tiny mt">Limits and the margin method are edited in Settings (margin) and the desktop version (limits).</div>
        </div>
      )}
      <div className="card">
        <div className="col">
          <label className="f">Benchmark for betas<SymbolSearch value={bench} onPick={setBench} /></label>
          <label className="f">VaR horizon<Seg value={horizon} onChange={setHorizon} options={[1, 5, 10, 21].map((d) => ({ value: d, label: `${d}d` }))} /></label>
          <button className="primary block" disabled={busy || !accountId} onClick={run}>{busy ? "Computing…" : "Analyse portfolio risk"}</button>
          <div className="muted tiny">Uses about one year of daily history for volatilities, correlations and betas. Historical scenarios fetch older windows (2018–2024). On the free server this can take up to a minute.</div>
        </div>
      </div>
      <Err e={err || pf.error} />
      <Loading on={busy} />
      {res?.empty && <div className="card empty">{res.message}</div>}
      {res && !res.empty && (
        <>
          <Warn items={res.warnings} />
          <div className="card">
            <div className="stats">
              <Stat k={`${res.benchmark}-equivalent shares`} v={num(res.beta_weighted.benchmark_equivalent_shares, 1)} h="beta-weighted delta" />
              <Stat k="Beta-weighted $ delta" v={money(res.beta_weighted.dollar_beta_delta, 0, true)} h={`${pct(res.beta_weighted.dollar_beta_delta / res.equity, 1, true)} of equity`} />
            </div>
          </div>
          <div className="card">
            <h2>Value at Risk / Expected Shortfall</h2>
            {Object.entries(res.var).map(([h, v]: any) => (
              <div key={h} className="kv"><span className="sec">{h}-day 99% / 95%</span>
                <span className="small mono">VaR {money(v.levels["99%"].var_mc, 0)} / {money(v.levels["95%"].var_mc, 0)} · ES {money(v.levels["99%"].es_mc, 0)}</span></div>
            ))}
            <div className="muted tiny mt">Simulated with full option repricing (IV held constant). Delta-normal 99% at {horizon}d: {vh ? money(vh.levels["99%"].var_delta_normal, 0) : "—"}.</div>
            {vh && <><div className="mt" /><Histogram {...vh.histogram} splitAtZero refX={0} xFmt={(v) => money(v, 0)} height={160} /></>}
          </div>
          <div className="card">
            <h2>Stress: {res.benchmark} move × IV shift</h2>
            <div style={{ overflowX: "auto" }}>
              <table className="t">
                <thead><tr><th className="l">Move</th>{res.stress.rows.map((r: any) => <th key={r.iv_shift}>IV {num(r.iv_shift * 100, 0, true)}</th>)}</tr></thead>
                <tbody>{res.stress.moves.map((m: number, i: number) => (
                  <tr key={m}><td className="l">{pct(m, 0, true)}</td>
                    {res.stress.rows.map((r: any) => { const c = r.cells[i]; return <td key={r.iv_shift} style={heat(c.pnl, maxAbs)}>{money(c.pnl, 0, true)}</td>; })}</tr>
                ))}</tbody>
              </table>
            </div>
            <div className="muted tiny mt">Each underlying moves by its beta × the benchmark move; instantaneous revaluation.</div>
          </div>
          <div className="card">
            <h2>Historical scenario replays</h2>
            <div className="list">
              {res.historical.map((h: any) => (
                <div key={h.id} className="item">
                  <div><div className="t1 small">{h.name}</div>
                    <div className="t2">{h.start} → {h.end} · {Object.entries(h.returns || {}).map(([k, v]: any) => `${k} ${pct(v, 1, true)}`).join(", ") || h.note}
                      {h.iv_relative_change !== null && h.iv_relative_change !== undefined ? ` · IV ${pct(h.iv_relative_change, 0, true)}` : " · IV n/a"}</div></div>
                  <div className="r"><div className={"mono " + cls(h.pnl)}>{money(h.pnl, 0, true)}</div><div className="t2">{h.pnl === null ? "" : pct(h.pnl / res.equity, 1, true)}</div></div>
                </div>
              ))}
            </div>
          </div>
          <div className="card">
            <h2>Betas, volatility, delta</h2>
            {res.stats.symbols.map((s: string) => (
              <div key={s} className="kv"><span>{s}</span>
                <span className="small mono">β {num(res.betas[s] ?? (s === res.benchmark ? 1 : null), 2)} · vol {pct(res.stats.vol[s], 1)} · Δ {num(res.delta_by_symbol[s], 1)}</span></div>
            ))}
            <div className="muted tiny mt">{res.stats.n_obs} daily observations, {res.stats.first} → {res.stats.last}. {res.notes.join(" ")}</div>
          </div>
        </>
      )}
    </div>
  );
}
