"use client";

export default function AppError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="card" style={{ maxWidth: 520, margin: "40px auto", padding: 24 }}>
      <h2 style={{ fontFamily: "Syne, sans-serif", fontSize: 18, fontWeight: 700, marginBottom: 8 }}>
        Something went wrong
      </h2>
      <p style={{ color: "var(--text2)", fontSize: 12, marginBottom: 16, wordBreak: "break-word" }}>
        {error?.message || "An unexpected UI error occurred on this page."}
      </p>
      <button className="btn-primary" onClick={reset}>
        Try again
      </button>
    </div>
  );
}
