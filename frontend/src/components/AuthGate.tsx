import { useEffect, useState } from "react";
import { api, getToken, setToken } from "../lib/api";

/** Shows a sign-in screen when the server requires an access token (hosted deployment). */
export default function AuthGate({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<"checking" | "ok" | "need" | "down">("checking");
  const [value, setValue] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const check = async () => {
    try {
      const meta = await fetch("/api/meta").then((r) => r.json());
      if (!meta.auth_required) { setState("ok"); return; }
      if (!getToken()) { setState("need"); return; }
      await api.get("/accounts");
      setState("ok");
    } catch (e: any) {
      if (e?.status === 401) { setState("need"); return; }
      setState(e?.status ? "ok" : "down");
    }
  };
  useEffect(() => {
    check();
    const on = () => setState("need");
    window.addEventListener("options-lab:auth-required", on);
    return () => window.removeEventListener("options-lab:auth-required", on);
  }, []); // eslint-disable-line

  const submit = async () => {
    setErr(null);
    setToken(value.trim());
    try { await api.get("/accounts"); setState("ok"); window.location.reload(); }
    catch (e: any) { setErr(e?.status === 401 ? "That token was not accepted." : e.message); setToken(""); }
  };

  if (state === "ok") return <>{children}</>;
  return (
    <div style={{ display: "grid", placeItems: "center", height: "100vh" }}>
      <div className="card" style={{ width: 380 }}>
        <h2 style={{ marginTop: 0 }}>Options Lab</h2>
        {state === "checking" && <div className="muted">Connecting to the server… (a free server can take about a minute to wake up)</div>}
        {state === "down" && <><div className="alert err">The server did not respond.</div>
          <button className="primary mt" onClick={() => { setState("checking"); check(); }}>Retry</button></>}
        {state === "need" && <>
          <div className="muted mb">This server requires an access token (the OPTIONS_LAB_API_TOKEN value set on the server).</div>
          <input type="password" autoFocus value={value} style={{ width: "100%" }} placeholder="Access token"
            onChange={(e) => setValue(e.target.value)} onKeyDown={(e) => e.key === "Enter" && submit()} />
          {err && <div className="alert err mt">{err}</div>}
          <button className="primary mt" disabled={!value.trim()} onClick={submit}>Sign in</button>
          <div className="muted mt" style={{ fontSize: 11 }}>The token is stored in this browser only.</div>
        </>}
      </div>
    </div>
  );
}
