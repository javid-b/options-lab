import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, Leg } from "@shared/lib/api";
import { useApp, useAsync } from "@shared/lib/store";
import { Err, Loading, Quality, Seg, Sheet, Stat, SymbolSearch, Warn, money, num, pct } from "../ui";

export default function Chain() {
  const { symbol, setSymbol, draft, setDraft } = useApp();
  const nav = useNavigate();
  const exps = useAsync(() => api.get(`/market/expirations/${symbol}`), [symbol], !!symbol);
  const list: any[] = exps.data?.data || [];
  const [exp, setExp] = useState("");
  const [type, setType] = useState<"call" | "put">("call");
  const [range, setRange] = useState(10);
  const [pick, setPick] = useState<any>(null);
  const atmRef = useRef<HTMLTableRowElement | null>(null);
  const boxRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (list.length && !list.find((e) => e.date === exp)) setExp((list.find((e) => e.dte >= 25) || list[0]).date);
  }, [exps.data]); // eslint-disable-line
  const ch = useAsync(() => api.get(`/market/chain/${symbol}`, { expiration: exp }), [symbol, exp], !!symbol && !!exp);
  const spot: number | undefined = ch.data?.underlying?.price;
  const rows = useMemo(() => (ch.data?.data || [])
    .filter((r: any) => r.option_type === type && (!spot || Math.abs(r.strike / spot - 1) <= range / 100))
    .sort((a: any, b: any) => a.strike - b.strike), [ch.data, type, range, spot]);
  const atmStrike = useMemo(() => rows.length && spot ? rows.reduce((b: any, r: any) => Math.abs(r.strike - spot) < Math.abs(b.strike - spot) ? r : b).strike : null, [rows, spot]);
  // centre the at-the-money strike inside the table box only (the page itself does not jump)
  useEffect(() => {
    const box = boxRef.current, row = atmRef.current;
    if (box && row) box.scrollTop = row.offsetTop - box.clientHeight / 2 + row.clientHeight / 2;
  }, [atmStrike, exp, type]);
  const modelled = ch.data?.quality === "modelled";
  const draftCount = draft.symbol === symbol ? draft.legs.length : 0;

  const add = (r: any, side: "buy" | "sell", qty: number) => {
    const leg: Leg = { kind: "option", option_type: r.option_type, side, quantity: qty, strike: r.strike, expiration: r.expiration,
      iv: r.iv, symbol, contract_symbol: r.contract_symbol };
    setDraft((d) => ({ symbol, legs: d.symbol === symbol ? [...d.legs, leg] : [leg], template_id: null, strategy_id: d.symbol === symbol ? d.strategy_id : null }));
    setPick(null);
  };

  return (
    <div>
      <div className="card"><SymbolSearch value={symbol} onPick={setSymbol} /></div>
      {!symbol && <div className="empty">Choose an underlying first.</div>}
      <Err e={exps.error} />
      {list.length > 0 && (
        <div className="card">
          <div className="chips">
            {list.map((e) => <button key={e.date} className={"chip " + (e.date === exp ? "on" : "")} onClick={() => setExp(e.date)}>{e.date.slice(5)} · {e.dte}d</button>)}
          </div>
          <div className="row mt">
            <div className="grow"><Seg value={type} onChange={setType} options={[{ value: "call", label: "Calls" }, { value: "put", label: "Puts" }]} /></div>
            <div style={{ width: 150 }}><Seg value={range} onChange={setRange} options={[{ value: 5, label: "5%" }, { value: 10, label: "10%" }, { value: 25, label: "25%" }]} /></div>
          </div>
          {ch.data && (
            <div className="row between mt small">
              <span className="sec">Spot <b className="mono">{money(spot)}</b> <Quality q={ch.data.underlying?.quality} /></span>
              <Quality q={ch.data.quality} asOf={ch.data.as_of} stale={ch.data.stale} />
            </div>
          )}
        </div>
      )}
      <Err e={ch.error} />
      {modelled && <div className="alert warn small">Modelled option prices (computed from the live share price), not market quotes. No volume or open interest.</div>}
      {ch.data && !modelled && <Warn items={ch.data.warnings} />}
      <Loading on={ch.loading && !ch.data} />
      {rows.length > 0 && (
        <div className="card" style={{ padding: "4px 8px" }}>
          <div ref={boxRef} style={{ maxHeight: "58vh", overflowY: "auto", position: "relative" }}>
          <table className="t">
            <thead style={{ position: "sticky", top: 0, background: "var(--surface)", zIndex: 1 }}><tr><th className="l">Strike</th><th>Bid</th><th>Ask</th><th>IV</th><th>Δ</th><th>{modelled ? "Θ/day" : "OI"}</th></tr></thead>
            <tbody>{rows.map((r: any) => {
              const itm = spot !== undefined && (type === "call" ? r.strike < spot : r.strike > spot);
              const atm = r.strike === atmStrike;
              return (
                <tr key={r.contract_symbol || r.strike} ref={atm ? atmRef : undefined} className={"tap " + (atm ? "atm" : "")} onClick={() => setPick(r)}>
                  <td className={"l mono " + (itm ? "itm" : "")}><b>{num(r.strike, r.strike % 1 ? 1 : 0)}</b></td>
                  <td className="mono">{num(r.bid)}</td><td className="mono">{num(r.ask)}</td>
                  <td>{pct(r.iv, 1)}</td><td>{num(r.greeks?.delta, 2)}</td>
                  <td>{modelled ? num(r.greeks?.theta, 2) : (r.open_interest ?? "—")}</td>
                </tr>
              );
            })}</tbody>
          </table>
          </div>
          <div className="muted tiny" style={{ padding: "6px 2px" }}>Tap a strike to buy or sell it. Shaded strike = nearest to spot.</div>
        </div>
      )}
      {draftCount > 0 && (
        <button className="primary block" onClick={() => nav("/trade")}>Review strategy ({draftCount} leg{draftCount === 1 ? "" : "s"}) →</button>
      )}
      <PickSheet r={pick} onClose={() => setPick(null)} onAdd={add} />
    </div>
  );
}

function PickSheet({ r, onClose, onAdd }: { r: any; onClose: () => void; onAdd: (r: any, side: "buy" | "sell", qty: number) => void }) {
  const [qty, setQty] = useState(1);
  useEffect(() => setQty(1), [r]);
  if (!r) return null;
  return (
    <Sheet open onClose={onClose} title={`${r.underlying} ${r.expiration} ${r.strike} ${r.option_type}`}>
      <div className="stats three mb">
        <Stat k="Bid" v={num(r.bid)} /><Stat k="Ask" v={num(r.ask)} /><Stat k="Mid" v={num(r.mid)} />
        <Stat k="IV" v={pct(r.iv, 1)} /><Stat k="Delta" v={num(r.greeks?.delta, 3)} /><Stat k="Theta /day" v={num(r.greeks?.theta, 3)} />
        <Stat k="Gamma" v={num(r.greeks?.gamma, 4)} /><Stat k="Vega /pt" v={num(r.greeks?.vega, 3)} />
        <Stat k="Spread" v={r.spread_pct !== undefined && r.spread_pct !== null ? pct(r.spread_pct, 1) : "—"} />
      </div>
      {r.liquidity_flags?.length > 0 && <div className="mb">{r.liquidity_flags.map((f: string) => <span key={f} className="flag">{f.replace(/_/g, " ")}</span>)}</div>}
      <label className="f mb">Contracts
        <div className="row">
          <button className="sm" onClick={() => setQty(Math.max(1, qty - 1))}>−</button>
          <span className="mono" style={{ minWidth: 30, textAlign: "center" }}>{qty}</span>
          <button className="sm" onClick={() => setQty(qty + 1)}>+</button>
        </div>
      </label>
      <div className="row">
        <button className="grow" onClick={() => onAdd(r, "sell", qty)}>Sell (at bid {num(r.bid)})</button>
        <button className="primary grow" onClick={() => onAdd(r, "buy", qty)}>Buy (at ask {num(r.ask)})</button>
      </div>
      <div className="muted tiny mt">Adds a leg to the strategy on the Trade tab. Nothing is executed until you review and submit.</div>
    </Sheet>
  );
}
