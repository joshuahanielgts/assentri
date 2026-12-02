import { FormEvent, useCallback, useEffect, useState } from "react";
import { getRepos, registerRepo, RepoEntry } from "./api";

interface RepoPickerProps {
  selectedRepoId: string;
  onSelectRepo: (repoId: string) => void;
  onReposUpdated: (repos: RepoEntry[]) => void;
}

export default function RepoPicker({
  selectedRepoId,
  onSelectRepo,
  onReposUpdated,
}: RepoPickerProps) {
  const [repos, setRepos] = useState<RepoEntry[]>([]);
  const [pathInput, setPathInput] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadRepos = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getRepos();
      setRepos(data);
      onReposUpdated(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load repositories.");
    } finally {
      setLoading(false);
    }
  }, [onReposUpdated]);

  useEffect(() => {
    void loadRepos();
  }, [loadRepos]);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = pathInput.trim();
    if (!trimmed) {
      setError("Enter a local directory path to register.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const created = await registerRepo(trimmed);
      setPathInput("");
      const updated = await getRepos();
      setRepos(updated);
      onReposUpdated(updated);
      onSelectRepo(created.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to register repository.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="rounded-lg border border-[#262930] bg-[#181A1F] p-6 space-y-5">
      <div className="flex items-baseline justify-between gap-4 border-b border-[#262930] pb-4">
        <div>
          <h2 className="text-base font-semibold text-[#E6E8EC]">Repositories</h2>
          <p className="mt-1 text-sm text-[#8E95A2]">
            Register a local working directory and choose the active workspace.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadRepos()}
          disabled={loading}
          className="rounded-md border border-[#262930] bg-[#111215] px-3 py-1.5 text-xs font-medium text-[#E6E8EC] hover:border-[#3A3F4B] disabled:opacity-50 transition cursor-pointer"
        >
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} className="flex flex-col sm:flex-row gap-3">
        <label htmlFor="repo-path-input" className="sr-only">
          Repository path
        </label>
        <input
          id="repo-path-input"
          type="text"
          value={pathInput}
          onChange={(e) => setPathInput(e.target.value)}
          placeholder="D:\Projects\sample-repo"
          className="flex-1 rounded-md border border-[#262930] bg-[#111215] px-3.5 py-2 text-sm font-mono text-[#E6E8EC] placeholder:text-[#5E6573] focus:border-[#5B8DEF] focus:outline-none"
        />
        <button
          type="submit"
          disabled={submitting}
          className="rounded-md bg-[#5B8DEF] px-4 py-2 text-sm font-medium text-[#0B0E14] hover:bg-[#709DF2] disabled:opacity-50 disabled:cursor-not-allowed transition cursor-pointer"
        >
          {submitting ? "Registering..." : "Register repo"}
        </button>
      </form>

      {error && (
        <div
          role="alert"
          className="rounded-md border border-rose-500/40 bg-rose-950/30 px-4 py-3 text-sm text-rose-300"
        >
          {error}
        </div>
      )}

      {loading ? (
        <p className="text-sm text-[#8E95A2]">Loading registered repositories...</p>
      ) : repos.length === 0 ? (
        <p className="rounded-md border border-dashed border-[#262930] bg-[#111215] px-4 py-5 text-sm text-[#8E95A2]">
          No repositories registered yet. Add a local path above to begin inspecting code.
        </p>
      ) : (
        <ul className="space-y-2">
          {repos.map((repo) => {
            const isSelected = repo.id === selectedRepoId;
            return (
              <li key={repo.id}>
                <button
                  type="button"
                  onClick={() => onSelectRepo(repo.id)}
                  className={`w-full text-left rounded-md border px-4 py-3 transition cursor-pointer ${
                    isSelected
                      ? "border-[#5B8DEF] bg-[#5B8DEF]/10"
                      : "border-[#262930] bg-[#111215] hover:border-[#3A3F4B]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-3">
                    <span className="font-mono text-xs text-[#E6E8EC] break-all">
                      {repo.path}
                    </span>
                    <span className="shrink-0 font-mono text-xs text-[#8E95A2]">
                      {repo.id}
                    </span>
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
