import React from "react";
import {
  Area, Bar, BarChart, CartesianGrid, ComposedChart, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip,
  XAxis, YAxis,
} from "recharts";
import { compact, money, num } from "../lib/format";

export const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)", "var(--series-5)",
  "var(--series-6)", "var(--series-7)", "var(--series-8)"];
// Raw hex needed where SVG gradients cannot take CSS variables
export const SERIES_HEX = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"];

const axis = { stroke: "#6c717b", fontSize: 11, tickLine: false } as const;
const grid = <CartesianGrid stroke="#2a2e36" strokeDasharray="0" vertical={false} />;

export function Legend({ items }: { items: { name: string; color: string; dash?: boolean }[] }) {
  if (items.length < 2) return null;
  return (
    <div className="legend">
      {items.map((i) => (
        <span key={i.name}><i style={{ background: i.dash ? "transparent" : i.color,
          borderTop: i.dash ? `2px dashed ${i.color}` : undefined }} />{i.name}</span>
      ))}
    </div>
  );
}

function TT({ active, payload, label, xFmt, yFmt }: any) {
  if (!active || !payload || !payload.length) return null;
  return (
    <div className="tt">
      <div className="k" style={{ marginBottom: 4 }}>{xFmt ? xFmt(label) : label}</div>
      {payload.filter((p: any) => p.value !== null && p.value !== undefined && !Array.isArray(p.value)).map((p: any) => (
        <div key={p.dataKey} className="row" style={{ gap: 8, justifyContent: "space-between" }}>
          <span className="row" style={{ gap: 5 }}><i style={{ width: 8, height: 8, borderRadius: 4, background: p.color,
            display: "inline-block" }} />{p.name}</span>
          <b className="mono">{yFmt ? yFmt(p.value) : num(p.value)}</b>
        </div>
      ))}
    </div>
  );
}

export type LineSpec = { key: string; name: string; color: string; dash?: boolean; width?: number };

/** P&L vs underlying price. Profit/loss split at zero; markers for spot and breakevens. */
export function PayoffChart({ data, lines, spot, breakevens = [], height = 300, marker, maxProfit, maxLoss }: {
  data: any[]; lines: LineSpec[]; spot?: number; breakevens?: number[]; height?: number;
  marker?: { x: number; y?: number } | null; maxProfit?: number | null; maxLoss?: number | null }) {
  return (
    <div>
      <Legend items={lines} />
      <ResponsiveContainer width="100%" height={height}>
        <ComposedChart data={data} margin={{ top: 20, right: 16, left: 4, bottom: 4 }}>
          {grid}
          <XAxis dataKey="x" type="number" domain={["dataMin", "dataMax"]} {...axis} tickFormatter={(v) => num(v, 0)} />
          <YAxis {...axis} width={70} tickFormatter={(v) => compact(v)} />
          <Tooltip content={<TT xFmt={(v: number) => `Underlying ${num(v, 2)}`} yFmt={(v: number) => money(v, 0, true)} />} />
          <ReferenceLine y={0} stroke="#8a8f98" />
          {maxProfit !== null && maxProfit !== undefined && <ReferenceLine y={maxProfit} stroke="#3ccf54" strokeDasharray="2 4"
            label={{ value: `Max profit ${money(maxProfit, 0)}`, fill: "#9ca0a8", fontSize: 10, position: "insideTopLeft" }} />}
          {maxLoss !== null && maxLoss !== undefined && <ReferenceLine y={maxLoss} stroke="#f0696a" strokeDasharray="2 4"
            label={{ value: `Max loss ${money(maxLoss, 0)}`, fill: "#9ca0a8", fontSize: 10, position: "insideBottomLeft" }} />}
          {spot !== undefined && <ReferenceLine x={spot} stroke="#9ca0a8" strokeDasharray="4 3"
            label={{ value: `Spot ${num(spot, 2)}`, fill: "#9ca0a8", fontSize: 10, position: "top" }} />}
          {breakevens.map((b) => <ReferenceLine key={b} x={b} stroke="#d28e05" strokeDasharray="3 3"
            label={{ value: `BE ${num(b, 2)}`, fill: "#d28e05", fontSize: 10, position: "insideBottom" }} />)}
          {marker && <ReferenceLine x={marker.x} stroke="#e8e9eb" />}
          {lines.map((l) => (
            <Line key={l.key} type="linear" dataKey={l.key} name={l.name} stroke={l.color} strokeWidth={l.width ?? 2}
              strokeDasharray={l.dash ? "5 4" : undefined} dot={false} isAnimationActive={false} />
          ))}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

export function MultiLine({ data, xKey, lines, height = 240, yFmt = (v: number) => compact(v), xFmt, refY, xType = "category" }: {
  data: any[]; xKey: string; lines: LineSpec[]; height?: number; yFmt?: (v: number) => string;
  xFmt?: (v: any) => string; refY?: number; xType?: "category" | "number" }) {
  return (
    <div>
      <Legend items={lines} />
      <ResponsiveContainer width="100%" height={height}>
        <LineChart data={data} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
          {grid}
          <XAxis dataKey={xKey} {...axis} type={xType} domain={xType === "number" ? ["dataMin", "dataMax"] : undefined}
            tickFormatter={xFmt} minTickGap={30} />
          <YAxis {...axis} width={70} tickFormatter={yFmt} domain={["auto", "auto"]} />
          <Tooltip content={<TT xFmt={xFmt} yFmt={yFmt} />} />
          {refY !== undefined && <ReferenceLine y={refY} stroke="#8a8f98" />}
          {lines.map((l) => (
            <Line key={l.key} type="linear" dataKey={l.key} name={l.name} stroke={l.color} strokeWidth={l.width ?? 2}
              strokeDasharray={l.dash ? "5 4" : undefined} dot={false} isAnimationActive={false} connectNulls />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function Histogram({ edges, counts, color = "var(--series-1)", height = 200, xFmt = (v: number) => compact(v),
  refX, splitAtZero = false }: { edges: number[]; counts: number[]; color?: string; height?: number;
  xFmt?: (v: number) => string; refX?: number; splitAtZero?: boolean }) {
  if (!edges || !edges.length) return <div className="empty">No data</div>;
  const total = counts.reduce((a, b) => a + b, 0) || 1;
  const data = counts.map((c, i) => {
    const mid = (edges[i] + edges[i + 1]) / 2;
    return { x: mid, lo: edges[i], hi: edges[i + 1], pct: (c / total) * 100,
      pos: splitAtZero && mid >= 0 ? (c / total) * 100 : null, neg: splitAtZero && mid < 0 ? (c / total) * 100 : null };
  });
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 4 }} barCategoryGap={1}>
        {grid}
        <XAxis dataKey="x" {...axis} tickFormatter={xFmt} minTickGap={24} />
        <YAxis {...axis} width={40} tickFormatter={(v) => v.toFixed(0) + "%"} />
        <Tooltip content={({ active, payload }: any) => active && payload?.length ? (
          <div className="tt"><div className="k">{xFmt(payload[0].payload.lo)} to {xFmt(payload[0].payload.hi)}</div>
            <b className="mono">{payload[0].payload.pct.toFixed(2)}% of paths</b></div>) : null} />
        {refX !== undefined && <ReferenceLine x={refX} stroke="#9ca0a8" />}
        {splitAtZero ? <>
          <Bar dataKey="pos" stackId="a" fill="var(--series-3)" radius={[3, 3, 0, 0]} isAnimationActive={false} />
          <Bar dataKey="neg" stackId="a" fill="var(--series-8)" radius={[3, 3, 0, 0]} isAnimationActive={false} />
        </> : <Bar dataKey="pct" fill={color} radius={[3, 3, 0, 0]} isAnimationActive={false} />}
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Percentile fan: 5-95 and 25-75 bands + median. */
export function FanChart({ x, bands, color = SERIES_HEX[0], height = 240, yFmt = (v: number) => compact(v), extra,
  xFmt }: { x: string[]; bands: Record<string, number[]>; color?: string; height?: number; yFmt?: (v: number) => string;
  extra?: { name: string; values: (number | null)[]; color: string } | null; xFmt?: (v: any) => string }) {
  const data = x.map((d, i) => ({ d, outer: [bands["5"][i], bands["95"][i]], inner: [bands["25"][i], bands["75"][i]],
    median: bands["50"][i], extra: extra ? extra.values[i] ?? null : null }));
  const items = [{ name: "Median", color }, { name: "25–75th pct", color: color + "88" }, { name: "5–95th pct", color: color + "44" }];
  if (extra) items.push({ name: extra.name, color: extra.color });
  return (
    <div>
      <Legend items={items} />
      <ResponsiveContainer width="100%" height={height}>
        <ComposedChart data={data} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
          {grid}
          <XAxis dataKey="d" {...axis} minTickGap={40} tickFormatter={xFmt} />
          <YAxis {...axis} width={70} tickFormatter={yFmt} domain={["auto", "auto"]} />
          <Tooltip content={({ active, payload, label }: any) => active && payload?.length ? (
            <div className="tt"><div className="k">{label}</div>
              <div>5–95%: <b className="mono">{yFmt(payload[0].payload.outer[0])} … {yFmt(payload[0].payload.outer[1])}</b></div>
              <div>25–75%: <b className="mono">{yFmt(payload[0].payload.inner[0])} … {yFmt(payload[0].payload.inner[1])}</b></div>
              <div>Median: <b className="mono">{yFmt(payload[0].payload.median)}</b></div>
              {extra && payload[0].payload.extra !== null && <div>{extra.name}: <b className="mono">{yFmt(payload[0].payload.extra)}</b></div>}
            </div>) : null} />
          <Area dataKey="outer" stroke="none" fill={color} fillOpacity={0.15} isAnimationActive={false} />
          <Area dataKey="inner" stroke="none" fill={color} fillOpacity={0.3} isAnimationActive={false} />
          <Line dataKey="median" stroke={color} strokeWidth={2} dot={false} isAnimationActive={false} />
          {extra && <Line dataKey="extra" stroke={extra.color} strokeWidth={2} dot={false} isAnimationActive={false} connectNulls />}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Diverging background for P&L heat cells (blue = profit, red = loss, gray = zero). */
export function heat(v: number, maxAbs: number): React.CSSProperties {
  if (!isFinite(v) || maxAbs <= 0) return {};
  const t = Math.min(Math.abs(v) / maxAbs, 1);
  const a = 0.12 + 0.5 * t;
  return { background: v >= 0 ? `rgba(51,140,237,${a})` : `rgba(235,98,99,${a})` };
}
