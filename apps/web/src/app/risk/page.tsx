"use client";
import { useState, useEffect } from "react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { useQueryClient } from "@tanstack/react-query";
import { useRiskDashboard, useRiskEvents, useRiskProfile } from "@/hooks/useApi";

export default function RiskPage() {
  const { data: riskProfile, isLoading, error } = useRiskProfile();
  const { data: riskDash } = useRiskDashboard();
  const { data: riskEvents = [] } = useRiskEvents(20);
  const [profile, setProfile] = useState({
    max_daily_loss: 5000,
    max_trade_loss: 1000,
    max_positions: 10,
    max_order_value: 50000,
    max_margin_pct: 80,
    start_time: "09:15",
    end_time: "15:15",
    blacklist: "",
    whitelist: "",
    kill_switch: false,
    max_loss_guard: true,
    margin_guard: true,
    duplicate_order_protection: true,
    time_window_filter: true,
  });
  const qc = useQueryClient();
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    if (!riskProfile) return;
    setProfile(p => ({ ...p, max_daily_loss: riskProfile.max_daily_loss, max_positions: riskProfile.max_open_positions,
      max_order_value: riskProfile.max_order_value, max_margin_pct: riskProfile.max_margin_pct,
      blacklist: (riskProfile.symbol_blacklist ?? []).join(", ") }));
  }, [riskProfile]);
  const RISK_METRICS = [
    { label: "INR Loss Used", current: Math.max(0, -Number(riskDash?.daily_pnl ?? 0)), limit: Number(riskDash?.daily_loss_limit ?? 5000), unit: "₹", color: "var(--green)", pct: Number(riskDash?.daily_loss_used_pct ?? 0) },
    { label: "INR Paper Exposure", current: Number(riskDash?.margin_used_pct ?? 0), limit: Number(riskDash?.max_margin_pct ?? 80), unit: "%", color: "var(--amber)", pct: Number(riskDash?.margin_used_pct ?? 0) },
    { label: "INR Open Positions", current: Number(riskDash?.open_positions ?? 0), limit: Number(riskDash?.max_positions ?? 10), unit: "", color: "var(--blue)", pct: Number(riskDash?.positions_used_pct ?? 0) },
  ];
  const update = (k: string, v: unknown) => setProfile(p => ({ ...p, [k]: v }));
  const save = async () => {
    setSaving(true);
    try {
      const { data } = await api.post("/risk/profiles", {
        name: "Paper profile " + new Date().toISOString(),
        max_daily_loss: profile.max_daily_loss, max_trade_loss: 1000,
        max_open_positions: profile.max_positions, max_order_value: profile.max_order_value,
        max_margin_pct: profile.max_margin_pct, allowed_hours_start: null, allowed_hours_end: null,
        symbol_blacklist: profile.blacklist.split(",").map(s => s.trim().toUpperCase()).filter(Boolean),
      });
      await api.post("/risk/profiles/" + data.id + "/activate");
      await qc.invalidateQueries({ queryKey: ["risk"] });
      toast.success("Paper risk profile activated");
    } catch { toast.error("Risk profile could not be saved"); }
    finally { setSaving(false); }
  };
  const triggerKill = async () => {
    const stopped = riskDash?.kill_switch_active;
    if (!confirm(stopped ? "Unlock paper entries? Bots remain stopped." : "Stop bots and block buys? Manual exits remain allowed.")) return;
    try {
      await api.post(stopped ? "/bots/resume-trading" : "/bots/kill-all");
      await qc.invalidateQueries({ queryKey: ["risk"] });
      await qc.invalidateQueries({ queryKey: ["bots"] });
      toast.success(stopped ? "Paper entries unlocked" : "Emergency stop active");
    } catch { toast.error("Emergency control failed"); }
  };

  return (
    <div style={{ maxWidth: 960 }}>
      <div style={{ marginBottom: 24 }}>
        <h1 style={{ fontFamily: "Syne, sans-serif", fontSize: 20, fontWeight: 700 }}>Risk Center</h1>
        <p style={{ color: "var(--text3)", fontSize: 11, marginTop: 3 }}>
          Monitor INR paper risk exposure and tighten entry limits. USDT uses separate limits.
        </p>
      </div>
      {isLoading && <div style={{ marginBottom: 12, color: "var(--text3)", fontSize: 12 }}>Loading...</div>}
      {error && <div style={{ marginBottom: 12, color: "var(--red)", fontSize: 12 }}>Failed to load risk data</div>}

      {/* Live risk meters */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 12, marginBottom: 20 }}>
        {RISK_METRICS.map((m) => (
          <div key={m.label} className="card">
            <div style={{ fontSize: 10, color: "var(--text3)", fontFamily: "Syne, sans-serif", textTransform: "uppercase", letterSpacing: "0.8px", marginBottom: 8 }}>{m.label}</div>
            <div style={{ display: "flex", alignItems: "baseline", gap: 4, marginBottom: 8 }}>
              <span style={{ fontFamily: "Syne, sans-serif", fontSize: 18, fontWeight: 700, color: "var(--text)" }}>
                {m.unit === "₹" ? `₹${m.current.toLocaleString("en-IN")}` : `${m.current}${m.unit}`}
              </span>
              <span style={{ fontSize: 11, color: "var(--text3)" }}>
                / {m.unit === "₹" ? `₹${m.limit.toLocaleString("en-IN")}` : `${m.limit}${m.unit}`}
              </span>
            </div>
            <div style={{ height: 5, background: "var(--bg3)", borderRadius: 3, overflow: "hidden" }}>
              <div style={{ height: "100%", width: `${m.pct}%`, background: m.color, borderRadius: 3, transition: "width 0.5s" }} />
            </div>
            <div style={{ fontSize: 10, color: "var(--text3)", marginTop: 5, textAlign: "right" }}>{m.pct}% used</div>
          </div>
        ))}
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>

        {/* Kill switch + Guards */}
        <div className="card">
          <SectionTitle>Emergency Controls</SectionTitle>

          {/* Kill switch */}
          <button
            onClick={triggerKill}
            style={{
              width: "100%", padding: "12px",
              background: riskDash?.kill_switch_active ? "var(--red)" : "rgba(255,71,87,0.08)",
              border: "2px solid rgba(255,71,87,0.4)", borderRadius: 8,
              color: riskDash?.kill_switch_active ? "#fff" : "var(--red)",
              fontFamily: "Syne, sans-serif", fontSize: 14, fontWeight: 700,
              cursor: "pointer", marginBottom: 16, letterSpacing: "0.5px",
            }}
          >
            {riskDash?.kill_switch_active ? "UNLOCK PAPER ENTRIES" : "⊘ STOP ALL BOTS"}
          </button>

          <p style={{ color: "var(--text3)", fontSize: 12 }}>The server enforces cash, order value, symbol restrictions, position count, exposure and daily loss limits for new buys. Manual exits remain available.</p>
        </div>

        {/* Limits config */}
        <div className="card">
          <SectionTitle>Risk Limits</SectionTitle>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
            <Field label="Max Daily Loss (₹)">
              <input type="number" value={profile.max_daily_loss} onChange={(e) => update("max_daily_loss", +e.target.value)} style={inputSt} />
            </Field>
            <Field label="Max Open Positions">
              <input type="number" value={profile.max_positions} onChange={(e) => update("max_positions", +e.target.value)} style={inputSt} />
            </Field>
            <Field label="Max Order Value (₹)">
              <input type="number" value={profile.max_order_value} onChange={(e) => update("max_order_value", +e.target.value)} style={inputSt} />
            </Field>
            <Field label="Max Margin Usage (%)">
              <input type="number" value={profile.max_margin_pct} onChange={(e) => update("max_margin_pct", +e.target.value)} style={inputSt} />
            </Field>
          </div>

          <Field label="Symbol Blacklist (comma-separated)" style={{ marginTop: 10 }}>
            <input placeholder="SYMBOL1, SYMBOL2" value={profile.blacklist} onChange={(e) => update("blacklist", e.target.value)} style={inputSt} />
          </Field>

          <button onClick={save} disabled={saving} style={{ marginTop: 14, width: "100%", padding: "9px", background: "var(--blue)", border: "none", borderRadius: 7, color: "#fff", fontFamily: "Syne, sans-serif", fontSize: 12, fontWeight: 600, cursor: "pointer" }}>
            {saving ? "Saving…" : "Activate Risk Profile"}
          </button>
        </div>
      </div>

      {/* Recent risk events */}
      <div className="card" style={{ marginTop: 16 }}>
        <SectionTitle>Recent Risk Events</SectionTitle>
        {(riskEvents as any[]).map((e: any, i: number) => (
          <div key={i} style={{ display: "flex", gap: 12, padding: "9px 0", borderBottom: i < 2 ? "1px solid var(--border)" : "none" }}>
            <span style={{ fontSize: 10, color: "var(--text3)", fontFamily: "IBM Plex Mono, monospace", minWidth: 40 }}>
              {e.occurred_at ? new Date(e.occurred_at).toLocaleTimeString("en-IN", { hour12: false }) : "--:--"}
            </span>
            <span style={{ width: 8, height: 8, borderRadius: "50%", background: e.severity === "high" ? "var(--red)" : e.severity === "medium" ? "var(--amber)" : "var(--blue)", flexShrink: 0, marginTop: 3 }} />
            <span style={{ fontSize: 11, color: "var(--text2)" }}>{e.message}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function SectionTitle({ children }: { children: React.ReactNode }) {
  return <div style={{ fontFamily: "Syne, sans-serif", fontSize: 12, fontWeight: 600, marginBottom: 14, paddingBottom: 10, borderBottom: "1px solid var(--border)" }}>{children}</div>;
}

function Field({ label, children, style }: { label: string; children: React.ReactNode; style?: React.CSSProperties }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 5, ...style }}>
      <label style={{ fontSize: 10, color: "var(--text3)", fontFamily: "Syne, sans-serif", textTransform: "uppercase", letterSpacing: "0.8px" }}>{label}</label>
      {children}
    </div>
  );
}

const inputSt: React.CSSProperties = {
  background: "var(--bg3)", border: "1px solid var(--border2)", borderRadius: 6,
  padding: "6px 10px", color: "var(--text)", fontFamily: "IBM Plex Mono, monospace",
  fontSize: 12, outline: "none", width: "100%",
};
