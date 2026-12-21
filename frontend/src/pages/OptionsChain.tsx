import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import SymbolPicker from "../components/SymbolPicker";
import { Card, ErrorBox, Loading, NumIn, Quality, Warnings } from "../components/ui";
import { api, Leg } from "../lib/api";
import { useApp, useAsync } from "../lib/store";
import { compact, money, num, pct } from "../lib/format";

const COLS = [
  { k: "bid", l: "Bid" }, { k: "ask", l: "Ask" }, { k: "last", l: "Last" }, { k: "volume", l: "Vol" },
  { k: "open_interest", l: "OI" }, { k: "iv", l: "IV" }, { k: "delta", l: "Δ" }, { k: "gamma", l: "Γ" },
  { k: "theta", l: "Θ/day" }, { k: "vega", l: "Vega" }, { k: "rho", l: "ρ" },
];

function cell(r: any, k: string) {
  if (!r) return "";
  if (k === "iv") return pct(r.iv, 1);
  if (["delta", "gamma", "theta", "vega", "rho"].includes(k)) {
    const v = r.greeks?.[k];
    return num(v, k === "gamma" ? 4 : 3);
  }
  if (k === "volume" || k === "open_interest") return r[k] === null || r[k] === undefined ? "—" : compact(r[k]);
  return num(r[k], 2);
}

export default function OptionsChain() {
  const { symbol, setSymbol, setDraft, draft } = useApp();
  const nav = useNavigate();
  const exps = useAsync(() => api.get(`/market/expirations/${symbol}`), [symbol], !!symbol);
  const [exp, setExp] = useState<string>("");
  useEffect(() => {
    const list = exps.data?.data || [];
    if (list.length && !list.find((e: any) => e.date === exp)) {
      setExp((list.find((e: any) => e.dte >= 25) || list[0]).date);
    }
  }, [exps.data]); // eslint-disable-line
  const ch = useAsync(() => api.get(`/market/chain/${symbol}`, { expiration: exp }), [symbol, exp], !!symbol && !!exp);
  const [range, setRange] = useState(15);
  const [minOi, setMinOi] = useState<number | null>(0);
  const [deltaMin, setDeltaMin] = useState<number | null>(0);
  const [deltaMax, setDeltaMax] = useState<number | null>(1);
  const [hideIlliquid, setHideIlliquid] = useState(false);
  const [cols, setCols] = useState<string[]>(["bid", "ask", "last", "volume", "open_interest", "iv", "delta", "theta", "vega"]);
  const spot = ch.data?.underlying?.price;

  const rows = useMemo(() => {
    const by: Record<number, { call?: any; put?: any }> = {};
    for (const r of ch.data?.data || []) {
      (by[r.strike] = by[r.strike] || {})[r.option_type as "call" | "put"] = r;
    }
    const ok = (r: any) => {
      if (!r) return false;
      if (minOi && (r.open_interest ?? 0) < minOi) return false;
      if (hideIlliquid && r.liquidity_flags?.includes("no_two_sided_quote")) return false;
      const d = Math.abs(r.greeks?.delta ?? 0.5);
      if (deltaMin !== null && d < deltaMin) return false;
      if (deltaMax !== null && d > deltaMax) return false;
      return true;
    };
    return Object.entries(by).map(([k, v]) => ({ strike: Number(k), ...v }))
      .filter((r) => !spot || Math.abs(r.strike / spot - 1) <= range / 100)
      .filter((r) => ok(r.call) || ok(r.put))
      .sort((a, b) => a.strike - b.strike);
  }, [ch.data, range, minOi, hideIlliquid, deltaMin, deltaMax, spot]);

  const addLeg = (r: any, side: "buy" | "sell") => {
    const leg: Leg = { kind: "option", option_type: r.option_type, side, quantity: 1, strike: r.strike,
      expiration: r.expiration, iv: r.iv, symbol, contract_symbol: r.contract_symbol };
    setDraft((d) => ({ symbol, legs: d.symbol === symbol ? [...d.legs, leg] : [leg], template_id: null }));
  };
  const shown = COLS.filter((c) => cols.includes(c.k));
  const draftCount = draft.symbol === symbol ? draft.legs.length : 0;

  return (
    <div>
      <div className="page-head">
        <div><h1>Options Chain</h1><div className="sub">Click a <b>bid</b> to add a sell leg, an <b>ask</b> to add a buy leg.</div></div>
      </div>
      <div className="row mb">
        <SymbolPicker value={symbol} onPick={setSymbol} />
        <select value={exp} onChange={(e) => setExp(e.target.value)} disabled={!exps.data}>
          {(exps.data?.data || []).map((e: any) => <option key={e.date} value={e.date}>{e.date} ({e.dte}d)</option>)}
        </select>
        {spot && <span>Spot <b className="mono">{money(spot)}</b></span>}
        {ch.data && <Quality q={ch.data.quality} asOf={ch.data.as_of} provider={ch.data.provider_name} stale={ch.data.stale} />}
        <span style={{ flex: 1 }} />
        <button className="primary" disabled={!draftCount} onClick={() => nav("/builder")}>Strategy builder ({draftCount} legs) →</button>
      </div>
      <Card className="mb">
        <div className="row">
          <label className="f">Strike range ±%<NumIn value={range} onChange={(v) => setRange(v ?? 15)} width={70} /></label>
          <label className="f">|Δ| min<NumIn value={deltaMin} step={0.05} onChange={setDeltaMin} width={70} /></label>
          <label className="f">|Δ| max<NumIn value={deltaMax} step={0.05} onChange={setDeltaMax} width={70} /></label>
          <label className="f">Min open interest<NumIn value={minOi} onChange={setMinOi} width={80} /></label>
          <label className="chk"><input type="checkbox" checked={hideIlliquid} onChange={(e) => setHideIlliquid(e.target.checked)} />Hide no two-sided quote</label>
          <span style={{ flex: 1 }} />
          <div className="row" style={{ gap: 4 }}>
            {COLS.map((c) => (
              <button key={c.k} className={"small " + (cols.includes(c.k) ? "on" : "")}
                onClick={() => setCols(cols.includes(c.k) ? cols.filter((x) => x !== c.k) : [...cols, c.k])}>{c.l}</button>
            ))}
          </div>
        </div>
      </Card>
      <ErrorBox error={exps.error || ch.error} />
      {exps.loading && symbol && <div className="muted" style={{ fontSize: 11 }}>Loading option expirations for {symbol}…</div>}
      <Warnings items={ch.data?.warnings} />
      {ch.data?.model && <div className="muted mb" style={{ fontSize: 11 }}>
        Model inputs: ATM IV {pct(ch.data.model.atm_iv, 1)} at {ch.data.model.days} days · 30-day level {pct(ch.data.model.sigma_30d, 1)} from {ch.data.model.sigma_30d_source} ·
        long-run {pct(ch.data.model.sigma_long, 1)} (1-year realised {pct(ch.data.model.rv252, 1)} × {num(ch.data.model.vrp, 2)}) · skew {num(ch.data.model.skew, 2)}
      </div>}
      <Loading on={ch.loading} />
      {ch.data && (
        <Card>
          <div className="sec mb" style={{ fontSize: 11 }}>
            IV and Greeks are computed by this app (American BAW model, IV solved from the bid/ask mid; provider IV used only when no
            two-sided quote) · r = {pct(ch.data.underlying.risk_free_rate, 2)} · dividend yield {pct(ch.data.underlying.dividend_yield, 2)} ({ch.data.underlying.dividend_source}) ·
            shaded = in the money · ⚠ = liquidity warning
          </div>
          <div className="scroll" style={{ maxHeight: 640 }}>
            <table className="t chain">
              <thead>
                <tr>
                  <th colSpan={shown.length + 1} style={{ textAlign: "center" }}>CALLS</th>
                  <th />
                  <th colSpan={shown.length + 1} style={{ textAlign: "center" }}>PUTS</th>
                </tr>
                <tr>
                  <th />{shown.map((c) => <th key={"c" + c.k}>{c.l}</th>)}
                  <th style={{ textAlign: "center" }}>Strike</th>
                  {shown.map((c) => <th key={"p" + c.k}>{c.l}</th>)}<th />
                </tr>
              </thead>
              <tbody>
                {rows.map((r: any) => {
                  const atm = r.call?.moneyness === "ATM" || r.put?.moneyness === "ATM";
                  const side = (o: any, isCall: boolean) => shown.map((c) => {
                    const itm = o?.moneyness === "ITM";
                    const clickable = o && (c.k === "bid" || c.k === "ask") && o[c.k] > 0;
                    return (
                      <td key={(isCall ? "c" : "p") + c.k} className={(itm ? "itm " : "") + (clickable ? "clickable" : "")}
                        onClick={clickable ? () => addLeg(o, c.k === "bid" ? "sell" : "buy") : undefined}
                        title={clickable ? (c.k === "bid" ? "Sell at bid" : "Buy at ask") : undefined}>
                        {cell(o, c.k)}
                      </td>
                    );
                  });
                  const warn = (o: any) => o?.liquidity_flags?.length ? <span title={o.liquidity_flags.join(", ")} style={{ color: "var(--warning)" }}>⚠</span> : "";
                  return (
                    <tr key={r.strike} className={atm ? "atm" : ""}>
                      <td>{warn(r.call)}</td>
                      {side(r.call, true)}
                      <td className="strike">{num(r.strike, 2)}</td>
                      {side(r.put, false)}
                      <td>{warn(r.put)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {!rows.length && <div className="empty">No contracts match the filters.</div>}
          </div>
        </Card>
      )}
    </div>
  );
}
