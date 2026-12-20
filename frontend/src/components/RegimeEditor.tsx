import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { NumIn, PctIn, Seg } from "./ui";

export type Regime = { preset: string; segments: any[]; shocks: any[]; iv_dynamics: any;
  model: "gbm" | "heston" | "regime_switching"; heston: any; correlation: number | "historical"; markov?: any };

export const defaultRegime = (): Regime => ({ preset: "gradual_bull", segments: [], shocks: [], iv_dynamics: {}, model: "gbm",
  heston: { kappa: 3, xi: 0.6, rho: -0.7 }, correlation: 0.7 });

/** Edits a market regime. Segments/shocks are pre-filled from the preset and fully editable. */
export default function RegimeEditor({ value, onChange }: { value: Regime; onChange: (r: Regime) => void }) {
  const [presets, setPresets] = useState<any[]>([]);
  const [adv, setAdv] = useState(false);
  useEffect(() => { api.get("/sim/regimes").then(setPresets).catch(() => undefined); }, []);
  useEffect(() => {
    if (presets.length && !value.segments.length) applyPreset(value.preset);
  }, [presets]); // eslint-disable-line
  const applyPreset = (id: string) => {
    const p = presets.find((x) => x.id === id);
    if (!p) return;
    onChange({ ...value, preset: id, segments: p.segments.map((s: any) => ({ ...s })), shocks: p.shocks.map((s: any) => ({ ...s })),
      iv_dynamics: { ...p.iv_dynamics }, model: p.model || (value.model === "regime_switching" ? "gbm" : value.model),
      markov: p.markov ? JSON.parse(JSON.stringify(p.markov)) : value.markov });
  };
  const p = presets.find((x) => x.id === value.preset);
  const setSeg = (i: number, k: string, v: any) => onChange({ ...value, segments: value.segments.map((s, j) => j === i ? { ...s, [k]: v } : s) });
  const setShock = (i: number, k: string, v: any) => onChange({ ...value, shocks: value.shocks.map((s, j) => j === i ? { ...s, [k]: v } : s) });
  const ivd = value.iv_dynamics || {};
  return (
    <div className="col">
      <div className="row">
        <label className="f">Market environment
          <select value={value.preset} onChange={(e) => applyPreset(e.target.value)}>
            {presets.map((x, i) => <option key={x.id} value={x.id}>{i + 1}. {x.name}</option>)}
          </select>
        </label>
        <label className="f">Path model
          <Seg value={value.model} onChange={(m) => onChange({ ...value, model: m, markov: value.markov || presets.find((x) => x.id === "markov_switching")?.markov })}
            options={[{ value: "gbm", label: "GBM + jumps" }, { value: "heston", label: "Heston stoch. vol" }, { value: "regime_switching", label: "Markov regime switching" }]} />
        </label>
        <label className="f">Correlation between underlyings
          <span className="row" style={{ gap: 4 }}>
            <label className="chk"><input type="checkbox" checked={value.correlation === "historical"} onChange={(e) => onChange({ ...value, correlation: e.target.checked ? "historical" : 0.7 })} />historical</label>
            {value.correlation !== "historical" && <NumIn value={value.correlation as number} step={0.05} min={-0.99} max={0.99} onChange={(v) => onChange({ ...value, correlation: v ?? 0 })} width={70} />}
          </span></label>
        <button className="ghost small" style={{ alignSelf: "flex-end" }} onClick={() => setAdv(!adv)}>{adv ? "Hide" : "Edit"} assumptions</button>
      </div>
      {p && <div className="muted" style={{ fontSize: 12 }}>{p.description}</div>}
      <div className="sec" style={{ fontSize: 11 }}>
        {value.segments.map((s, i) => <span key={i}>Segment {i + 1}: {s.days ?? "rest"} days, drift {(s.mu * 100).toFixed(0)}%/yr, vol ×{s.vol_mult}, IV ×{s.iv_mult}{s.jump_intensity ? `, jumps ${s.jump_intensity}/yr` : ""}{s.mean_reversion ? `, mean reversion κ=${s.mean_reversion}` : ""}. </span>)}
        {value.shocks.map((s, i) => <span key={"s" + i}>Shock day {s.day}: price {(s.price_pct * 100).toFixed(0)}%, IV {(s.iv_pts * 100).toFixed(0)} pts. </span>)}
      </div>
      {value.model === "regime_switching" && value.markov && <MarkovEditor mk={value.markov} onChange={(mk) => onChange({ ...value, markov: mk })} />}
      {adv && (
        <div className="card" style={{ background: "var(--surface-2)" }}>
          <h3>Regime segments (real-world dynamics)</h3>
          <table className="t">
            <thead><tr><th className="l">#</th><th>Trading days</th><th>Expected return /yr</th><th>Realised vol ×</th><th>Target IV ×</th>
              <th>Jumps /yr</th><th>Jump mean</th><th>Jump std</th><th>Mean reversion κ</th><th /></tr></thead>
            <tbody>{value.segments.map((s, i) => (
              <tr key={i}><td className="l">{i + 1}</td>
                <td><NumIn value={s.days} placeholder="rest" onChange={(v) => setSeg(i, "days", v)} width={70} /></td>
                <td><PctIn value={s.mu} onChange={(v) => setSeg(i, "mu", v ?? 0)} /></td>
                <td><NumIn value={s.vol_mult} step={0.1} onChange={(v) => setSeg(i, "vol_mult", v ?? 1)} width={70} /></td>
                <td><NumIn value={s.iv_mult} step={0.1} onChange={(v) => setSeg(i, "iv_mult", v ?? 1)} width={70} /></td>
                <td><NumIn value={s.jump_intensity} step={1} onChange={(v) => setSeg(i, "jump_intensity", v ?? 0)} width={60} /></td>
                <td><PctIn value={s.jump_mean} onChange={(v) => setSeg(i, "jump_mean", v ?? 0)} width={60} /></td>
                <td><PctIn value={s.jump_std} onChange={(v) => setSeg(i, "jump_std", v ?? 0)} width={60} /></td>
                <td><NumIn value={s.mean_reversion} step={1} onChange={(v) => setSeg(i, "mean_reversion", v ?? 0)} width={60} /></td>
                <td><button className="small danger" disabled={value.segments.length < 2} onClick={() => onChange({ ...value, segments: value.segments.filter((_, j) => j !== i) })}>✕</button></td></tr>
            ))}</tbody>
          </table>
          <button className="small mt" onClick={() => onChange({ ...value, segments: [...value.segments, { days: null, mu: 0.08, vol_mult: 1, iv_mult: 1, jump_intensity: 0, jump_mean: 0, jump_std: 0, mean_reversion: 0 }] })}>+ Segment</button>
          <h3 className="mt">Shocks (deterministic gaps)</h3>
          <table className="t">
            <thead><tr><th className="l">#</th><th>Trading day</th><th>Price change</th><th>IV change (pts)</th><th /></tr></thead>
            <tbody>{value.shocks.map((s, i) => (
              <tr key={i}><td className="l">{i + 1}</td><td><NumIn value={s.day} min={1} onChange={(v) => setShock(i, "day", v ?? 1)} width={70} /></td>
                <td><PctIn value={s.price_pct} onChange={(v) => setShock(i, "price_pct", v ?? 0)} /></td>
                <td><PctIn value={s.iv_pts} onChange={(v) => setShock(i, "iv_pts", v ?? 0)} /></td>
                <td><button className="small danger" onClick={() => onChange({ ...value, shocks: value.shocks.filter((_, j) => j !== i) })}>✕</button></td></tr>
            ))}</tbody>
          </table>
          <button className="small mt" onClick={() => onChange({ ...value, shocks: [...value.shocks, { day: 1, price_pct: -0.05, iv_pts: 0.05 }] })}>+ Shock</button>
          <h3 className="mt">Implied-volatility dynamics {value.model === "heston" ? "(Heston: IV tracks √variance)" : ""}</h3>
          <div className="row">
            {value.model === "gbm" ? <>
              <label className="f">Mean-reversion speed κ<NumIn value={ivd.kappa} step={0.5} onChange={(v) => onChange({ ...value, iv_dynamics: { ...ivd, kappa: v ?? 0 } })} width={70} /></label>
              <label className="f">Vol of vol (proportional)<NumIn value={ivd.vol_of_vol} step={0.05} onChange={(v) => onChange({ ...value, iv_dynamics: { ...ivd, vol_of_vol: v ?? 0 } })} width={70} /></label>
              <label className="f">Spot–vol correlation<NumIn value={ivd.spot_vol_corr} step={0.05} min={-1} max={1} onChange={(v) => onChange({ ...value, iv_dynamics: { ...ivd, spot_vol_corr: v ?? 0 } })} width={70} /></label>
              <label className="f">IV jump beta<NumIn value={ivd.jump_iv_beta} step={0.1} onChange={(v) => onChange({ ...value, iv_dynamics: { ...ivd, jump_iv_beta: v ?? 0 } })} width={70} /></label>
            </> : <>
              <label className="f">κ (variance reversion)<NumIn value={value.heston.kappa} step={0.5} onChange={(v) => onChange({ ...value, heston: { ...value.heston, kappa: v ?? 3 } })} width={70} /></label>
              <label className="f">ξ (vol of variance)<NumIn value={value.heston.xi} step={0.05} onChange={(v) => onChange({ ...value, heston: { ...value.heston, xi: v ?? 0.6 } })} width={70} /></label>
              <label className="f">ρ (spot–variance corr.)<NumIn value={value.heston.rho} step={0.05} onChange={(v) => onChange({ ...value, heston: { ...value.heston, rho: v ?? -0.7 } })} width={70} /></label>
            </>}
          </div>
          <p className="muted mt" style={{ fontSize: 11 }}>These assumptions drive the REAL-WORLD movement of the underlying. Options are always repriced with the
            risk-neutral pricing model at the simulated price and implied volatility; the two are kept separate.</p>
        </div>
      )}
    </div>
  );
}

export function regimePayload(r: Regime) {
  return { preset: r.preset, segments: r.segments.length ? r.segments : null, shocks: r.segments.length ? r.shocks : null,
    iv_dynamics: r.iv_dynamics, model: r.model, heston: r.heston, correlation: r.correlation,
    markov: r.model === "regime_switching" ? r.markov : null };
}

function MarkovEditor({ mk, onChange }: { mk: any; onChange: (m: any) => void }) {
  const sts = mk.states || [];
  const P: number[][] = mk.transition || [];
  const setState = (i: number, k: string, v: any) => onChange({ ...mk, states: sts.map((s: any, j: number) => j === i ? { ...s, [k]: v } : s) });
  const setP = (i: number, j: number, v: number) => onChange({ ...mk, transition: P.map((row, a) => row.map((x, b) => (a === i && b === j ? v : x))) });
  const rowOk = (row: number[]) => Math.abs(row.reduce((a, b) => a + b, 0) - 1) < 1e-6;
  return (
    <div className="card" style={{ background: "var(--surface-2)" }}>
      <h3>Markov regimes (each state has its own drift, volatility, IV level and jumps)</h3>
      <div style={{ overflowX: "auto" }}><table className="t"><thead><tr><th className="l">State</th><th>Expected return /yr</th><th>Vol ×</th><th>IV ×</th><th>Jumps /yr</th><th>Jump mean</th>
        {sts.map((s: any, j: number) => <th key={j}>P(→{s.name}) per day</th>)}<th>Avg stay</th></tr></thead>
        <tbody>{sts.map((s: any, i: number) => (
          <tr key={i}><td className="l"><input value={s.name} style={{ width: 80 }} onChange={(e) => setState(i, "name", e.target.value)} />{i === mk.initial && <span className="flag">start</span>}</td>
            <td><PctIn value={s.mu} onChange={(v) => setState(i, "mu", v ?? 0)} /></td>
            <td><NumIn value={s.vol_mult} step={0.1} onChange={(v) => setState(i, "vol_mult", v ?? 1)} width={60} /></td>
            <td><NumIn value={s.iv_mult} step={0.1} onChange={(v) => setState(i, "iv_mult", v ?? 1)} width={60} /></td>
            <td><NumIn value={s.jump_intensity ?? 0} onChange={(v) => setState(i, "jump_intensity", v ?? 0)} width={55} /></td>
            <td><PctIn value={s.jump_mean ?? 0} onChange={(v) => setState(i, "jump_mean", v ?? 0)} width={55} /></td>
            {P[i]?.map((x, j) => <td key={j} style={{ outline: rowOk(P[i]) ? undefined : "1px solid var(--critical)" }}><NumIn value={x} step={0.005} onChange={(v) => setP(i, j, v ?? 0)} width={70} /></td>)}
            <td>{P[i] && P[i][i] < 1 ? `${(1 / (1 - P[i][i])).toFixed(0)} d` : "∞"}</td></tr>))}</tbody></table></div>
      {!P.every(rowOk) && <div className="alert err mt">Each row of transition probabilities must sum to 1.</div>}
    </div>
  );
}
