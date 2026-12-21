import { NavLink, Route, Routes } from "react-router-dom";
import { useEffect, useState } from "react";
import { api, getToken, setToken } from "./lib/api";
import { useApp } from "./lib/store";
import { money } from "./lib/format";
import Dashboard from "./pages/Dashboard";
import MarketExplorer from "./pages/MarketExplorer";
import OptionsChain from "./pages/OptionsChain";
import StrategyBuilder from "./pages/StrategyBuilder";
import ScenarioAnalysis from "./pages/ScenarioAnalysis";
import MarketSimulator from "./pages/MarketSimulator";
import StrategyComparison from "./pages/StrategyComparison";
import Backtesting from "./pages/Backtesting";
import Portfolio from "./pages/Portfolio";
import TradeHistory from "./pages/TradeHistory";
import Settings from "./pages/Settings";

const NAV = [
  ["/", "Dashboard"], ["/market", "Market Explorer"], ["/chain", "Options Chain"], ["/builder", "Strategy Builder"],
  ["/scenarios", "Scenario Analysis"], ["/simulator", "Market Simulator"], ["/compare", "Strategy Comparison"],
  ["/backtest", "Strategy Backtesting"], ["/portfolio", "My Portfolio"], ["/history", "Trade History"],
  ["/settings", "Settings"],
];

function TopBar() {
  const { accounts, accountId, setAccountId, account } = useApp();
  const [prov, setProv] = useState<any>(null);
  useEffect(() => { api.get("/market/providers").then(setProv).catch(() => setProv(null)); }, []);
  const primary = prov?.providers?.find((p: any) => p.id === prov.primary);
  return (
    <div className="topbar">
      <label className="row" style={{ gap: 6 }}>
        <span className="sec">Account</span>
        <select value={accountId ?? ""} onChange={(e) => setAccountId(Number(e.target.value))}>
          {accounts.map((a) => (
            <option key={a.id} value={a.id}>{a.kind === "simulation" ? "⏩ " : ""}{a.name}</option>
          ))}
        </select>
      </label>
      {account && <span className="muted">cash <span className="mono">{money(account.cash, 0)}</span></span>}
      {account?.kind === "simulation" && <span className="badge q-simulated">Simulation account · {account.clock_date}</span>}
      <span className="spacer" />
      {primary && (
        <span className="row" style={{ gap: 6 }}>
          <span className="sec">Data:</span>
          <span>{primary.name}</span>
          <span className={"badge q-" + primary.quality}>{primary.quality.replace(/_/g, " ")}</span>
          {prov.options_source === "modelled" && <span className="badge q-modelled"
            title="Option prices are computed from the live share price with a model volatility surface, not downloaded quotes (Settings → Market data).">options: modelled</span>}
        </span>
      )}
      <span className="muted" style={{ fontSize: 11 }}>Virtual money only · not a brokerage</span>
      <a href="/m/" style={{ fontSize: 11, color: "var(--accent)" }}
        onClick={() => { try { localStorage.setItem("options-lab.ui", "mobile"); } catch { /* storage unavailable */ } }}>Phone version</a>
      {getToken() && <button className="ghost" title="Forget the access token stored in this browser"
        onClick={() => { setToken(""); window.location.reload(); }}>Sign out</button>}
    </div>
  );
}

export default function App() {
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">Options Lab<small>Simulator & strategy research</small></div>
        <nav className="nav">
          {NAV.map(([to, label], i) => (
            <NavLink key={to} to={to} end={to === "/"}><span className="num">{i + 1}</span>{label}</NavLink>
          ))}
        </nav>
      </aside>
      <div className="main">
        <TopBar />
        <div className="page">
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/market" element={<MarketExplorer />} />
            <Route path="/chain" element={<OptionsChain />} />
            <Route path="/builder" element={<StrategyBuilder />} />
            <Route path="/scenarios" element={<ScenarioAnalysis />} />
            <Route path="/simulator" element={<MarketSimulator />} />
            <Route path="/compare" element={<StrategyComparison />} />
            <Route path="/backtest" element={<Backtesting />} />
            <Route path="/portfolio" element={<Portfolio />} />
            <Route path="/history" element={<TradeHistory />} />
            <Route path="/settings" element={<Settings />} />
          </Routes>
        </div>
      </div>
    </div>
  );
}
