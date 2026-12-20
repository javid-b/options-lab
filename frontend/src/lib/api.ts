export class ApiError extends Error {
  status: number;
  details: any;
  constructor(message: string, status: number, details?: any) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

// Access token for a hosted server (OPTIONS_LAB_API_TOKEN). Kept in this browser only.
const TOKEN_KEY = "options-lab.api-token";
export function getToken(): string {
  try { return localStorage.getItem(TOKEN_KEY) || ""; } catch { return ""; }
}
export function setToken(t: string) {
  try { if (t) localStorage.setItem(TOKEN_KEY, t); else localStorage.removeItem(TOKEN_KEY); } catch { /* storage unavailable */ }
}

async function req<T = any>(method: string, path: string, body?: any, params?: Record<string, any>): Promise<T> {
  let url = "/api" + path;
  if (params) {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== "") qs.set(k, String(v)); });
    const s = qs.toString();
    if (s) url += "?" + s;
  }
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const tok = getToken();
  if (tok) headers["Authorization"] = `Bearer ${tok}`;
  const res = await fetch(url, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  let data: any = null;
  const text = await res.text();
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (res.status === 401 && data && data.code === "auth_required") {
    window.dispatchEvent(new Event("options-lab:auth-required"));
  }
  if (!res.ok) {
    let msg = (data && (data.error || data.detail)) || res.statusText;
    if (Array.isArray(msg)) msg = msg.map((d: any) => `${(d.loc || []).join(".")}: ${d.msg}`).join("; ");
    throw new ApiError(String(msg), res.status, data && data.details);
  }
  return data as T;
}

export const api = {
  get: <T = any>(p: string, params?: Record<string, any>) => req<T>("GET", p, undefined, params),
  post: <T = any>(p: string, body?: any) => req<T>("POST", p, body ?? {}),
  put: <T = any>(p: string, body?: any) => req<T>("PUT", p, body ?? {}),
  patch: <T = any>(p: string, body?: any) => req<T>("PATCH", p, body ?? {}),
  del: <T = any>(p: string) => req<T>("DELETE", p),
};

export type Leg = {
  kind: "option" | "stock";
  option_type: "call" | "put" | null;
  side: "buy" | "sell";
  quantity: number;
  strike: number | null;
  expiration: string | null;
  entry_price?: number | null;
  iv?: number | null;
  multiplier?: number | null;
  symbol?: string;
  contract_symbol?: string | null;
};

export type Draft = {
  symbol: string;
  legs: Leg[];
  template_id?: string | null;
  name?: string;
  strategy_id?: number | null;
  expirations?: string[];
};
