import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { heat, PayoffChart, SERIES } from "@shared/components/charts";
import { api } from "@shared/lib/api";
import { useApp } from "@shared/lib/store";
import { addDays, daysBetween } from "@shared/lib/format";
import { Err, Loading, MaxVal, Seg, Stat, cls, legText, money, num, pct } from "../ui";

function interp(xs: number[], ys: number[], x: number) {
  if (!xs.length) return NaN;
  if (x <= xs[0]) return ys[0];
  for (let i = 1; i < xs.length; i++) if (x <= xs[i]) {
    const t = (x - xs[i - 1]) / (xs[i] - xs[i - 1]);
    return ys[i - 1] + t * (ys[i] - ys[i - 1]);
  }
  return ys[ys.length - 1];
}

export default function Scenario() {
  const { draft, accountId } = useApp();
  const nav = useNavigate();
  const [basis, setBasis] = useState<"natural" | "mid">("natural");
  const [gridIv, setGridIv] = useState(0);
  const [display, setDisplay] = useState<"pnl" | "pct" | "roc">("pnl");
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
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
      .then((r) => { setRes(r); setErr(null); setPx((p) => (p === null ? r.spot : p)); }).catch((e) => setErr(e.message))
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
    }, 150);
  }, [selDate, ivS, JSON.stringify(draft.legs), basis]); // eslint-disable-line

  const maxAbs = useMemo(() => res ? Math.max(1, ...res.grid.horizons.flatMap((h: any) => h.cells.map((c: any) => Math.abs(c.pnl)))) : 1, [res]);

  if (!ok) return (
    <div className="card empty">Build a strategy on the Trade tab first.
      <div className="mt"><button className="primary" onClick={() => nav("/trade")}>Open Trade</button></div></div>
  );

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
  const fmt = (c: any) => display === "pnl" ? money(c.pnl, 0, true) : display === "pct" ? pct(c.pct_of_premium, 0, true) : pct(c.return_on_capital, 1, true);

  return (
    <div>
      <div className="card">
        <div className="t1 mono">{draft.symbol}: {draft.legs.map(legText).join(" · ")}</div>
        <div className="row mt">
          <span className="sec small">Entry at</span>
          <div className="grow"><Seg value={basis} onChange={setBasis} options={[{ value: "natural", label: "Natural" }, { value: "mid", label: "Mid" }]} /></div>
        </div>
        {res && <div className="muted tiny mt">Spot {money(res.spot)} · capital basis {money(res.capital, 0)} · {res.note}</div>}
      </div>
      <Err e={err} />
      <Loading on={loading && !res} />
      {res && (
        <>
          <div className="card">
            <h2>What-if valuation</h2>
            <label className="f">Underlying price <b className="mono" style={{ color: "var(--text)" }}>{money(px)} ({pct((px ?? res.spot) / res.spot - 1, 1, true)})</b>
              <input type="range" min={res.spot * 0.6} max={res.spot * 1.4} step={res.spot / 500} value={px ?? res.spot} onChange={(ev) => setPx(Number(ev.target.value))} />
            </label>
            <label className="f mt">Date <b className="mono" style={{ color: "var(--text)" }}>{selDate} (+{Math.min(day, maxDay)}d)</b>
              <input type="range" min={0} max={maxDay} step={1} value={Math.min(day, maxDay)} onChange={(ev) => setDay(Number(ev.target.value))} />
            </label>
            <label className="f mt">IV change <b className="mono" style={{ color: "var(--text)" }}>{num(ivS * 100, 0, true)} vol pts</b>
              <input type="range" min={-0.3} max={0.3} step={0.01} value={ivS} onChange={(ev) => setIvS(Number(ev.target.value))} />
            </label>
            <div className="stats mt">
              <Stat k="Estimated P&L" v={money(livePnl, 2, true)} tone={livePnl} />
              <Stat k="Return on capital" v={pct(livePnl / res.capital, 1, true)} tone={livePnl} />
            </div>
            <div className="muted tiny">Theoretical model value at the chosen price, date and volatility.</div>
          </div>
          <div className="card">
            <h2>At expiration</h2>
            <PayoffChart data={chartA} spot={res.spot} breakevens={e.breakevens} marker={px !== null ? { x: px } : null} height={220}
              maxProfit={e.unlimited_profit ? null : e.max_profit} maxLoss={e.unlimited_loss ? null : e.max_loss}
              lines={[{ key: "pnl", name: e.method === "exact" ? "At expiration" : `At ${e.evaluation_date}`, color: "var(--series-1)" }]} />
            <div className="stats three">
              <Stat k="Max profit" v={<MaxVal v={e.max_profit} unlimited={e.unlimited_profit} />} />
              <Stat k="Max loss" v={<MaxVal v={e.max_loss} unlimited={e.unlimited_loss} />} />
              <Stat k="Breakevens" v={e.breakevens.map((b: number) => num(b, 2)).join(" / ") || "—"} />
            </div>
          </div>
          <div className="card">
            <h2>Before expiration</h2>
            <PayoffChart data={chartB} spot={res.spot} marker={px !== null ? { x: px } : null} height={240}
              lines={[...cv.series.map((s: any, j: number) => ({ key: "s" + j, name: `+${s.days_from_today}d`, color: SERIES[j % 8] })),
                ...(live ? [{ key: "live", name: "Sliders", color: "#e8e9eb", dash: true }] : [])]} />
            <div className="muted tiny">Lines: valuation dates (IV {num(gridIv * 100, 0, true)} pts). White dashed: slider date and IV.</div>
          </div>
          <div className="card">
            <h2>Price × time grid</h2>
            <div className="col">
              <Seg value={gridIv} onChange={setGridIv} options={[{ value: -0.1, label: "IV −10" }, { value: 0, label: "IV ±0" }, { value: 0.1, label: "IV +10" }]} />
              <Seg value={display} onChange={setDisplay} options={[{ value: "pnl", label: "P&L $" }, { value: "pct", label: "% premium" }, { value: "roc", label: "RoC" }]} />
            </div>
            <div style={{ overflowX: "auto" }} className="mt">
              <table className="t">
                <thead><tr><th className="l">Move</th>{res.grid.horizons.map((h: any) => <th key={h.date}>{h.label}<div className="muted">{h.date.slice(5)}</div></th>)}</tr></thead>
                <tbody>{res.grid.moves.map((m: number, i: number) => (
                  <tr key={m}><td className="l">{pct(m, 0, true)}<div className="muted tiny">{num(res.spot * (1 + m), 0)}</div></td>
                    {res.grid.horizons.map((h: any) => { const c = h.cells[i]; return <td key={h.date} style={heat(c.pnl, maxAbs)}>{fmt(c)}</td>; })}</tr>
                ))}</tbody>
              </table>
            </div>
            <div className="muted tiny mt">Blue = profit, red = loss. IV change applied in percentage points to every leg.</div>
          </div>
          <div className="card">
            <h2>Price + volatility ({res.combos.horizon})</h2>
            <div className="list">
              {res.combos.rows.map((r: any, i: number) => (
                <div key={i} className="item">
                  <div><div className="t1">{pct(r.move, 0, true)} · {r.iv_change === 0 ? "IV unchanged" : `IV ${num(r.iv_change * 100, 0, true)} pts`}</div>
                    <div className="t2">price {num(r.price, 2)} · value {money(r.value, 0)}</div></div>
                  <div className="r"><div className={"mono " + cls(r.pnl)}>{money(r.pnl, 0, true)}</div><div className={"t2 " + cls(r.return_on_capital)}>{pct(r.return_on_capital, 1, true)}</div></div>
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
