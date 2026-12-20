import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import SymbolPicker from "../components/SymbolPicker";
import { Card, ErrorBox, Modal, NumIn, Quality, Seg, Stat, Warnings } from "../components/ui";
import { PayoffChart } from "../components/charts";
import { api, Leg } from "../lib/api";
import { useApp, useAsync } from "../lib/store";
import { cls, money, num, pct } from "../lib/format";

export function MaxVal({ v, unlimited }: { v: any; unlimited: boolean }) {
  return unlimited ? <span className="unlimited">UNLIMITED</span> : <span className={cls(v)}>{money(v, 2, true)}</span>;
}

export function AnalysisStats({ a, fees }: { a: any; fees?: number }) {
  return (
    <div className="grid g4">
      <Stat label={a.net_premium_type === "credit" ? "Net credit" : "Net debit"} value={money(Math.abs(a.net_premium))}
        hint={fees !== undefined ? `fees est. ${money(fees)}` : undefined} />
      <Stat label="Max profit" value={<MaxVal v={a.max_profit} unlimited={a.unlimited_profit} />} />
      <Stat label="Max loss" value={<MaxVal v={a.max_loss} unlimited={a.unlimited_loss} />} />
      <Stat label="Breakevens" value={a.breakevens.length ? a.breakevens.map((b: number) => num(b, 2)).join(" / ") : "—"} />
      <Stat label="Reward : risk" value={a.reward_to_risk ? num(a.reward_to_risk, 2) + " : 1" : "—"}
        hint="max profit / |max loss|" />
      <Stat label={<span className="tip" title={a.pop_methodology?.description}>Prob. of profit (model)</span>}
        value={pct(a.probability_of_profit, 1)} hint={`at ${a.evaluation_date}`} />
      <Stat label="Expected P&L (model)" value={money(a.expected_pnl, 2, true)} tone={a.expected_pnl} hint="same distribution as POP" />
      <Stat label="Capital required" value={money(a.capital_required, 0)} hint={a.return_on_capital !== null ? `max return on capital ${pct(a.return_on_capital, 1)}` : "buying-power effect"} />
    </div>
  );
}

const EMPTY_LEG = (symbol: string, exp: string | null): Leg => ({ kind: "option", option_type: "call", side: "buy",
  quantity: 1, strike: null, expiration: exp, symbol });

export default function StrategyBuilder() {
  const { symbol: gSymbol, setSymbol, draft, setDraft, accountId, account, refreshAccounts } = useApp();
  const nav = useNavigate();
  const symbol = draft.symbol || gSymbol;
  const templates = useAsync(() => api.get("/strategy/templates"), []);
  const exps = useAsync(() => api.get(`/market/expirations/${symbol}`), [symbol], !!symbol);
  const expList: string[] = (exps.data?.data || []).map((e: any) => e.date);
  const [tpl, setTpl] = useState(draft.template_id || "bull_call_spread");
  const [front, setFront] = useState("");
  const [back, setBack] = useState("");
  const [width, setWidth] = useState<number | null>(null);
  const [distance, setDistance] = useState<number | null>(null);
  const [qty, setQty] = useState<number | null>(1);
  const [basis, setBasis] = useState<"natural" | "mid" | "given">("natural");
  const [strikes, setStrikes] = useState<Record<string, number[]>>({});
  const [analysis, setAnalysis] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState(false);
  const timer = useRef<any>(null);

  useEffect(() => {
    if (expList.length) {
      if (!expList.includes(front)) {
        const list = exps.data.data;
        setFront((list.find((e: any) => e.dte >= 25) || list[0]).date);
      }
      if (!expList.includes(back)) {
        const list = exps.data.data;
        setBack((list.find((e: any) => e.dte >= 55) || list[list.length - 1]).date);
      }
    }
  }, [exps.data]); // eslint-disable-line

  // listed strikes per expiration in use
  const usedExps = useMemo(() => Array.from(new Set(draft.legs.map((l) => l.expiration).filter(Boolean))) as string[], [draft.legs]);
  useEffect(() => {
    usedExps.forEach((e) => {
      if (strikes[e] || !symbol) return;
      api.get(`/market/chain/${symbol}`, { expiration: e }).then((c) => {
        const ks: number[] = (Array.from(new Set((c.data || []).map((r: any) => r.strike as number))) as number[]).sort((a, b) => a - b);
        setStrikes((s) => ({ ...s, [e]: ks }));
      }).catch(() => undefined);
    });
  }, [usedExps, symbol]); // eslint-disable-line

  const legsValid = draft.legs.length > 0 && draft.legs.every((l) => l.kind === "stock" || (l.strike && l.expiration));
  useEffect(() => {
    if (!legsValid || !symbol) { setAnalysis(null); return; }
    clearTimeout(timer.current);
    timer.current = setTimeout(async () => {
      try {
        setErr(null);
        const r = await api.post("/strategy/analyze", { symbol, legs: draft.legs, price_basis: basis, account_id: accountId });
        setAnalysis(r);
      } catch (e: any) { setErr(e.message); setAnalysis(null); }
    }, 250);
  }, [JSON.stringify(draft.legs), basis, symbol, accountId]); // eslint-disable-line

  const loadTemplate = async () => {
    const t = templates.data?.find((x: any) => x.id === tpl);
    setBusy(true);
    try {
      setErr(null);
      const r = await api.post("/strategy/build", { template_id: tpl, symbol, expirations: t?.needs_two_expirations ? [front, back] : [front],
        width, distance, quantity: qty || 1, account_id: accountId, price_basis: basis === "given" ? "natural" : basis });
      setDraft({ symbol, legs: r.legs.map((l: any) => ({ ...l, entry_price: basis === "given" ? l.entry_price : null })),
        template_id: tpl, name: t?.name, strategy_id: null });
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };

  const setLeg = (i: number, patch: Partial<Leg>) => setDraft((d) => ({ ...d, legs: d.legs.map((l, j) => j === i ? { ...l, ...patch } : l) }));
  const switchBasis = (b: "natural" | "mid" | "given") => {
    if (b === "given" && analysis) setDraft((d) => ({ ...d, legs: analysis.legs.map((l: any) => ({ ...l })) }));
    setBasis(b);
  };

  const a = analysis?.analysis;
  const chartData = a ? a.curve.price.map((x: number, i: number) => ({ x, exp: a.curve.pnl_expiry[i], now: a.curve.pnl_now[i] })) : [];
  const groups = useMemo(() => {
    const g: Record<string, any[]> = {};
    (templates.data || []).forEach((t: any) => (g[t.group] = g[t.group] || []).push(t));
    return g;
  }, [templates.data]);

  const saveStrategy = async () => {
    const name = prompt("Name for this saved strategy", draft.name || `${symbol} strategy`);
    if (!name) return;
    await api.post("/strategies/saved", { name, symbol, template_id: draft.template_id, legs: draft.legs });
    alert("Saved.");
  };

  return (
    <div>
      <div className="page-head">
        <div><h1>Strategy Builder</h1><div className="sub">Construct any combination of calls, puts and stock. Every leg is editable.</div></div>
      </div>
      {draft.strategy_id && <div className="alert info">Adding legs to existing strategy #{draft.strategy_id}. <button className="small" onClick={() => setDraft((d) => ({ ...d, strategy_id: null }))}>Make it a new strategy</button></div>}
      <Card className="mb">
        <div className="row">
          <label className="f">Underlying<SymbolPicker value={symbol} onPick={(s) => { setSymbol(s); setDraft({ symbol: s, legs: [] }); }} /></label>
          <label className="f">Template
            <select value={tpl} onChange={(e) => setTpl(e.target.value)}>
              {Object.entries(groups).map(([g, ts]) => (
                <optgroup key={g} label={g}>{ts.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</optgroup>
              ))}
            </select>
          </label>
          <label className="f">Expiration
            <select value={front} onChange={(e) => setFront(e.target.value)}>
              {(exps.data?.data || []).map((e: any) => <option key={e.date} value={e.date}>{e.date} ({e.dte}d)</option>)}
            </select>
          </label>
          {templates.data?.find((t: any) => t.id === tpl)?.needs_two_expirations && (
            <label className="f">Back expiration
              <select value={back} onChange={(e) => setBack(e.target.value)}>
                {(exps.data?.data || []).map((e: any) => <option key={e.date} value={e.date}>{e.date} ({e.dte}d)</option>)}
              </select>
            </label>
          )}
          <label className="f">Wing width $<NumIn value={width} onChange={setWidth} placeholder="auto" width={80} /></label>
          <label className="f">OTM distance $<NumIn value={distance} onChange={setDistance} placeholder="auto" width={80} /></label>
          <label className="f">Quantity<NumIn value={qty} onChange={setQty} min={1} width={70} /></label>
          <button className="primary" disabled={!symbol || !front || busy} onClick={loadTemplate} style={{ alignSelf: "flex-end" }}>
            {busy ? "Loading…" : "Load template"}</button>
        </div>
        <ErrorBox error={exps.error} />
        {exps.loading && symbol && <div className="muted mt" style={{ fontSize: 11 }}>Loading option expirations for {symbol}…</div>}
        {!exps.error && !exps.loading && exps.data && !expList.length &&
          <div className="alert err mt">No option expirations were returned for {symbol}, so templates cannot be loaded.</div>}
      </Card>

      <Card title="Legs" className="mb" right={
        <div className="row">
          <span className="sec">Entry prices</span>
          <Seg value={basis} onChange={switchBasis} options={[{ value: "natural", label: "Natural (buy ask / sell bid)" },
            { value: "mid", label: "Mid" }, { value: "given", label: "Manual" }]} />
        </div>}>
        <table className="t">
          <thead><tr><th className="l">#</th><th className="l">Type</th><th className="l">Side</th><th>Qty</th><th>Strike</th>
            <th className="l">Expiration</th><th>Bid</th><th>Ask</th><th>Entry</th><th>IV</th><th className="l">Quote</th><th /></tr></thead>
          <tbody>
            {draft.legs.map((l, i) => {
              const qte = analysis?.quotes?.[i];
              const priced = analysis?.legs?.[i];
              const ks = l.expiration ? strikes[l.expiration] : undefined;
              return (
                <tr key={i}>
                  <td className="l">{i + 1}</td>
                  <td className="l">
                    <select value={l.kind === "stock" ? "stock" : l.option_type || "call"} onChange={(e) => {
                      const v = e.target.value;
                      setLeg(i, v === "stock" ? { kind: "stock", option_type: null, quantity: 100, strike: null, expiration: null }
                        : { kind: "option", option_type: v as any, quantity: l.kind === "stock" ? 1 : l.quantity, expiration: l.expiration || front });
                    }}>
                      <option value="call">Call</option><option value="put">Put</option><option value="stock">Stock</option>
                    </select>
                  </td>
                  <td className="l">
                    <select value={l.side} onChange={(e) => setLeg(i, { side: e.target.value as any })}>
                      <option value="buy">Buy</option><option value="sell">Sell</option>
                    </select>
                  </td>
                  <td><NumIn value={l.quantity} min={1} onChange={(v) => setLeg(i, { quantity: Math.max(1, v || 1) })} width={70} /></td>
                  <td>{l.kind === "option" ? (ks && ks.length ? (
                    <select value={l.strike ?? ""} onChange={(e) => setLeg(i, { strike: Number(e.target.value), iv: null })}>
                      {l.strike && !ks.includes(l.strike) && <option value={l.strike}>{l.strike} (unlisted)</option>}
                      {ks.map((k) => <option key={k} value={k}>{k}</option>)}
                    </select>) : <NumIn value={l.strike} onChange={(v) => setLeg(i, { strike: v, iv: null })} />) : "—"}</td>
                  <td className="l">{l.kind === "option" ? (
                    <select value={l.expiration ?? ""} onChange={(e) => setLeg(i, { expiration: e.target.value, iv: null })}>
                      {expList.map((e) => <option key={e} value={e}>{e}</option>)}
                    </select>) : "—"}</td>
                  <td>{num(qte?.bid)}</td><td>{num(qte?.ask)}</td>
                  <td>{basis === "given" ? <NumIn value={l.entry_price ?? null} step={0.01} onChange={(v) => setLeg(i, { entry_price: v })} width={80} />
                    : num(priced?.entry_price)}</td>
                  <td>{pct(priced?.iv ?? l.iv)}</td>
                  <td className="l">{qte && <Quality q={qte.source === "model" && qte.quality !== "simulated" ? "model" : qte.quality} />}</td>
                  <td><button className="small danger" onClick={() => setDraft((d) => ({ ...d, legs: d.legs.filter((_, j) => j !== i) }))}>✕</button></td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!draft.legs.length && <div className="empty">No legs yet. Load a template, click quotes in the Options Chain, or add legs manually.</div>}
        <div className="row mt">
          <button disabled={!symbol} onClick={() => setDraft((d) => ({ ...d, symbol, legs: [...d.legs, EMPTY_LEG(symbol, front)] }))}>+ Option leg</button>
          <button disabled={!symbol} onClick={() => setDraft((d) => ({ ...d, symbol, legs: [...d.legs, { kind: "stock", option_type: null, side: "buy", quantity: 100, strike: null, expiration: null, symbol }] }))}>+ Stock leg</button>
          <button className="ghost" disabled={!draft.legs.length} onClick={() => setDraft({ symbol, legs: [] })}>Clear</button>
          <span style={{ flex: 1 }} />
          <button disabled={!a} onClick={saveStrategy}>Save strategy</button>
          <button disabled={!a} onClick={() => nav("/scenarios")}>Scenario analysis →</button>
          <button disabled={!a} onClick={() => nav("/simulator")}>Monte Carlo →</button>
          <button className="primary" disabled={!a || !accountId} onClick={() => setPreview(true)}>Submit trade…</button>
        </div>
      </Card>
      <ErrorBox error={err} />
      {a && (
        <div className="grid g3">
          <Card title="Risk / reward" className="span2" right={<span className="sec" style={{ fontSize: 11 }}>
            Spot {money(analysis.spot)} <Quality q={analysis.spot_quality} /> · method: {a.method === "exact" ? "exact payoff" : "model estimate at front expiry"}</span>}>
            <AnalysisStats a={a} fees={analysis.fees} />
            <div className="mt" />
            <PayoffChart data={chartData} spot={analysis.spot} breakevens={a.breakevens}
              maxProfit={a.unlimited_profit ? null : a.max_profit} maxLoss={a.unlimited_loss ? null : a.max_loss}
              lines={[{ key: "exp", name: a.method === "exact" ? "At expiration" : `At front expiration (${a.evaluation_date})`, color: "var(--series-1)" },
                { key: "now", name: `Today (${analysis.valuation_date}, theoretical)`, color: "var(--series-2)", dash: true }]} />
            {(a.unlimited_loss) && <div className="alert err mt">This strategy has UNLIMITED loss potential.</div>}
          </Card>
          <Card title="Position Greeks">
            <table className="t"><tbody>
              <tr><td className="l txt">Delta (share-equiv.)</td><td>{num(a.greeks.delta, 2)}</td></tr>
              <tr><td className="l txt">Dollar delta</td><td>{money(a.greeks.delta * analysis.spot, 0)}</td></tr>
              <tr><td className="l txt">Gamma</td><td>{num(a.greeks.gamma, 3)}</td></tr>
              <tr><td className="l txt">Theta ($/day)</td><td className={cls(a.greeks.theta)}>{num(a.greeks.theta, 2)}</td></tr>
              <tr><td className="l txt">Vega ($/vol pt)</td><td>{num(a.greeks.vega, 2)}</td></tr>
              <tr><td className="l txt">Rho ($/1% rate)</td><td>{num(a.greeks.rho, 2)}</td></tr>
            </tbody></table>
            <h3 className="mt">Collateral</h3>
            {analysis.margin.method === "expiration_worst_case" && <div className="muted" style={{ fontSize: 11 }}>Leg pairings shown; total is capped at the worst-case cash outflow at expiration.</div>}
            <table className="t"><tbody>
              {analysis.margin.items.map((it: any, i: number) => (
                <tr key={i}><td className="l txt">Leg {it.leg + 1}: {it.type.replace(/_/g, " ")}</td><td>{money(it.requirement, 0)}</td></tr>
              ))}
              <tr><td className="l txt"><b>Requirement</b> ({analysis.margin.method.replace(/_/g, " ")})</td><td><b>{money(analysis.margin.requirement, 0)}</b></td></tr>
            </tbody></table>
            <p className="muted mt" style={{ fontSize: 11 }}>{a.pop_methodology.description}</p>
            <p className="muted" style={{ fontSize: 11 }}>Model: {analysis.model.toUpperCase()} · r {pct(analysis.r, 2)} · q {pct(analysis.dividend_yield, 2)}</p>
          </Card>
        </div>
      )}
      {preview && accountId && (
        <OrderPreview symbol={symbol} legs={basis === "given" ? draft.legs : draft.legs.map((l) => ({ ...l, entry_price: null }))}
          accountId={accountId} accountName={account?.name || ""} allowOverride={!!account?.settings?.allow_constraint_override}
          name={draft.name} templateId={draft.template_id} strategyId={draft.strategy_id}
          onClose={() => setPreview(false)} onDone={() => { setPreview(false); refreshAccounts(); nav("/portfolio"); }} />
      )}
    </div>
  );
}

function OrderPreview({ symbol, legs, accountId, accountName, allowOverride, name, templateId, strategyId, onClose, onDone }: any) {
  const [ack, setAck] = useState(false);
  const [override, setOverride] = useState(false);
  const [pv, setPv] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [nm, setNm] = useState(name || `${symbol} strategy`);
  const [j, setJ] = useState<any>({ reason: "", market_expectation: "", expected_holding_period: "", expected_profit: null, max_acceptable_loss: null });
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.post(`/accounts/${accountId}/orders/preview`, { symbol, legs, acknowledge_unlimited: ack, override, strategy_id: strategyId })
      .then(setPv).catch((e) => setErr(e.message));
  }, [ack, override]); // eslint-disable-line
  const submit = async () => {
    setBusy(true);
    try {
      await api.post(`/accounts/${accountId}/orders`, { symbol, legs, name: nm, template_id: templateId, acknowledge_unlimited: ack,
        override, strategy_id: strategyId, journal: Object.values(j).some((v) => v) ? j : null });
      onDone();
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  return (
    <Modal open onClose={onClose} title={`Order preview — ${accountName}`}>
      <ErrorBox error={err} />
      {pv && (
        <>
          <table className="t mb">
            <thead><tr><th className="l">Leg</th><th>Bid</th><th>Ask</th><th>Mid</th><th>Fill</th><th className="l">Price source</th><th className="l">Data</th><th>Comm.+fees</th></tr></thead>
            <tbody>{pv.legs.map((l: any, i: number) => {
              const f = pv.fills[i];
              return (<tr key={i}><td className="l">{l.side === "buy" ? "Buy" : "Sell"} {l.quantity} {l.kind === "stock" ? "shares" : `${l.expiration} ${l.strike} ${l.option_type}`}</td>
                <td>{num(f.bid)}</td><td>{num(f.ask)}</td><td>{num(f.mid)}</td><td><b>{num(f.price)}</b></td><td className="l txt">{f.source}</td>
                <td className="l"><Quality q={f.quality} /></td><td>{money(f.commission + f.fees)}</td></tr>);
            })}</tbody>
          </table>
          <div className="grid g4 mb">
            <Stat label="Cash effect" value={money(pv.cash_effect, 2, true)} tone={pv.cash_effect} />
            <Stat label="Collateral reserved" value={money(pv.requirement.requirement, 0)} hint={`${String(pv.margin_mode || "").replace(/_/g, " ")}; account total after ${money(pv.account_requirement_after, 0)}`} />
            <Stat label="Buying power after" value={money(pv.buying_power_after, 0)} tone={pv.buying_power_after < 0 ? -1 : undefined} />
            <Stat label="Slippage vs mid" value={money(pv.slippage_cost)} hint={`commission ${money(pv.commission)} · fees ${money(pv.fees)}`} />
          </div>
          {pv.violations.map((v: any) => <div key={v.code} className="alert err">{v.message}</div>)}
          {pv.risk_limits?.length > 0 && <div className="sec mb" style={{ fontSize: 11 }}>Risk limits after order: {pv.risk_limits.filter((r: any) => r.limit !== null && r.limit !== undefined).map((r: any) => `${r.label} ${r.value === null ? "unlimited" : r.key === "max_short_option_contracts" ? r.value : pct(r.value, 1)} / ${r.key === "max_short_option_contracts" ? r.limit : pct(r.limit, 0)}${r.breach ? " ✗" : " ✓"}`).join(" · ")}</div>}
          <Warnings items={pv.warnings} />
          {pv.analysis.unlimited_loss && <label className="chk mb"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
            I understand this position has UNLIMITED loss potential.</label>}
          {allowOverride && pv.violations.length > 0 && <div><label className="chk mb"><input type="checkbox" checked={override} onChange={(e) => setOverride(e.target.checked)} />
            Override account constraints (enabled for this account in Settings)</label></div>}
          <h3 className="mt">Trade journal (optional)</h3>
          <div className="grid g2 mb">
            <label className="f">Strategy name<input value={nm} onChange={(e) => setNm(e.target.value)} /></label>
            <label className="f">Expected holding period<input value={j.expected_holding_period} onChange={(e) => setJ({ ...j, expected_holding_period: e.target.value })} /></label>
            <label className="f">Reason for entering<textarea rows={2} value={j.reason} onChange={(e) => setJ({ ...j, reason: e.target.value })} /></label>
            <label className="f">Market expectation<textarea rows={2} value={j.market_expectation} onChange={(e) => setJ({ ...j, market_expectation: e.target.value })} /></label>
            <label className="f">Expected profit $<NumIn value={j.expected_profit} onChange={(v) => setJ({ ...j, expected_profit: v })} width={120} /></label>
            <label className="f">Maximum acceptable loss $<NumIn value={j.max_acceptable_loss} onChange={(v) => setJ({ ...j, max_acceptable_loss: v })} width={120} /></label>
          </div>
          <div className="row" style={{ justifyContent: "flex-end" }}>
            <button onClick={onClose}>Cancel</button>
            <button className="primary" disabled={!pv.accepted || busy} onClick={submit}>{busy ? "Submitting…" : "SUBMIT TRADE"}</button>
          </div>
        </>
      )}
    </Modal>
  );
}
