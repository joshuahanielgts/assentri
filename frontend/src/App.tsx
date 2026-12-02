import { useCallback, useEffect, useState } from "react";
import {
  AgentResult,
  getHealth,
  HealthResponse,
  RepoEntry,
} from "./api";
import ChangesPanel from "./ChangesPanel";
import RepoPicker from "./RepoPicker";
import RunLog from "./RunLog";
import TaskPanel from "./TaskPanel";

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthLoading, setHealthLoading] = useState(true);
  const [healthError, setHealthError] = useState<string | null>(null);

  const [repos, setRepos] = useState<RepoEntry[]>([]);
  const [selectedRepoId, setSelectedRepoId] = useState("");
  const [lastResult, setLastResult] = useState<AgentResult | null>(null);
  const [changesRefreshTick, setChangesRefreshTick] = useState(0);

  useEffect(() => {
    let active = true;
    const loadHealth = async () => {
      setHealthLoading(true);
      setHealthError(null);
      try {
        const data = await getHealth();
        if (active) {
          setHealth(data);
        }
      } catch (err) {
        if (active) {
          setHealthError(
            err instanceof Error ? err.message : "Unable to reach backend."
          );
        }
      } finally {
        if (active) {
          setHealthLoading(false);
        }
      }
    };
    void loadHealth();
    return () => {
      active = false;
    };
  }, []);

  const handleReposUpdated = useCallback((updated: RepoEntry[]) => {
    setRepos(updated);
    setSelectedRepoId((current) => {
      if (current && updated.some((repo) => repo.id === current)) {
        return current;
      }
      return updated[0]?.id ?? "";
    });
  }, []);

  const handleTaskComplete = useCallback((result: AgentResult) => {
    setLastResult(result);
    if (result.proposed_change_id) {
      setChangesRefreshTick((tick) => tick + 1);
    }
  }, []);

  return (
    <div className="min-h-screen bg-[#121316] text-[#E6E8EC]">
      <div className="mx-auto max-w-7xl px-6 py-8 space-y-8">
        <header className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-[#262930] pb-6">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-[#E6E8EC]">
              Assentri
            </h1>
            <p className="mt-1 text-sm text-[#8E95A2]">
              Supervised local code inspection and diff approval workbench
            </p>
          </div>

          <div className="rounded-md border border-[#262930] bg-[#181A1F] px-4 py-2.5 text-sm">
            {healthLoading ? (
              <span className="text-[#8E95A2]">Checking model profile...</span>
            ) : healthError ? (
              <span className="text-rose-300">Backend offline: {healthError}</span>
            ) : (
              <div className="flex flex-wrap items-center gap-4">
                <div>
                  <span className="text-xs text-[#8E95A2] mr-1.5">Profile</span>
                  <span className="font-mono text-xs text-[#E6E8EC]">
                    {health?.profile ?? "unknown"}
                  </span>
                </div>
                <div>
                  <span className="text-xs text-[#8E95A2] mr-1.5">Model</span>
                  <span className="font-mono text-xs text-[#5B8DEF]">
                    {health?.model ?? "unknown"}
                  </span>
                </div>
              </div>
            )}
          </div>
        </header>

        <main className="grid grid-cols-1 lg:grid-cols-2 gap-6 items-start">
          <RepoPicker
            selectedRepoId={selectedRepoId}
            onSelectRepo={setSelectedRepoId}
            onReposUpdated={handleReposUpdated}
          />
          <TaskPanel
            repos={repos}
            selectedRepoId={selectedRepoId}
            onSelectRepo={setSelectedRepoId}
            onTaskComplete={handleTaskComplete}
          />
          <ChangesPanel refreshTrigger={changesRefreshTick} />
          <RunLog
            warnings={lastResult?.warnings ?? []}
            steps={lastResult?.steps ?? []}
          />
        </main>
      </div>
    </div>
  );
}
