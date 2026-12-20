import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, Draft } from "./api";

type Account = { id: number; name: string; kind: string; starting_capital: number; cash: number; settings: any;
  clock_date?: string | null; session_id?: number | null };

type Ctx = {
  accounts: Account[];
  accountId: number | null;
  setAccountId: (id: number) => void;
  account: Account | null;
  refreshAccounts: () => Promise<void>;
  draft: Draft;
  setDraft: (d: Draft | ((p: Draft) => Draft)) => void;
  symbol: string;
  setSymbol: (s: string) => void;
  tick: number;
  bump: () => void;
};

const AppCtx = createContext<Ctx>(null as any);

function load<T>(k: string, d: T): T {
  try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch { return d; }
}
function save(k: string, v: any) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* storage unavailable */ } }

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [accountId, setAccountIdS] = useState<number | null>(load("ol.account", null));
  const [draft, setDraftS] = useState<Draft>(load("ol.draft", { symbol: "", legs: [] }));
  const [symbol, setSymbolS] = useState<string>(load("ol.symbol", ""));
  const [tick, setTick] = useState(0);

  const refreshAccounts = useCallback(async () => {
    const a = await api.get<Account[]>("/accounts");
    setAccounts(a);
    setAccountIdS((cur) => {
      const ok = a.find((x) => x.id === cur);
      const id = ok ? cur : a.find((x) => x.kind === "paper")?.id ?? a[0]?.id ?? null;
      save("ol.account", id);
      return id;
    });
  }, []);
  useEffect(() => { refreshAccounts().catch(() => undefined); }, [refreshAccounts]);

  const setAccountId = (id: number) => { setAccountIdS(id); save("ol.account", id); };
  const setDraft = (d: Draft | ((p: Draft) => Draft)) => setDraftS((p) => {
    const n = typeof d === "function" ? (d as any)(p) : d;
    save("ol.draft", n);
    return n;
  });
  const setSymbol = (s: string) => { setSymbolS(s.toUpperCase()); save("ol.symbol", s.toUpperCase()); };
  const account = accounts.find((a) => a.id === accountId) || null;
  return (
    <AppCtx.Provider value={{ accounts, accountId, setAccountId, account, refreshAccounts, draft, setDraft, symbol,
      setSymbol, tick, bump: () => setTick((t) => t + 1) }}>
      {children}
    </AppCtx.Provider>
  );
}

export const useApp = () => useContext(AppCtx);

export function useAsync<T>(fn: () => Promise<T>, deps: any[], enabled = true) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const run = useCallback(async () => {
    if (!enabled) return;
    setLoading(true);
    setError(null);
    try { setData(await fn()); } catch (e: any) { setError(e.message || String(e)); } finally { setLoading(false); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { run(); }, [run]);
  return { data, error, loading, reload: run, setData };
}
