import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { registerRepo, runTask } from "./api";
import { classifyDiffLine } from "./diffUtils";
import RunLog from "./RunLog";

describe("classifyDiffLine", () => {
  it("returns distinct classes for +, -, @@, and context lines", () => {
    const added = classifyDiffLine("+return a + b");
    const removed = classifyDiffLine("-return a - b");
    const hunk = classifyDiffLine("@@ -1,3 +1,3 @@");
    const context = classifyDiffLine(" def add(a, b):");

    expect(added).toContain("text-emerald-400");
    expect(removed).toContain("text-rose-400");
    expect(hunk).toContain("text-zinc-400");
    expect(context).toContain("text-zinc-300");
  });
});

describe("api error handling", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("throws Error with backend detail string on mocked 422 response", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: "question must not be empty" }), {
        status: 422,
        statusText: "Unprocessable Entity",
        headers: { "Content-Type": "application/json" },
      })
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(runTask("repo-1", "")).rejects.toThrow(
      "question must not be empty"
    );
  });

  it("extracts detail array messages on FastAPI validation 422 response", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          detail: [{ loc: ["body", "path"], msg: "Field required" }],
        }),
        {
          status: 422,
          headers: { "Content-Type": "application/json" },
        }
      )
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(registerRepo("")).rejects.toThrow("Field required");
  });
});

describe("RunLog", () => {
  it("renders warnings and executed steps in jsdom", () => {
    render(
      <RunLog
        warnings={["Scope truncated"]}
        steps={[
          {
            tool: "read_file",
            args: { rel_path: "src/app.py" },
            status: "ok",
          },
        ]}
      />
    );

    expect(screen.getByText("Scope truncated")).toBeTruthy();
    expect(screen.getByText("read_file")).toBeTruthy();
    expect(screen.getByText("ok")).toBeTruthy();
  });
});
