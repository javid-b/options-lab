import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { AppProvider } from "./lib/store";
import AuthGate from "./components/AuthGate";
import "./styles.css";

// Phones open the phone interface (/m/) unless the user chose the desktop version on this device.
(() => {
  try {
    const pref = localStorage.getItem("options-lab.ui");
    const phone = window.matchMedia("(max-width: 760px) and (pointer: coarse)").matches;
    if (phone && pref !== "desktop") window.location.replace("/m/");
  } catch { /* storage unavailable: stay on desktop */ }
})();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <AuthGate>
        <AppProvider>
          <App />
        </AppProvider>
      </AuthGate>
    </BrowserRouter>
  </React.StrictMode>,
);
