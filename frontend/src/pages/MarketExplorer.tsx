import { useNavigate } from "react-router-dom";
import { useState } from "react";
import SymbolPicker from "../components/SymbolPicker";
import { Card, ErrorBox, Loading, Quality, Seg, Stat, Warnings } from "../components/ui";
import { MultiLine } from "../components/charts";
import { api } from "../lib/api";
import { useApp, useAsync } from "../lib/store";
import { compact, money, num, pct } from "../lib/format";

const RANGES = [{ value: 30, label: "1M" }, { value: 91, label: "3M" }, { value: 182, label: "6M" },
  { value: 365, label: "1Y" }, { value: 1825, label: "5Y" }];

export default function MarketExplorer() {
  const { symbol, setSymbol, setDraft } = useApp();
  const nav = useNavigate();
  const [days, setDays] = useState(365);
  const q = useAsync(() => api.get(`/market/quote/${symbol}`), [symbol], !!symbol);
  const h = useAsync(() => api.get(`/market/history/${symbol}`, { days }), [symbol, days], !!symbol);
  const iv = useAsync(() => api.get(`/market/atm_iv/${symbol}`), [symbol], !!symbol);
  const d = q.data?.data;
  const bars = h.data?.data || [];
  const first = bars[0]?.close, last = bars[bars.length - 1]?.close;
  return (
    <div>
      <div className="page-head">
        <div><h1>Market Explorer</h1><div className="sub">Search any US stock or ETF covered by your data provider.</div></div>
      </div>
      <div className="row mb">
        <SymbolPicker value={symbol} onPick={setSymbol} width={340} />
        {symbol && <>
          <button onClick={() => nav("/chain")}>Options chain →</button>
          <button className="primary" onClick={() => { setDraft({ symbol, legs: [] }); nav("/builder"); }}>Build strategy →</button>
        </>}
      </div>
      {!symbol && <div className="empty">Search for a ticker or company name to begin.</div>}
      <ErrorBox error={q.error} />
      <Loading on={q.loading} />
      {d && (
        <>
          <Card className="mb">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
              <div>
                <h1 style={{ marginBottom: 0 }}>{d.symbol} <span className="sec" style={{ fontWeight: 400 }}>{d.name}</span></h1>
                <span className="muted" style={{ textTransform: "uppercase", fontSize: 11 }}>{d.asset_type}{d.exchange ? " · " + d.exchange : ""}</span>
              </div>
              <Quality q={q.data.quality} asOf={q.data.as_of} provider={q.data.provider_name} stale={q.data.stale} />
            </div>
            <Warnings items={q.data.warnings} />
            <div className="grid g6">
              <Stat label="Price" value={money(d.price)} />
              <Stat label="Change" value={`${money(d.change, 2, true)} (${num(d.change_pct, 2, true)}%)`} tone={d.change} />
              <Stat label="Volume" value={compact(d.volume)} />
              <Stat label="Market cap" value={d.market_cap ? "$" + compact(d.market_cap) : "—"} hint={d.market_cap ? undefined : "not provided by source"} />
              <Stat label="Prev close" value={money(d.prev_close)} />
              <Stat label="ATM implied vol" value={pct(iv.data?.iv)} hint={iv.data?.source} />
            </div>
          </Card>
          <Card title="Price history" right={<div className="row">
            {h.data && <Quality q={h.data.quality === "simulated" ? "simulated" : "historical"} asOf={h.data.as_of} provider={h.data.provider_name} />}
            <Seg value={days} options={RANGES} onChange={setDays} /></div>}>
            <ErrorBox error={h.error} />
            {bars.length > 0 && (
              <>
                <div className="sec mb">Period change: <span className={last >= first ? "pos" : "neg"}>{pct(last / first - 1, 2, true)}</span> · {bars.length} sessions · daily close (unadjusted)</div>
                <MultiLine data={bars} xKey="date" lines={[{ key: "close", name: "Close", color: "var(--series-1)" }]}
                  yFmt={(v) => num(v, 2)} height={320} />
              </>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
