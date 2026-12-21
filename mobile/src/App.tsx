import { useEffect, useState } from "react";
import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { api } from "@shared/lib/api";
import { useApp } from "@shared/lib/store";
import Home from "./screens/Home";
import Market from "./screens/Market";
import Chain from "./screens/Chain";
import Trade from "./screens/Trade";
import Portfolio from "./screens/Portfolio";
import More, { History, SettingsScreen } from "./screens/More";
import Scenario from "./screens/Scenario";
import Simulate from "./screens/Simulate";
import Compare from "./screens/Compare";
import Backtest from "./screens/Backtest";
import Risk from "./screens/Risk";

const TITLES: Record<string, string> = { "/": "Options Lab", "/market": "Market", "/chain": "Option chain", "/trade": "Trade",
  "/portfolio": "Portfolio", "/more": "More", "/history": "Trade history", "/settings": "Settings", "/scenario": "Scenarios",
  "/simulate": "Simulator", "/compare": "Compare", "/backtest": "Backtest", "/risk": "Risk" };
const MORE_ROUTES = ["/more", "/history", "/settings", "/compare", "/backtest", "/risk", "/simulate", "/scenario"];

const I = {
  home: <path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z" />,
  market: <path d="M3 17l5-6 4 4 8-9M15 6h5v5" />,
  trade: <path d="M12 5v14M5 12h14" />,
  portfolio: <path d="M4 7h16v12H4zM9 7V5h6v2M4 12h16" />,
  more: <path d="M5 12h.01M12 12h.01M19 12h.01" />,
};
const Icon = ({ d }: { d: JSX.Element }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round">{d}</svg>
);

export default function App() {
  const { accounts, accountId, setAccountId } = useApp();
  const loc = useLocation();
  const [online, setOnline] = useState(navigator.onLine);
  const [prov, setProv] = useState<any>(null);
  useEffect(() => {
    const on = () => setOnline(true), off = () => setOnline(false);
    window.addEventListener("online", on); window.addEventListener("offline", off);
    return () => { window.removeEventListener("online", on); window.removeEventListener("offline", off); };
  }, []);
  useEffect(() => { api.get("/market/providers").then(setProv).catch(() => undefined); }, [loc.pathname === "/settings"]);
  useEffect(() => { window.scrollTo(0, 0); }, [loc.pathname]);
  return (
    <>
      {!online && <div className="offline">Offline: prices and positions need a connection to the server.</div>}
      <header className="top">
        <h1>{TITLES[loc.pathname] || "Options Lab"}</h1>
        {prov?.options_source === "modelled" && <span className="badge q-modelled" title="Option prices are modelled from the live share price">opt: modelled</span>}
        <div className="acct">
          {accounts.length > 0 && (
            <select aria-label="Account" value={accountId ?? ""} onChange={(e) => setAccountId(Number(e.target.value))}>
              {accounts.map((a) => <option key={a.id} value={a.id}>{a.name}{a.kind === "simulation" ? " (sim)" : ""}</option>)}
            </select>
          )}
        </div>
      </header>
      <main className="page">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/market" element={<Market />} />
          <Route path="/chain" element={<Chain />} />
          <Route path="/trade" element={<Trade />} />
          <Route path="/portfolio" element={<Portfolio />} />
          <Route path="/more" element={<More />} />
          <Route path="/history" element={<History />} />
          <Route path="/settings" element={<SettingsScreen onSaved={() => api.get("/market/providers").then(setProv)} />} />
          <Route path="/scenario" element={<Scenario />} />
          <Route path="/simulate" element={<Simulate />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/backtest" element={<Backtest />} />
          <Route path="/risk" element={<Risk />} />
          <Route path="*" element={<Home />} />
        </Routes>
      </main>
      <nav className="tabs">
        <NavLink to="/" end className={({ isActive }) => (isActive ? "on" : "")}><Icon d={I.home} />Home</NavLink>
        <NavLink to="/market" className={({ isActive }) => (isActive || loc.pathname === "/chain" ? "on" : "")}><Icon d={I.market} />Market</NavLink>
        <NavLink to="/trade" className={({ isActive }) => (isActive ? "on" : "")}><Icon d={I.trade} />Trade</NavLink>
        <NavLink to="/portfolio" className={({ isActive }) => (isActive ? "on" : "")}><Icon d={I.portfolio} />Portfolio</NavLink>
        <NavLink to="/more" className={({ isActive }) => (isActive || MORE_ROUTES.includes(loc.pathname) ? "on" : "")}><Icon d={I.more} />More</NavLink>
      </nav>
    </>
  );
}
