"use client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Toaster } from "sonner";
import { useState, useEffect } from "react";
import { BASE_URL } from "@/lib/api";

export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            refetchInterval: 10_000,
            retry: 1,
            refetchOnWindowFocus: false,
          },
        },
      })
  );

  const [auth, setAuth] = useState<"loading" | "ready" | "login" | "offline">("loading");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const check = async () => {
    try {
      const res = await fetch(BASE_URL + "/api/auth/status", { credentials: "include" });
      if (!res.ok) throw new Error();
      const data = await res.json();
      setAuth(data.authorized ? "ready" : "login");
    } catch { setAuth("offline"); }
  };
  useEffect(() => {
    void check();
    const id = setInterval(check, 60_000);
    return () => clearInterval(id);
  }, []);

  async function login(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const res = await fetch(BASE_URL + "/api/auth/login", {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      });
      if (!res.ok) throw new Error(res.status === 429 ? "Too many attempts. Try again in a minute." : "Incorrect password.");
      setPassword("");
      setAuth("ready");
    } catch (err) { setError(err instanceof Error ? err.message : "Sign-in failed."); }
  }

  return (
    <QueryClientProvider client={queryClient}>
      {auth === "ready" ? children : (
        <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 20 }}>
          <div className="card" style={{ width: "100%", maxWidth: 390, padding: 28 }}>
            <h1 style={{ fontSize: 24, fontWeight: 800, marginBottom: 8 }}>OmegaBot</h1>
            <p style={{ color: "var(--text3)", marginBottom: 18 }}>Paper trading workstation</p>
            {auth === "login" ? (
              <form onSubmit={login} style={{ display: "grid", gap: 12 }}>
                <label htmlFor="admin-password">Operator password</label>
                <input id="admin-password" type="password" autoComplete="current-password" required value={password}
                  onChange={e => setPassword(e.target.value)} style={{ background: "var(--bg3)", border: "1px solid var(--border2)", padding: 10, borderRadius: 6 }} />
                {error && <p role="alert" style={{ color: "var(--red)" }}>{error}</p>}
                <button className="btn-primary" type="submit">Sign in</button>
              </form>
            ) : <p>{auth === "offline" ? "API unavailable." : "Connecting to API…"}</p>}
            {auth === "offline" && <button onClick={check}>Retry</button>}
          </div>
        </div>
      )}
      <Toaster
        position="bottom-right"
        toastOptions={{
          style: {
            background: "var(--bg2)",
            border: "1px solid var(--border2)",
            color: "var(--text)",
            fontFamily: "Syne, sans-serif",
            fontSize: "13px",
          },
        }}
      />
    </QueryClientProvider>
  );
}
