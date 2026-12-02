import { StepExecution } from "./api";

interface RunLogProps {
  warnings: string[];
  steps: StepExecution[];
}

export default function RunLog({ warnings, steps }: RunLogProps) {
  const hasOutput = warnings.length > 0 || steps.length > 0;

  return (
    <section className="rounded-lg border border-[#262930] bg-[#181A1F] p-6 space-y-5">
      <div className="border-b border-[#262930] pb-4">
        <h2 className="text-base font-semibold text-[#E6E8EC]">Run log</h2>
        <p className="mt-1 text-sm text-[#8E95A2]">
          Warnings and executed read-only tool steps from the latest task run.
        </p>
      </div>

      {!hasOutput ? (
        <p className="rounded-md border border-dashed border-[#262930] bg-[#111215] px-4 py-5 text-sm text-[#8E95A2]">
          Run a task to view execution steps and warnings.
        </p>
      ) : (
        <div className="space-y-5">
          <div className="space-y-2">
            <h3 className="text-sm font-medium text-[#E6E8EC]">
              Warnings ({warnings.length})
            </h3>
            {warnings.length === 0 ? (
              <p className="text-xs text-[#8E95A2]">No warnings reported.</p>
            ) : (
              <ul className="space-y-1.5 rounded-md border border-amber-500/30 bg-amber-950/20 p-3 text-xs text-amber-200">
                {warnings.map((warning, index) => (
                  <li key={`${index}-${warning}`}>{warning}</li>
                ))}
              </ul>
            )}
          </div>

          <div className="space-y-2">
            <h3 className="text-sm font-medium text-[#E6E8EC]">
              Steps ({steps.length})
            </h3>
            {steps.length === 0 ? (
              <p className="text-xs text-[#8E95A2]">No tool steps executed.</p>
            ) : (
              <ol className="space-y-2.5">
                {steps.map((step, index) => (
                  <li
                    key={`${step.tool}-${index}`}
                    className="rounded-md border border-[#262930] bg-[#111215] p-3.5 space-y-2"
                  >
                    <div className="flex items-center justify-between gap-3">
                      <span className="font-mono text-xs font-medium text-[#E6E8EC]">
                        {step.tool}
                      </span>
                      <span
                        className={`rounded px-2 py-0.5 font-mono text-xs ${
                          step.status === "ok"
                            ? "bg-emerald-950/40 text-emerald-300 border border-emerald-500/30"
                            : "bg-rose-950/40 text-rose-300 border border-rose-500/30"
                        }`}
                      >
                        {step.status}
                      </span>
                    </div>

                    <pre className="overflow-x-auto rounded bg-[#181A1F] p-2.5 text-xs font-mono text-[#C8CDD6]">
                      {JSON.stringify(step.args)}
                    </pre>

                    {step.error && (
                      <p className="rounded border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-300">
                        {step.error}
                      </p>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
