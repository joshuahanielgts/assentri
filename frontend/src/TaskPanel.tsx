import { FormEvent, useState } from "react";
import { AgentResult, RepoEntry, runTask } from "./api";

interface TaskPanelProps {
  repos: RepoEntry[];
  selectedRepoId: string;
  onSelectRepo: (repoId: string) => void;
  onTaskComplete: (result: AgentResult) => void;
}

export default function TaskPanel({
  repos,
  selectedRepoId,
  onSelectRepo,
  onTaskComplete,
}: TaskPanelProps) {
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AgentResult | null>(null);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmedQuestion = question.trim();
    if (!selectedRepoId) {
      setError("Select a repository before running a task.");
      return;
    }
    if (!trimmedQuestion) {
      setError("Enter a question or change request.");
      return;
    }

    setLoading(true);
    setError(null);
    try {
      const response = await runTask(selectedRepoId, trimmedQuestion);
      setResult(response);
      onTaskComplete(response);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Task execution failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="rounded-lg border border-[#262930] bg-[#181A1F] p-6 space-y-5">
      <div className="border-b border-[#262930] pb-4">
        <h2 className="text-base font-semibold text-[#E6E8EC]">Ask and inspect</h2>
        <p className="mt-1 text-sm text-[#8E95A2]">
          Query a registered repository or request a verified diff proposal.
        </p>
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
        <div className="space-y-1.5">
          <label
            htmlFor="task-repo-select"
            className="block text-sm font-medium text-[#E6E8EC]"
          >
            Target repository
          </label>
          <select
            id="task-repo-select"
            value={selectedRepoId}
            onChange={(e) => onSelectRepo(e.target.value)}
            disabled={repos.length === 0 || loading}
            className="w-full rounded-md border border-[#262930] bg-[#111215] px-3.5 py-2 text-sm font-mono text-[#E6E8EC] focus:border-[#5B8DEF] focus:outline-none disabled:opacity-50"
          >
            {repos.length === 0 ? (
              <option value="">No repositories available</option>
            ) : (
              repos.map((repo) => (
                <option key={repo.id} value={repo.id}>
                  {repo.path}
                </option>
              ))
            )}
          </select>
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="task-question-input"
            className="block text-sm font-medium text-[#E6E8EC]"
          >
            Question
          </label>
          <textarea
            id="task-question-input"
            rows={4}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Describe what you want to inspect or propose as a diff..."
            disabled={loading}
            className="w-full rounded-md border border-[#262930] bg-[#111215] px-3.5 py-2.5 text-sm text-[#E6E8EC] placeholder:text-[#5E6573] focus:border-[#5B8DEF] focus:outline-none disabled:opacity-50"
          />
        </div>

        <div className="flex items-center justify-between gap-4">
          <button
            type="submit"
            disabled={loading || repos.length === 0}
            className="rounded-md bg-[#5B8DEF] px-4 py-2 text-sm font-medium text-[#0B0E14] hover:bg-[#709DF2] disabled:opacity-50 disabled:cursor-not-allowed transition cursor-pointer"
          >
            {loading ? "Running task..." : "Run task"}
          </button>
          {loading && (
            <span className="text-sm text-[#8E95A2]">
              Planning tool calls and verifying citations...
            </span>
          )}
        </div>
      </form>

      {error && (
        <div
          role="alert"
          className="rounded-md border border-rose-500/40 bg-rose-950/30 px-4 py-3 text-sm text-rose-300"
        >
          {error}
        </div>
      )}

      {result && (
        <div className="space-y-5 border-t border-[#262930] pt-5">
          <div className="space-y-2">
            <h3 className="text-sm font-medium text-[#E6E8EC]">Answer</h3>
            <p className="max-w-[75ch] whitespace-pre-wrap text-sm leading-relaxed text-[#E6E8EC]">
              {result.answer}
            </p>
            <p className="max-w-[75ch] text-xs text-[#8E95A2]">
              Scope note: {result.scope_note}
            </p>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 rounded-md border border-[#262930] bg-[#111215] p-3.5 text-xs">
            <div>
              <span className="block text-[#8E95A2]">Planner retries</span>
              <span className="mt-0.5 block font-mono text-[#E6E8EC]">
                {result.planner_retries}
              </span>
            </div>
            <div>
              <span className="block text-[#8E95A2]">Files read</span>
              <span className="mt-0.5 block font-mono text-[#E6E8EC]">
                {result.files_read.length}
              </span>
            </div>
            <div>
              <span className="block text-[#8E95A2]">Files observed</span>
              <span className="mt-0.5 block font-mono text-[#E6E8EC]">
                {result.files_observed.length}
              </span>
            </div>
            <div>
              <span className="block text-[#8E95A2]">Proposed change</span>
              <span className="mt-0.5 block font-mono text-[#E6E8EC] break-all">
                {result.proposed_change_id ?? "none"}
              </span>
            </div>
          </div>

          {result.warnings.length > 0 && (
            <div className="space-y-2">
              <h3 className="text-sm font-medium text-amber-300">Warnings</h3>
              <ul className="space-y-1.5 rounded-md border border-amber-500/30 bg-amber-950/20 p-3 text-xs text-amber-200">
                {result.warnings.map((warning, idx) => (
                  <li key={`${idx}-${warning}`}>{warning}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="space-y-2">
            <h3 className="text-sm font-medium text-[#E6E8EC]">
              Citations ({result.citations.length})
            </h3>
            {result.citations.length === 0 ? (
              <p className="text-xs text-[#8E95A2]">No citations returned.</p>
            ) : (
              <ul className="space-y-2">
                {result.citations.map((citation, idx) => (
                  <li
                    key={`${citation.path}-${citation.evidence_line ?? "na"}-${idx}`}
                    className="rounded-md border border-[#262930] bg-[#111215] p-3 space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-3 text-xs">
                      <span className="font-mono text-[#5B8DEF] break-all">
                        {citation.path}
                      </span>
                      <span className="shrink-0 font-mono text-[#8E95A2]">
                        {citation.evidence_line !== null
                          ? `line ${citation.evidence_line}`
                          : "no line"}
                      </span>
                    </div>
                    <p className="text-xs text-[#C8CDD6]">{citation.claim}</p>
                    <pre className="overflow-x-auto rounded bg-[#181A1F] px-2.5 py-1.5 text-xs font-mono text-[#E6E8EC]">
                      {citation.evidence_text}
                    </pre>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
            <div className="space-y-1.5">
              <h3 className="font-medium text-[#E6E8EC]">Files read</h3>
              {result.files_read.length === 0 ? (
                <p className="text-[#8E95A2]">None</p>
              ) : (
                <ul className="space-y-1 rounded-md border border-[#262930] bg-[#111215] p-3 font-mono text-[#C8CDD6]">
                  {result.files_read.map((file) => (
                    <li key={file} className="break-all">
                      {file}
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="space-y-1.5">
              <h3 className="font-medium text-[#E6E8EC]">Files observed</h3>
              {result.files_observed.length === 0 ? (
                <p className="text-[#8E95A2]">None</p>
              ) : (
                <ul className="space-y-1 rounded-md border border-[#262930] bg-[#111215] p-3 font-mono text-[#C8CDD6]">
                  {result.files_observed.map((file) => (
                    <li key={file} className="break-all">
                      {file}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
