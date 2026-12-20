import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Card, ErrorBox, Loading, Seg, Stat } from "../components/ui";
import { heat, PayoffChart, SERIES } from "../components/charts";
import { api } from "../lib/api";
import { useApp } from "../lib/store";
import { addDays, cls, daysBetween, legLabel, money, num, pct } from "../lib/format";

function interp(xs: number[], ys: number[], x: number) {
  if (!xs.length) return NaN;
  if (x <= xs[0]) return ys[0];
  for (let i = 1; i < xs.length; i++) if (x <= xs[i]) {
    const t = (x - xs[i - 1]) / (xs[i] - xs[i - 1]);
    return ys[i - 1] + t * (ys[i] - ys[i - 1]);
  }
  return ys[ys.length - 1];
}

export default function ScenarioAnalysis() {
  const { draft, accountId } = useApp();
  const nav = useNavigate();
  const [basis, setBasis] = useState<"natural" | "mid">("natural");
  const [gridIv, setGridIv] = useState(0);
  const [display, setDisplay] = useState<"pnl" | "pct" | "roc">("pnl");
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  // interactive sliders
  const [px, setPx] = useState<number | null>(null);
  const [day, setDay] = useState(0);
  const [ivS, setIvS] = useState(0);
  const [live, setLive] = useState<any>(null);
  const t = useRef<any>(null);
  const ok = draft.legs.length > 0 && draft.legs.every((l) => l.kind === "stock" || (l.strike && l.expiration));
  const legs = draft.legs.map((l) => ({ ...l, entry_price: null }));

  useEffect(() => {
    if (!ok) return;
    setLoading(true);
    api.post("/strategy/scenarios", { symbol: draft.symbol, legs, price_basis: basis, iv_shift: gridIv, account_id: accountId })
      .then((r) => { setRes(r); setErr(null); if (px === null) setPx(r.spot); }).catch((e) => setErr(e.message))
      .finally(() => setLoading(false));
  }, [JSON.stringify(draft.legs), basis, gridIv, accountId]); // eslint-disable-line

  const today = res?.valuation_date;
  const front = res?.expiry?.evaluation_date;
  const maxDay = today && front ? Math.max(daysBetween(today, front), 0) : 0;
  const selDate = today ? addDays(today, Math.min(day, maxDay)) : null;

  useEffect(() => {
    if (!ok || !selDate) return;
    clearTimeout(t.current);
    t.current = setTimeout(() => {
      api.post("/strategy/scenarios", { symbol: draft.symbol, legs, price_basis: basis, iv_shift: ivS, curve_dates: [selDate],
        account_id: accountId, moves: [0], horizons: [{ label: "sel", date: selDate }] }).then(setLive).catch(() => undefined);
    }, 120);
  }, [selDate, ivS, JSON.stringify(draft.legs), basis]); // eslint-disable-line

  const maxAbs = useMemo(() => {
    if (!res) return 1;
    return Math.max(1, ...res.grid.horizons.flatMap((h: any) => h.cells.map((c: any) => Math.abs(c.pnl))));
  }, [res]);

  if (!draft.legs.length) return (<div><h1>Scenario Analysis</h1><div className="empty">Build a strategy first.
    <div className="mt"><button className="primary" onClick={() => nav("/builder")}>Open Strategy Builder</button></div></div></div>);

  const e = res?.expiry;
  const chartA = e ? e.curve.price.map((x: number, i: number) => ({ x, pnl: e.curve.pnl_expiry[i] })) : [];
  const cv = res?.curves;
  const chartB = cv ? cv.price.map((x: number, i: number) => {
    const row: any = { x };
    cv.series.forEach((s: any, j: number) => { row["s" + j] = s.pnl[i]; });
    if (live?.curves && live.curves.price.length === cv.price.length) row.live = live.curves.series[0].pnl[i];
    return row;
  }) : [];
  const livePnl = live?.curves && px !== null ? interp(live.curves.price, live.curves.series[0].pnl, px) : NaN;
  const fmtCell = (c: any) => display === "pnl" ? money(c.pnl, 0, true) : display === "pct" ? pct(c.pct_of_premium, 0, true) : pct(c.return_on_capital, 1, true);

  return (
    <div>
      <div className="page-head">
        <div><h1>Scenario Analysis</h1>
          <div className="sub">{draft.symbol}: {draft.legs.map(legLabel).join(" · ")}</div></div>
      </div>
      <div className="row mb">
        <span className="sec">Entry at</span>
        <Seg value={basis} onChange={setBasis} options={[{ value: "natural", label: "Natural" }, { value: "mid", label: "Mid" }]} />
        {res && <span className="sec">Spot <b className="mono">{money(res.spot)}</b> · capital basis {money(res.capital, 0)} · {res.note}</span>}
      </div>
      <ErrorBox error={err} />
      <Loading on={loading && !res} />
      {res && (
        <>
          <Card className="mb" title="Interactive valuation" right={<span className="muted">Updates as you move the sliders</span>}>
            <div className="grid g4">
              <label className="f">Underlying price: <b className="mono" style={{ color: "var(--text-primary)" }}>{money(px)} ({pct((px ?? res.spot) / res.spot - 1, 1, true)})</b>
                <input type="range" min={res.spot * 0.6} max={res.spot * 1.4} step={res.spot / 500} value={px ?? res.spot} onChange={(e) => setPx(Number(e.target.value))} />
              </label>
              <label className="f">Date: <b className="mono" style={{ color: "var(--text-primary)" }}>{selDate} (+{Math.min(day, maxDay)}d)</b>
                <input type="range" min={0} max={maxDay} step={1} value={Math.min(day, maxDay)} onChange={(e) => setDay(Number(e.target.value))} />
              </label>
              <label className="f">IV change: <b className="mono" style={{ color: "var(--text-primary)" }}>{num(ivS * 100, 0, true)} vol pts</b>
                <input type="range" min={-0.3} max={0.3} step={0.01} value={ivS} onChange={(e) => setIvS(Number(e.target.value))} />
              </label>
              <Stat label="Estimated P&L at these inputs" value={money(livePnl, 2, true)} tone={livePnl}
                hint={`return on capital ${pct(livePnl / res.capital, 1, true)}`} />
            </div>
          </Card>
          <div className="grid g2 mb">
            <Card title="Chart A — payoff at expiration">
              <PayoffChart data={chartA} spot={res.spot} breakevens={e.breakevens} marker={px !== null ? { x: px } : null}
                maxProfit={e.unlimited_profit ? null : e.max_profit} maxLoss={e.unlimited_loss ? null : e.max_loss}
                lines={[{ key: "pnl", name: e.method === "exact" ? "At expiration" : `At front expiry ${e.evaluation_date}`, color: "var(--series-1)" }]} />
              <div className="row sec" style={{ fontSize: 11 }}>Max profit: {e.unlimited_profit ? <span className="unlimited">UNLIMITED</span> : money(e.max_profit, 0)} ·
                Max loss: {e.unlimited_loss ? <span className="unlimited">UNLIMITED</span> : money(e.max_loss, 0)} · Breakevens: {e.breakevens.map((b: number) => num(b, 2)).join(", ") || "—"}</div>
            </Card>
            <Card title="Chart B — before-expiration valuation" right={<span className="muted" style={{ fontSize: 11 }}>IV {num(gridIv * 100, 0, true)} pts; white = slider date/IV</span>}>
              <PayoffChart data={chartB} spot={res.spot} marker={px !== null ? { x: px } : null}
                lines={[...cv.series.map((s: any, j: number) => ({ key: "s" + j, name: `${s.date} (+${s.days_from_today}d)`, color: SERIES[j % 8] })),
                  ...(live ? [{ key: "live", name: `Slider: ${selDate}, IV ${num(ivS * 100, 0, true)}`, color: "#e8e9eb", dash: true }] : [])]} />
            </Card>
          </div>
          <Card className="mb" title="Price × time scenarios" right={<div className="row">
            <span className="sec">IV change</span>
            <Seg value={gridIv} onChange={setGridIv} options={[{ value: -0.1, label: "−10 pts" }, { value: 0, label: "0" }, { value: 0.1, label: "+10 pts" }]} />
            <Seg value={display} onChange={setDisplay} options={[{ value: "pnl", label: "P&L $" }, { value: "pct", label: "% of premium" }, { value: "roc", label: "Return on capital" }]} />
          </div>}>
            <div className="scroll-x">
              <table className="t">
                <thead><tr><th className="l">Horizon</th>{res.grid.moves.map((m: number) => <th key={m}>{pct(m, 0, true)}<div className="muted">{num(res.spot * (1 + m), 2)}</div></th>)}</tr></thead>
                <tbody>{res.grid.horizons.map((h: any) => (
                  <tr key={h.date}><td className="l txt">{h.label}<div className="muted">{h.date}</div></td>
                    {h.cells.map((c: any) => <td key={c.move} style={heat(c.pnl, maxAbs)} title={`Value ${money(c.value)}`}>{fmtCell(c)}</td>)}</tr>
                ))}</tbody>
              </table>
            </div>
            <div className="muted mt" style={{ fontSize: 11 }}>Blue = profit, red = loss (intensity ∝ size). Theoretical values; IV change applied in percentage points to every leg.</div>
          </Card>
          <Card title={`Price + volatility combinations (horizon ${res.combos.horizon})`}>
            <table className="t">
              <thead><tr><th className="l">Underlying move</th><th className="l">IV change</th><th>Price</th><th>Strategy value</th><th>P&L</th><th>Return on capital</th></tr></thead>
              <tbody>{res.combos.rows.map((r: any, i: number) => (
                <tr key={i}><td className="l">{pct(r.move, 0, true)}</td><td className="l">{r.iv_change === 0 ? "Unchanged" : `${num(r.iv_change * 100, 0, true)} pts`}</td>
                  <td>{num(r.price, 2)}</td><td>{money(r.value, 0)}</td><td className={cls(r.pnl)}>{money(r.pnl, 0, true)}</td>
                  <td className={cls(r.return_on_capital)}>{pct(r.return_on_capital, 1, true)}</td></tr>
              ))}</tbody>
            </table>
          </Card>
        </>
      )}
    </div>
  );
}
