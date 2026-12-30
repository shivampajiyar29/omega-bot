export default function LiveTradingRoute() {
  return <div className="card" style={{ maxWidth: 650, padding: 24 }}>
    <h1 style={{ fontSize: 22, fontWeight: 700, marginBottom: 12 }}>Live trading disabled</h1>
    <p style={{ color: "var(--text2)", marginBottom: 16 }}>This release is paper-only. Broker integrations have not been validated for live execution. No real orders will be submitted.</p>
    <a href="/trading" style={{ color: "var(--blue)" }}>Open paper trading</a>
  </div>;
}
