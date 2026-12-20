import { useEffect, useState } from "react";
import { Card, ErrorBox, Loading, NumIn, PctIn, Seg, Stat, Warnings } from "../components/ui";
import { heat, Histogram } from "../components/charts";
import { api } from "../lib/api";
import { useApp } from "../lib/store";
import { cls, money, num, pct } from "../lib/format";

export function RiskTab({ accountId }: { accountId: number }) {
  const [bench, setBench] = useState("SPY");
  const [horizon, setHorizon] = useState(1);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true); setErr(null);
    try { setRes(await api.get(`/accounts/${accountId}/risk`, { benchmark: bench, horizon, n: 10000 })); }
    catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  useEffect(() => { setRes(null); }, [accountId]);
  const maxAbs = res?.stress ? Math.max(1, ...res.stress.rows.flatMap((r: any) => r.cells.map((c: any) => Math.abs(c.pnl)))) : 1;
  return (
    <div>
      <Card className="mb">
        <div className="row">
          <label className="f">Benchmark (for betas)<input value={bench} style={{ width: 90 }} onChange={(e) => setBench(e.target.value.toUpperCase())} /></label>
          <label className="f">VaR horizon<Seg value={horizon} onChange={setHorizon} options={[1, 5, 10, 21].map((d) => ({ value: d, label: `${d}d` }))} /></label>
          <button className="primary" style={{ alignSelf: "flex-end" }} disabled={busy} onClick={run}>{busy ? "Computing…" : "Analyse portfolio risk"}</button>
        </div>
        <div className="muted mt" style={{ fontSize: 11 }}>Uses ~1 year of daily history for volatilities, correlations and betas; historical scenarios fetch older windows (2018–2024).</div>
      </Card>
      <ErrorBox error={err} /><Loading on={busy} />
      {res?.empty && <div className="empty">{res.message}</div>}
      {res && !res.empty && (<>
        <Warnings items={res.warnings} />
        <Card className="mb">
          <div className="grid g6">
            <Stat label={`${res.benchmark}-equivalent shares`} value={num(res.beta_weighted.benchmark_equivalent_shares, 1)} hint="beta-weighted delta" />
            <Stat label="Beta-weighted $ delta" value={money(res.beta_weighted.dollar_beta_delta, 0, true)} hint={`${pct(res.beta_weighted.dollar_beta_delta / res.equity, 1, true)} of equity`} />
            {Object.entries(res.var).map(([h, v]: any) => (
              <Stat key={h} label={`${h}-day VaR 99% / ES`} value={`${money(v.levels["99%"].var_mc, 0)} / ${money(v.levels["99%"].es_mc, 0)}`}
                hint={`95%: ${money(v.levels["95%"].var_mc, 0)} · delta-normal 99%: ${money(v.levels["99%"].var_delta_normal, 0)}`} />
            ))}
          </div>
        </Card>
        <div className="grid g2 mb">
          <Card title={`Correlated stress — ${res.benchmark} moves, each underlying moves β × move`}>
            <table className="t"><thead><tr><th className="l">IV shift</th>{res.stress.moves.map((m: number) => <th key={m}>{pct(m, 0, true)}</th>)}</tr></thead>
              <tbody>{res.stress.rows.map((r: any) => (
                <tr key={r.iv_shift}><td className="l">{num(r.iv_shift * 100, 0, true)} pts</td>
                  {r.cells.map((c: any) => <td key={c.move} style={heat(c.pnl, maxAbs)} title={Object.entries(c.by_symbol).map(([k, v]: any) => `${k}: ${money(v, 0)}`).join("\n")}>{money(c.pnl, 0, true)}</td>)}</tr>))}</tbody></table>
          </Card>
          <Card title="Historical scenario replays">
            <div style={{ overflowX: "auto" }}><table className="t"><thead><tr><th className="l">Scenario / window</th><th>Underlying moves</th><th>IV change</th><th>Portfolio P&L</th><th>% equity</th></tr></thead>
              <tbody>{res.historical.map((h: any) => (
                <tr key={h.id}><td className="l txt">{h.name}<div className="muted" style={{ fontSize: 10 }}>{h.start} → {h.end}</div></td>
                  <td className="txt" title={Object.entries(h.return_source || {}).map(([k, v]) => `${k}: ${v}`).join("\n")}>{Object.entries(h.returns || {}).map(([k, v]: any) => `${k} ${pct(v, 1, true)}`).join(", ") || <span className="muted">{h.note}</span>}</td>
                  <td>{h.iv_relative_change === null ? <span className="muted">n/a</span> : pct(h.iv_relative_change, 0, true)}</td>
                  <td className={cls(h.pnl)}>{money(h.pnl, 0, true)}</td><td className={cls(h.pnl)}>{h.pnl === null ? "" : pct(h.pnl / res.equity, 1, true)}</td></tr>))}</tbody></table></div>
          </Card>
        </div>
        <div className="grid g2 mb">
          <Card title="Betas, volatilities and correlations">
            <table className="t"><thead><tr><th className="l">Underlying</th><th>β to {res.benchmark}</th><th>Realised vol</th><th>Delta (sh)</th>{res.stats.symbols.map((s: string) => <th key={s}>ρ {s}</th>)}</tr></thead>
              <tbody>{res.stats.symbols.map((s: string, i: number) => (
                <tr key={s}><td className="l">{s}</td><td>{num(res.betas[s] ?? (s === res.benchmark ? 1 : null), 2)}</td><td>{pct(res.stats.vol[s], 1)}</td><td>{num(res.delta_by_symbol[s], 1)}</td>
                  {res.stats.corr[i].map((c: number, j: number) => <td key={j}>{num(c, 2)}</td>)}</tr>))}</tbody></table>
            <div className="muted mt" style={{ fontSize: 11 }}>{res.stats.n_obs} daily observations, {res.stats.first} → {res.stats.last}.</div>
          </Card>
          <Card title={`Simulated ${horizon}-day P&L distribution (full repricing)`}>
            {res.var[String(horizon)] && <Histogram {...res.var[String(horizon)].histogram} splitAtZero refX={0} xFmt={(v) => money(v, 0)} height={220} />}
          </Card>
        </div>
        <div className="muted" style={{ fontSize: 11 }}>{res.notes.join(" ")}</div>
      </>)}
    </div>
  );
}

const LIMIT_FIELDS: [string, string, "pct" | "num"][] = [
  ["max_margin_utilization", "Max margin utilisation (collateral / equity)", "pct"],
  ["max_underlying_concentration", "Max concentration in one underlying", "pct"],
  ["max_loss_per_underlying_pct", "Max worst-case loss in one underlying", "pct"],
  ["max_abs_dollar_delta_pct", "Max |net dollar delta| / equity", "pct"],
  ["max_abs_vega_pct", "Max |net vega $/pt| / equity", "pct"],
  ["max_short_option_contracts", "Max short option contracts", "num"],
];

export function MarginLimitsTab({ accountId, pf, onChange }: { accountId: number; pf: any; onChange: () => void }) {
  const { refreshAccounts } = useApp();
  const st = pf.risk_limits;
  const [lim, setLim] = useState<any>(st?.limits || {});
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => { setLim(st?.limits || {}); }, [JSON.stringify(st?.limits)]); // eslint-disable-line
  const patch = async (settings: any) => {
    try { setErr(null); await api.patch(`/accounts/${accountId}`, { settings }); await refreshAccounts(); onChange(); setMsg("Saved."); setTimeout(() => setMsg(null), 2000); }
    catch (e: any) { setErr(e.message); }
  };
  const mode = pf.margin?.mode || "reg_t_strategy";
  return (
    <div>
      <ErrorBox error={err} />{msg && <div className="alert ok">{msg}</div>}
      <div className="grid g2 mb">
        <Card title="Margin method">
          <Seg value={mode} onChange={(m) => patch({ margin_mode: m })} options={[{ value: "reg_t_strategy", label: "Reg-T per strategy" },
            { value: "reg_t_pooled", label: "Reg-T pooled by underlying" }, { value: "portfolio", label: "Portfolio margin (approx.)" }]} />
          <div className="muted mt" style={{ fontSize: 11 }}>
            <b>Per strategy</b>: each strategy is margined alone (most conservative). <b>Pooled</b>: shares or long options in one strategy can cover
            shorts in another. <b>Portfolio margin</b>: all positions on an underlying are revalued over ±15% moves (−8%/+6% for broad index ETFs);
            requirement = largest cash loss, minimum $37.50 per contract. Approximation of CBOE/OCC TIMS — no house add-ons.</div>
          <table className="t mt"><thead><tr><th className="l">Underlying</th><th>Requirement</th><th>Worst scenario</th><th>Range</th></tr></thead>
            <tbody>{Object.entries(pf.margin?.by_underlying || {}).map(([s, v]: any) => (
              <tr key={s}><td className="l">{s}</td><td>{money(v.requirement, 0)}</td><td>{v.detail ? money(v.detail.worst_scenario_loss, 0) : "—"}</td>
                <td>{v.detail ? `${pct(v.detail.range[0], 0, true)} … ${pct(v.detail.range[1], 0, true)}` : "Reg-T rules"}</td></tr>))}
              <tr><td className="l"><b>Total</b></td><td><b>{money(pf.margin?.total, 0)}</b></td><td /><td /></tr></tbody></table>
        </Card>
        <Card title="Risk limits status" right={<span className={"badge " + (st?.enabled ? "q-realtime" : "q-unavailable")}>{st?.enabled ? "Enforced on new orders" : "Monitoring only"}</span>}>
          <table className="t"><thead><tr><th className="l">Limit</th><th>Current</th><th>Limit</th><th className="l">Status</th></tr></thead>
            <tbody>{(st?.rows || []).map((r: any) => (
              <tr key={r.key}><td className="l txt">{r.label}{r.detail && <div className="muted">{r.detail}</div>}</td>
                <td>{r.value === null ? (r.detail?.startsWith("UNLIMITED") ? <span className="unlimited">UNLIMITED</span> : "—") : r.key === "max_short_option_contracts" ? r.value : pct(r.value, 1)}</td>
                <td>{r.limit === null || r.limit === undefined ? <span className="muted">none</span> : r.key === "max_short_option_contracts" ? r.limit : pct(r.limit, 0)}</td>
                <td className="l">{r.limit === null || r.limit === undefined ? <span className="muted">—</span> : r.breach ? <span className="flag crit">BREACH</span> : <span className="pos">ok</span>}</td></tr>))}</tbody></table>
        </Card>
      </div>
      <Card title="Edit risk limits (this account)">
        <label className="chk mb"><input type="checkbox" checked={!!lim.enabled} onChange={(e) => setLim({ ...lim, enabled: e.target.checked })} />Enforce limits on every new order (orders that would breach a limit are rejected unless the account allows overrides)</label>
        <div className="row mt">
          {LIMIT_FIELDS.map(([k, label, kind]) => (
            <label key={k} className="f">{label}
              {kind === "pct" ? <PctIn value={lim[k]} step={5} onChange={(v) => setLim({ ...lim, [k]: v })} /> : <NumIn value={lim[k]} onChange={(v) => setLim({ ...lim, [k]: v })} />}
            </label>))}
        </div>
        <div className="muted mt" style={{ fontSize: 11 }}>Leave a field blank for no limit. Percentages are of account equity after the order.</div>
        <div className="row mt"><button className="primary" onClick={() => patch({ risk_limits: lim })}>Save limits</button></div>
      </Card>
    </div>
  );
}
