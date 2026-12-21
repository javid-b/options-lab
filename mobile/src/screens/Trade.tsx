import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { PayoffChart } from "@shared/components/charts";
import { api, Leg } from "@shared/lib/api";
import { useApp, useAsync } from "@shared/lib/store";
import { Err, GreeksRow, MaxVal, NumField, Quality, Seg, Sheet, Stat, SymbolSearch, Warn, legText, money, num, pct } from "../ui";

const EMPTY_LEG = (symbol: string, exp: string | null): Leg => ({ kind: "option", option_type: "call", side: "buy", quantity: 1,
  strike: null, expiration: exp, symbol });

export default function Trade() {
  const { symbol: gSymbol, setSymbol, draft, setDraft, accountId, account, refreshAccounts, bump } = useApp();
  const nav = useNavigate();
  const symbol = draft.symbol || gSymbol;
  const templates = useAsync(() => api.get("/strategy/templates"), []);
  const exps = useAsync(() => api.get(`/market/expirations/${symbol}`), [symbol], !!symbol);
  const expRows: any[] = exps.data?.data || [];
  const expList: string[] = expRows.map((e) => e.date);
  const [tpl, setTpl] = useState(draft.template_id || "bull_put_spread");
  const [front, setFront] = useState("");
  const [back, setBack] = useState("");
  const [width, setWidth] = useState<number | null>(null);
  const [distance, setDistance] = useState<number | null>(null);
  const [qty, setQty] = useState<number | null>(1);
  const [adv, setAdv] = useState(false);
  const [basis, setBasis] = useState<"natural" | "mid">("natural");
  const [strikes, setStrikes] = useState<Record<string, number[]>>({});
  const [analysis, setAnalysis] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [order, setOrder] = useState(false);
  const [edit, setEdit] = useState<number | null>(null);
  const timer = useRef<any>(null);
  const tplObj = templates.data?.find((t: any) => t.id === tpl);

  useEffect(() => {
    if (!expRows.length) return;
    if (!expList.includes(front)) setFront((expRows.find((e) => e.dte >= 25) || expRows[0]).date);
    if (!expList.includes(back)) setBack((expRows.find((e) => e.dte >= 55) || expRows[expRows.length - 1]).date);
  }, [exps.data]); // eslint-disable-line

  const usedExps = useMemo(() => Array.from(new Set(draft.legs.map((l) => l.expiration).filter(Boolean))) as string[], [draft.legs]);
  useEffect(() => {
    usedExps.forEach((e) => {
      if (strikes[e] || !symbol) return;
      api.get(`/market/chain/${symbol}`, { expiration: e }).then((c) => {
        const ks = (Array.from(new Set((c.data || []).map((r: any) => r.strike as number))) as number[]).sort((a, b) => a - b);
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
        setAnalysis(await api.post("/strategy/analyze", { symbol, legs: draft.legs.map((l) => ({ ...l, entry_price: null })),
          price_basis: basis, account_id: accountId }));
      } catch (e: any) { setErr(e.message); setAnalysis(null); }
    }, 300);
  }, [JSON.stringify(draft.legs), basis, symbol, accountId]); // eslint-disable-line

  const groups = useMemo(() => {
    const g: Record<string, any[]> = {};
    (templates.data || []).forEach((t: any) => (g[t.group] = g[t.group] || []).push(t));
    return g;
  }, [templates.data]);

  const loadTemplate = async () => {
    setBusy(true);
    try {
      setErr(null);
      const r = await api.post("/strategy/build", { template_id: tpl, symbol, expirations: tplObj?.needs_two_expirations ? [front, back] : [front],
        width, distance, quantity: qty || 1, account_id: accountId, price_basis: basis });
      setDraft((d) => ({ symbol, legs: r.legs.map((l: any) => ({ ...l, entry_price: null })), template_id: tpl, name: tplObj?.name,
        strategy_id: d.symbol === symbol ? d.strategy_id : null }));
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const setLeg = (i: number, patch: Partial<Leg>) => setDraft((d) => ({ ...d, legs: d.legs.map((l, j) => (j === i ? { ...l, ...patch } : l)) }));
  const removeLeg = (i: number) => { setEdit(null); setDraft((d) => ({ ...d, legs: d.legs.filter((_, j) => j !== i) })); };

  const a = analysis?.analysis;
  const chart = a ? a.curve.price.map((x: number, i: number) => ({ x, exp: a.curve.pnl_expiry[i], now: a.curve.pnl_now[i] })) : [];

  return (
    <div>
      <div className="card">
        <label className="f">Underlying
          <SymbolSearch value={symbol} onPick={(s) => { setSymbol(s); setDraft({ symbol: s, legs: [] }); setStrikes({}); }} /></label>
      </div>
      {draft.strategy_id && <div className="alert info">Adding legs to open strategy #{draft.strategy_id}.{" "}
        <button className="sm" onClick={() => setDraft((d) => ({ ...d, strategy_id: null }))}>Make it a new strategy</button></div>}
      <Err e={exps.error} />
      {symbol && (
        <div className="card">
          <h2>Start from a template</h2>
          <div className="fields">
            <label className="f full">Template
              <select value={tpl} onChange={(e) => setTpl(e.target.value)}>
                {Object.entries(groups).map(([g, ts]) => <optgroup key={g} label={g}>{ts.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</optgroup>)}
              </select></label>
            <label className={"f " + (tplObj?.needs_two_expirations ? "" : "full")}>{tplObj?.needs_two_expirations ? "Front expiration" : "Expiration"}
              <select value={front} onChange={(e) => setFront(e.target.value)}>
                {expRows.map((e) => <option key={e.date} value={e.date}>{e.date} ({e.dte}d)</option>)}</select></label>
            {tplObj?.needs_two_expirations && <label className="f">Back expiration
              <select value={back} onChange={(e) => setBack(e.target.value)}>
                {expRows.map((e) => <option key={e.date} value={e.date}>{e.date} ({e.dte}d)</option>)}</select></label>}
            <label className="f">Quantity<NumField value={qty} onChange={setQty} min={1} /></label>
            <label className="f">&nbsp;<button className="ghost" onClick={() => setAdv(!adv)}>{adv ? "Hide" : "Width / distance"}</button></label>
            {adv && <>
              <label className="f">Wing width $<NumField value={width} onChange={setWidth} placeholder="auto" /></label>
              <label className="f">OTM distance $<NumField value={distance} onChange={setDistance} placeholder="auto" /></label>
            </>}
          </div>
          {tplObj?.description && <div className="muted tiny mt">{tplObj.description}</div>}
          <button className="primary block mt" disabled={!front || busy} onClick={loadTemplate}>{busy ? "Loading…" : "Load template"}</button>
          {exps.loading && <div className="muted tiny mt">Loading expirations…</div>}
          {!exps.loading && exps.data && !expList.length && <div className="alert err mt">No option expirations were returned for {symbol}.</div>}
        </div>
      )}

      {symbol && (
        <div className="card">
          <div className="row between mb">
            <h2 style={{ margin: 0 }}>Legs</h2>
            <div style={{ width: 170 }}><Seg value={basis} onChange={setBasis} options={[{ value: "natural", label: "Natural" }, { value: "mid", label: "Mid" }]} /></div>
          </div>
          {!draft.legs.length && <div className="empty">No legs yet. Load a template, pick strikes on the chain, or add a leg.</div>}
          <div className="list">
            {draft.legs.map((l, i) => {
              const q = analysis?.quotes?.[i];
              const p = analysis?.legs?.[i];
              return (
                <div key={i} className="item" onClick={() => setEdit(i)}>
                  <div>
                    <div className="t1 mono">{legText(l)}{l.kind === "option" && !l.strike ? " — set strike" : ""}</div>
                    <div className="t2">{q ? `bid ${num(q.bid)} · ask ${num(q.ask)}` : "—"}{p?.iv ? ` · IV ${pct(p.iv, 1)}` : ""}</div>
                  </div>
                  <div className="r">
                    <div className="mono">{p ? num(p.entry_price) : "—"}</div>
                    {q && <Quality q={q.source === "model" && q.quality !== "simulated" ? "model" : q.quality} />}
                  </div>
                </div>
              );
            })}
          </div>
          <div className="row mt">
            <button className="sm" onClick={() => { setDraft((d) => ({ ...d, symbol, legs: [...d.legs, EMPTY_LEG(symbol, front || null)] })); setEdit(draft.legs.length); }}>+ Option</button>
            <button className="sm" onClick={() => setDraft((d) => ({ ...d, symbol, legs: [...d.legs, { kind: "stock", option_type: null, side: "buy", quantity: 100, strike: null, expiration: null, symbol }] }))}>+ Stock</button>
            <button className="sm" onClick={() => nav("/chain")}>Chain</button>
            <span className="grow" />
            <button className="sm ghost" disabled={!draft.legs.length} onClick={() => setDraft({ symbol, legs: [] })}>Clear</button>
          </div>
          <div className="muted tiny mt">Tap a leg to edit it. Entry prices: Natural = buy at ask, sell at bid.</div>
        </div>
      )}

      <Err e={err} />
      {a && (
        <>
          <div className="card">
            <div className="row between mb">
              <h2 style={{ margin: 0 }}>Risk / reward</h2>
              <span className="tiny sec">Spot {money(analysis.spot)} <Quality q={analysis.spot_quality} /></span>
            </div>
            <div className="stats">
              <Stat k={a.net_premium_type === "credit" ? "Net credit" : "Net debit"} v={money(Math.abs(a.net_premium), 2)} h={`fees est. ${money(analysis.fees)}`} />
              <Stat k="Capital required" v={money(a.capital_required, 0)} h={a.return_on_capital !== null ? `max return ${pct(a.return_on_capital, 1)}` : undefined} />
              <Stat k="Max profit" v={<MaxVal v={a.max_profit} unlimited={a.unlimited_profit} />} />
              <Stat k="Max loss" v={<MaxVal v={a.max_loss} unlimited={a.unlimited_loss} />} />
              <Stat k="Breakeven" v={a.breakevens.length ? a.breakevens.map((b: number) => num(b, 2)).join(" / ") : "—"} />
              <Stat k="Reward : risk" v={a.reward_to_risk ? `${num(a.reward_to_risk, 2)} : 1` : "—"} />
              <Stat k="Prob. of profit (model)" v={pct(a.probability_of_profit, 1)} h={`at ${a.evaluation_date}`} />
              <Stat k="Expected P&L (model)" v={money(a.expected_pnl, 0, true)} tone={a.expected_pnl} />
            </div>
            {a.unlimited_loss && <div className="alert err mt">This strategy has UNLIMITED loss potential.</div>}
            <div className="mt" />
            <PayoffChart data={chart} spot={analysis.spot} breakevens={a.breakevens} height={240}
              maxProfit={a.unlimited_profit ? null : a.max_profit} maxLoss={a.unlimited_loss ? null : a.max_loss}
              lines={[{ key: "exp", name: a.method === "exact" ? "At expiration" : `At ${a.evaluation_date}`, color: "var(--series-1)" },
                { key: "now", name: "Today (theoretical)", color: "var(--series-2)", dash: true }]} />
            <div className="muted tiny">{a.pop_methodology?.description}</div>
          </div>
          <div className="card">
            <h2>Position Greeks</h2>
            <GreeksRow g={a.greeks} spot={analysis.spot} />
            <div className="kv mt"><span className="sec">Collateral ({String(analysis.margin.method).replace(/_/g, " ")})</span><b className="mono">{money(analysis.margin.requirement, 0)}</b></div>
            <div className="muted tiny">Model {String(analysis.model).toUpperCase()} · r {pct(analysis.r, 2)} · dividend yield {pct(analysis.dividend_yield, 2)}</div>
          </div>
          <div className="row mb">
            <button className="grow" onClick={() => nav("/scenario")}>Scenarios</button>
            <button className="grow" onClick={() => nav("/simulate?tab=mc")}>Monte Carlo</button>
          </div>
          <button className="primary block" disabled={!accountId} onClick={() => setOrder(true)}>Review order…</button>
        </>
      )}

      <LegSheet i={edit} leg={edit !== null ? draft.legs[edit] : null} expRows={expRows} strikes={strikes} front={front}
        onChange={(patch) => edit !== null && setLeg(edit, patch)} onRemove={() => edit !== null && removeLeg(edit)} onClose={() => setEdit(null)} />
      {order && accountId && (
        <OrderSheet symbol={symbol} legs={draft.legs.map((l) => ({ ...l, entry_price: null }))} accountId={accountId}
          accountName={account?.name || ""} allowOverride={!!account?.settings?.allow_constraint_override}
          name={draft.name} templateId={draft.template_id} strategyId={draft.strategy_id}
          onClose={() => setOrder(false)}
          onDone={() => { setOrder(false); setDraft({ symbol, legs: [] }); refreshAccounts(); bump(); nav("/portfolio"); }} />
      )}
    </div>
  );
}

function LegSheet({ i, leg, expRows, strikes, front, onChange, onRemove, onClose }: {
  i: number | null; leg: Leg | null; expRows: any[]; strikes: Record<string, number[]>; front: string;
  onChange: (p: Partial<Leg>) => void; onRemove: () => void; onClose: () => void }) {
  if (i === null || !leg) return null;
  const ks = leg.expiration ? strikes[leg.expiration] : undefined;
  const type = leg.kind === "stock" ? "stock" : (leg.option_type || "call");
  return (
    <Sheet open onClose={onClose} title={`Leg ${i + 1}`}>
      <div className="col">
        <Seg value={type} onChange={(v) => onChange(v === "stock" ? { kind: "stock", option_type: null, quantity: 100, strike: null, expiration: null }
          : { kind: "option", option_type: v as any, quantity: leg.kind === "stock" ? 1 : leg.quantity, expiration: leg.expiration || front, iv: null })}
          options={[{ value: "call", label: "Call" }, { value: "put", label: "Put" }, { value: "stock", label: "Stock" }]} />
        <Seg value={leg.side} onChange={(v) => onChange({ side: v })} options={[{ value: "buy", label: "Buy" }, { value: "sell", label: "Sell" }]} />
        <label className="f">{leg.kind === "stock" ? "Shares" : "Contracts"}<NumField value={leg.quantity} min={1} onChange={(v) => onChange({ quantity: Math.max(1, Math.round(v || 1)) })} /></label>
        {leg.kind === "option" && <>
          <label className="f">Expiration
            <select value={leg.expiration ?? ""} onChange={(e) => onChange({ expiration: e.target.value, iv: null })}>
              <option value="" disabled>Select…</option>
              {expRows.map((e) => <option key={e.date} value={e.date}>{e.date} ({e.dte}d)</option>)}</select></label>
          <label className="f">Strike
            {ks && ks.length ? (
              <select value={leg.strike ?? ""} onChange={(e) => onChange({ strike: Number(e.target.value), iv: null })}>
                <option value="" disabled>Select…</option>
                {leg.strike && !ks.includes(leg.strike) && <option value={leg.strike}>{leg.strike} (not in chain)</option>}
                {ks.map((k) => <option key={k} value={k}>{k}</option>)}
              </select>) : <NumField value={leg.strike} onChange={(v) => onChange({ strike: v, iv: null })} placeholder="strike" />}
          </label>
        </>}
        <div className="row">
          <button className="danger grow" onClick={onRemove}>Remove leg</button>
          <button className="primary grow" onClick={onClose}>Done</button>
        </div>
      </div>
    </Sheet>
  );
}

function OrderSheet({ symbol, legs, accountId, accountName, allowOverride, name, templateId, strategyId, onClose, onDone }: any) {
  const [ack, setAck] = useState(false);
  const [override, setOverride] = useState(false);
  const [pv, setPv] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [nm, setNm] = useState(name || `${symbol} strategy`);
  const [showJ, setShowJ] = useState(false);
  const [j, setJ] = useState<any>({ reason: "", market_expectation: "", expected_holding_period: "", expected_profit: null, max_acceptable_loss: null });
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setErr(null);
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
    <Sheet open onClose={onClose} title={`Order preview · ${accountName}`}>
      <Err e={err} />
      {!pv && !err && <div className="empty">Pricing order…</div>}
      {pv && (
        <div className="col">
          <div className="list">
            {pv.legs.map((l: any, i: number) => {
              const f = pv.fills[i];
              return (
                <div key={i} className="item">
                  <div><div className="t1 mono">{legText(l)}</div>
                    <div className="t2">bid {num(f.bid)} · ask {num(f.ask)} · filled at {String(f.source).replace(/_/g, " ")}</div></div>
                  <div className="r"><div className="mono"><b>{num(f.price)}</b></div><Quality q={f.quality} /></div>
                </div>
              );
            })}
          </div>
          <div className="stats">
            <Stat k="Cash effect" v={money(pv.cash_effect, 2, true)} tone={pv.cash_effect} />
            <Stat k="Collateral" v={money(pv.requirement.requirement, 0)} h={String(pv.margin_mode || "").replace(/_/g, " ")} />
            <Stat k="Buying power after" v={money(pv.buying_power_after, 0)} tone={pv.buying_power_after < 0 ? -1 : undefined} />
            <Stat k="Slippage vs mid" v={money(pv.slippage_cost)} h={`commission ${money(pv.commission)} · fees ${money(pv.fees)}`} />
          </div>
          {pv.violations.map((v: any) => <div key={v.code} className="alert err">{v.message}</div>)}
          {pv.risk_limits?.some((r: any) => r.limit !== null && r.limit !== undefined) && (
            <div className="small sec">Risk limits after order: {pv.risk_limits.filter((r: any) => r.limit !== null && r.limit !== undefined)
              .map((r: any) => `${r.label} ${r.value === null ? "unlimited" : r.key === "max_short_option_contracts" ? r.value : pct(r.value, 1)}${r.breach ? " ✗" : " ✓"}`).join(" · ")}</div>)}
          <Warn items={pv.warnings} />
          {pv.analysis.unlimited_loss && <label className="chk"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
            I understand this position has UNLIMITED loss potential.</label>}
          {allowOverride && pv.violations.length > 0 && <label className="chk"><input type="checkbox" checked={override} onChange={(e) => setOverride(e.target.checked)} />
            Override account constraints (allowed for this account)</label>}
          <label className="f">Strategy name<input value={nm} onChange={(e) => setNm(e.target.value)} /></label>
          <button className="ghost" onClick={() => setShowJ(!showJ)}>{showJ ? "Hide trade journal" : "Add trade journal (optional)"}</button>
          {showJ && (
            <div className="fields">
              <label className="f full">Reason for entering<textarea value={j.reason} onChange={(e) => setJ({ ...j, reason: e.target.value })} /></label>
              <label className="f full">Market expectation<textarea value={j.market_expectation} onChange={(e) => setJ({ ...j, market_expectation: e.target.value })} /></label>
              <label className="f full">Expected holding period<input value={j.expected_holding_period} onChange={(e) => setJ({ ...j, expected_holding_period: e.target.value })} /></label>
              <label className="f">Expected profit $<NumField value={j.expected_profit} onChange={(v) => setJ({ ...j, expected_profit: v })} /></label>
              <label className="f">Max acceptable loss $<NumField value={j.max_acceptable_loss} onChange={(v) => setJ({ ...j, max_acceptable_loss: v })} /></label>
            </div>
          )}
          <div className="row">
            <button className="grow" onClick={onClose}>Cancel</button>
            <button className="primary grow" disabled={!pv.accepted || busy} onClick={submit}>{busy ? "Submitting…" : "Submit trade"}</button>
          </div>
          {!pv.accepted && <div className="muted tiny">The order cannot be submitted until the issues above are resolved.</div>}
        </div>
      )}
    </Sheet>
  );
}
