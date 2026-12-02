import { useCallback, useEffect, useState } from "react";
import {
  approveChange,
  ApproveResponse,
  getChanges,
  PendingChange,
  rejectChange,
} from "./api";
import { classifyDiffLine } from "./diffUtils";

interface ChangesPanelProps {
  refreshTrigger?: number;
}

export default function ChangesPanel({ refreshTrigger = 0 }: ChangesPanelProps) {
  const [changes, setChanges] = useState<PendingChange[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lastApproval, setLastApproval] = useState<ApproveResponse | null>(null);

  const loadPendingChanges = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getChanges("pending");
      setChanges(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load pending changes.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPendingChanges();
  }, [loadPendingChanges, refreshTrigger]);

  const handleApprove = async (changeId: string) => {
    setBusyId(changeId);
    setError(null);
    try {
      const result = await approveChange(changeId);
      setLastApproval(result);
      await loadPendingChanges();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to approve change.");
    } finally {
      setBusyId(null);
    }
  };

  const handleReject = async (changeId: string) => {
    setBusyId(changeId);
    setError(null);
    try {
      await rejectChange(changeId);
      await loadPendingChanges();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reject change.");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <section className="rounded-lg border border-[#262930] bg-[#181A1F] p-6 space-y-5">
      <div className="flex items-baseline justify-between gap-4 border-b border-[#262930] pb-4">
        <div>
          <h2 className="text-base font-semibold text-[#E6E8EC]">Pending changes</h2>
          <p className="mt-1 text-sm text-[#8E95A2]">
            Review proposed unified diffs before applying and running verification.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadPendingChanges()}
          disabled={loading}
          className="rounded-md border border-[#262930] bg-[#111215] px-3 py-1.5 text-xs font-medium text-[#E6E8EC] hover:border-[#3A3F4B] disabled:opacity-50 transition cursor-pointer"
        >
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-md border border-rose-500/40 bg-rose-950/30 px-4 py-3 text-sm text-rose-300"
        >
          {error}
        </div>
      )}

      {lastApproval && (
        <div className="rounded-md border border-[#262930] bg-[#111215] p-4 space-y-3">
          <div className="flex items-center justify-between gap-3">
            <h3 className="text-sm font-medium text-[#E6E8EC]">
              Last approval result
            </h3>
            <span className="font-mono text-xs text-[#8E95A2]">
              {lastApproval.change.file}
            </span>
          </div>
          <dl className="grid grid-cols-3 gap-3 text-xs">
            <div>
              <dt className="text-[#8E95A2]">applied</dt>
              <dd className="mt-0.5 font-mono text-[#E6E8EC]">
                {String(lastApproval.applied)}
              </dd>
            </div>
            <div>
              <dt className="text-[#8E95A2]">verification.returncode</dt>
              <dd className="mt-0.5 font-mono text-[#E6E8EC]">
                {lastApproval.verification
                  ? String(lastApproval.verification.returncode)
                  : "n/a"}
              </dd>
            </div>
            <div>
              <dt className="text-[#8E95A2]">rolled_back</dt>
              <dd className="mt-0.5 font-mono text-[#E6E8EC]">
                {String(lastApproval.rolled_back)}
              </dd>
            </div>
          </dl>
          {lastApproval.error && (
            <p className="rounded border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-300">
              {lastApproval.error}
            </p>
          )}
        </div>
      )}

      {loading ? (
        <p className="text-sm text-[#8E95A2]">Loading pending changes...</p>
      ) : changes.length === 0 ? (
        <p className="rounded-md border border-dashed border-[#262930] bg-[#111215] px-4 py-5 text-sm text-[#8E95A2]">
          No pending changes waiting for approval.
        </p>
      ) : (
        <div className="space-y-4">
          {changes.map((change) => {
            const isBusy = busyId === change.id;
            const diffLines = change.diff.split("\n");
            return (
              <article
                key={change.id}
                className="rounded-md border border-[#262930] bg-[#111215] p-4 space-y-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="font-mono text-sm text-[#E6E8EC] break-all">
                      {change.file}
                    </p>
                    <p className="font-mono text-xs text-[#8E95A2]">
                      {change.id}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void handleApprove(change.id)}
                      disabled={isBusy}
                      className="rounded-md bg-[#5B8DEF] px-3 py-1.5 text-xs font-medium text-[#0B0E14] hover:bg-[#709DF2] disabled:opacity-50 transition cursor-pointer"
                    >
                      {isBusy ? "Working..." : "Approve"}
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleReject(change.id)}
                      disabled={isBusy}
                      className="rounded-md border border-[#262930] bg-[#181A1F] px-3 py-1.5 text-xs font-medium text-rose-300 hover:border-rose-500/50 disabled:opacity-50 transition cursor-pointer"
                    >
                      Reject
                    </button>
                  </div>
                </div>

                <pre className="overflow-x-auto rounded border border-[#262930] bg-[#121316] py-2 text-xs font-mono leading-5">
                  {diffLines.map((line, index) => (
                    <span key={index} className={classifyDiffLine(line)}>
                      {line}
                    </span>
                  ))}
                </pre>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
