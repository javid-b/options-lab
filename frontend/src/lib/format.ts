export const isNum = (v: any): v is number => typeof v === "number" && isFinite(v);

export function money(v: any, dp = 2, signed = false): string {
  if (!isNum(v)) return "—";
  if (Math.abs(v) < 0.5 * Math.pow(10, -dp)) v = 0;
  const s = Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp });
  const sign = v < 0 ? "-" : signed && v > 0 ? "+" : "";
  return `${sign}$${s}`;
}
export function num(v: any, dp = 2, signed = false): string {
  if (!isNum(v)) return "—";
  const s = v.toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp });
  return signed && v > 0 ? "+" + s : s;
}
export function pct(v: any, dp = 1, signed = false): string {
  if (!isNum(v)) return "—";
  const s = (v * 100).toFixed(dp) + "%";
  return signed && v > 0 ? "+" + s : s;
}
export function compact(v: any): string {
  if (!isNum(v)) return "—";
  const a = Math.abs(v);
  if (a >= 1e12) return (v / 1e12).toFixed(2) + "T";
  if (a >= 1e9) return (v / 1e9).toFixed(2) + "B";
  if (a >= 1e6) return (v / 1e6).toFixed(2) + "M";
  if (a >= 1e3) return (v / 1e3).toFixed(1) + "K";
  return v.toFixed(0);
}
export const cls = (v: any) => (isNum(v) ? (v > 0 ? "pos" : v < 0 ? "neg" : "") : "");
export const today = () => new Date().toISOString().slice(0, 10);
export function addDays(d: string, n: number): string {
  const x = new Date(d + "T00:00:00Z");
  x.setUTCDate(x.getUTCDate() + n);
  return x.toISOString().slice(0, 10);
}
export function daysBetween(a: string, b: string): number {
  return Math.round((new Date(b + "T00:00:00Z").getTime() - new Date(a + "T00:00:00Z").getTime()) / 86400000);
}
export function legLabel(l: any): string {
  if (l.kind === "stock") return `${l.side === "buy" ? "+" : "-"}${l.quantity} sh`;
  return `${l.side === "buy" ? "+" : "-"}${l.quantity} ${l.expiration} ${l.strike} ${l.option_type === "call" ? "C" : "P"}`;
}
export function timeAgo(iso?: string): string {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return `${Math.max(0, Math.round(s))}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return new Date(iso).toLocaleString();
}
