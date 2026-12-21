import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import AuthGate from "@shared/components/AuthGate";
import { AppProvider } from "@shared/lib/store";
import "./mobile.css";

// Remember that this device prefers the phone interface (the desktop page redirects phones here).
try { localStorage.setItem("options-lab.ui", "mobile"); } catch { /* storage unavailable */ }

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => { navigator.serviceWorker.register("/m/sw.js", { scope: "/m/" }).catch(() => undefined); });
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter basename="/m">
      <AuthGate>
        <AppProvider>
          <App />
        </AppProvider>
      </AuthGate>
    </BrowserRouter>
  </React.StrictMode>,
);
