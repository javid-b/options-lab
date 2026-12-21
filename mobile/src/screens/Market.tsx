import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { MultiLine } from "@shared/components/charts";
import { api } from "@shared/lib/api";
import { useApp, useAsync } from "@shared/lib/store";
import { Err, Loading, Quality, Seg, Stat, SymbolSearch, Warn, cls, money, num, pct } from "../ui";
import { compact } from "@shared/lib/format";

const RANGES = [{ value: 30, label: "1M" }, { value: 91, label: "3M" }, { value: 182, label: "6M" }, { value: 365, label: "1Y" }, { value: 1825, label: "5Y" }];

export default function Market() {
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
      <div className="card"><SymbolSearch value={symbol} onPick={setSymbol} placeholder="Search ticker or company (e.g. SPY, Nvidia)" /></div>
      {!symbol && <div className="empty">Search for a US stock or ETF.</div>}
      <Err e={q.error} />
      <Loading on={q.loading && !d} />
      {d && (
        <div className="card">
          <div className="row between">
            <div><div className="t1" style={{ fontSize: 20, fontWeight: 700 }}>{d.symbol}</div><div className="sec small">{d.name}</div></div>
            <Quality q={q.data.quality} asOf={q.data.as_of} stale={q.data.stale} />
          </div>
          <div className="row mt" style={{ alignItems: "baseline" }}>
            <span className="big">{money(d.price)}</span>
            {d.change !== null && d.change !== undefined && <span className={cls(d.change)}>{money(d.change, 2, true)} ({num(d.change_pct, 2, true)}%)</span>}
          </div>
          <Warn items={q.data.warnings} />
          <div className="stats mt">
            <Stat k="Prev close" v={money(d.prev_close)} />
            <Stat k="Volume" v={d.volume ? compact(d.volume) : "—"} />
            <Stat k="ATM implied vol" v={pct(iv.data?.iv, 1)} h={iv.data?.source || iv.error || undefined} />
            <Stat k="Market cap" v={d.market_cap ? compact(d.market_cap) : "—"} h={d.market_cap ? undefined : "not provided"} />
          </div>
          <div className="row mt">
            <button className="grow" onClick={() => nav("/chain")}>Option chain</button>
            <button className="primary grow" onClick={() => { setDraft({ symbol: d.symbol, legs: [] }); nav("/trade"); }}>Build strategy</button>
          </div>
        </div>
      )}
      {symbol && (
        <div className="card">
          <div className="row between mb"><h2 style={{ margin: 0 }}>Price history</h2>{h.data && <Quality q={h.data.quality === "simulated" ? "simulated" : "historical"} />}</div>
          <Seg value={days} onChange={setDays} options={RANGES} />
          <Err e={h.error} />
          {bars.length > 1 && (
            <>
              <div className="small sec mt">Change over period: <span className={cls(last - first)}>{pct(last / first - 1, 2, true)}</span> · {bars.length} sessions · daily close (not split-adjusted)</div>
              <MultiLine data={bars} xKey="date" height={220} lines={[{ key: "close", name: "Close", color: "var(--series-1)" }]}
                yFmt={(v) => num(v, 0)} xFmt={(v: string) => v.slice(2)} />
            </>
          )}
        </div>
      )}
    </div>
  );
}
