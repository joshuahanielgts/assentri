import { useEffect, useState } from "react";

interface HealthResponse {
  status: "ok" | "error";
  profile?: string;
  model?: string;
  base_url?: string;
  error?: string;
}

interface PingResponse {
  status: "ok" | "error";
  profile?: string;
  model?: string;
  reply?: string;
  error?: string;
}

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [pingResult, setPingResult] = useState<PingResponse | null>(null);
  const [pinging, setPinging] = useState(false);

  const loadHealth = async () => {
    setLoading(true);
    try {
      const response = await fetch("/api/health");
      const data = (await response.json()) as HealthResponse;
      setHealth(data);
    } catch (err) {
      setHealth({
        status: "error",
        error: err instanceof Error ? err.message : "Failed to reach backend",
      });
    } finally {
      setLoading(false);
    }
  };

  const runPing = async () => {
    setPinging(true);
    setPingResult(null);
    try {
      const response = await fetch("/api/llm/ping");
      const data = (await response.json()) as PingResponse;
      setPingResult(data);
    } catch (err) {
      setPingResult({
        status: "error",
        error: err instanceof Error ? err.message : "Failed to ping LLM",
      });
    } finally {
      setPinging(false);
    }
  };

  useEffect(() => {
    void loadHealth();
  }, []);

  return (
    <main className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-6">
      <section className="w-full max-w-lg rounded-xl border border-slate-800 bg-slate-900/80 p-6 shadow-xl space-y-5">
        <header className="flex items-center justify-between border-b border-slate-800 pb-4">
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-white">ASSENTRI</h1>
            <p className="text-xs text-slate-400">Local Supervised Coding Agent</p>
          </div>
          <span className="rounded-full border border-slate-700 bg-slate-800 px-3 py-1 text-xs font-mono text-slate-300">
            Phase 0
          </span>
        </header>

        {loading ? (
          <p className="text-sm text-slate-400">Checking backend...</p>
        ) : health?.status === "ok" ? (
          <div className="space-y-3">
            <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-emerald-300">
              <span className="h-2.5 w-2.5 rounded-full bg-emerald-400" />
              <span className="font-medium">Backend OK</span>
            </div>

            <dl className="grid grid-cols-2 gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-4 text-sm">
              <div>
                <dt className="text-xs uppercase tracking-wider text-slate-400">Profile</dt>
                <dd className="mt-1 font-mono text-slate-100">{health.profile}</dd>
              </div>
              <div>
                <dt className="text-xs uppercase tracking-wider text-slate-400">Model</dt>
                <dd className="mt-1 font-mono text-slate-100">{health.model}</dd>
              </div>
            </dl>
          </div>
        ) : (
          <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-300 space-y-1">
            <p className="font-medium">Backend Error</p>
            <p className="font-mono text-xs text-rose-200">{health?.error ?? "Unknown error"}</p>
          </div>
        )}

        <div className="flex items-center gap-3 pt-1">
          <button
            type="button"
            onClick={() => void loadHealth()}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700 transition cursor-pointer"
          >
            Refresh Health
          </button>
          <button
            type="button"
            onClick={() => void runPing()}
            disabled={pinging || health?.status !== "ok"}
            className="rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed transition cursor-pointer"
          >
            {pinging ? "Pinging LLM..." : "Ping LLM"}
          </button>
        </div>

        {pingResult && (
          <div
            className={`rounded-lg border px-4 py-3 text-xs font-mono ${
              pingResult.status === "ok"
                ? "border-indigo-500/30 bg-indigo-500/10 text-indigo-200"
                : "border-rose-500/30 bg-rose-500/10 text-rose-200"
            }`}
          >
            {pingResult.status === "ok"
              ? `LLM reply: ${pingResult.reply}`
              : `LLM error: ${pingResult.error}`}
          </div>
        )}
      </section>
    </main>
  );
}
