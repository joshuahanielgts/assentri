export interface HealthResponse {
  status: "ok" | "error";
  profile?: string;
  model?: string;
  base_url?: string;
  error?: string;
}

export interface RepoEntry {
  id: string;
  path: string;
}

export interface Citation {
  path: string;
  claim: string;
  evidence_line: number | null;
  evidence_text: string;
}

export interface StepExecution {
  tool: "list_dir" | "read_file" | "search";
  args: Record<string, unknown>;
  status: "ok" | "error";
  output?: Record<string, unknown> | null;
  error?: string | null;
}

export interface AgentResult {
  answer: string;
  scope_note: string;
  cited_files: string[];
  citations: Citation[];
  files_read: string[];
  files_observed: string[];
  files_touched: string[];
  warnings: string[];
  steps: StepExecution[];
  planner_retries: number;
  proposed_change_id: string | null;
}

export type ChangeStatus = "pending" | "approved" | "rejected";

export interface PendingChange {
  id: string;
  repo_id: string;
  file: string;
  diff: string;
  base_sha256: string;
  status: ChangeStatus;
  created_at: string;
  updated_at: string;
}

export interface VerifyResult {
  returncode: number;
  stdout: string;
  stderr: string;
  timed_out: boolean;
}

export interface ApproveResponse {
  change: PendingChange;
  applied: boolean;
  verification: VerifyResult | null;
  rolled_back: boolean;
  error: string | null;
}

function formatDetailPayload(detail: unknown): string | null {
  if (typeof detail === "string" && detail.trim()) {
    return detail;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const parts = detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object" && "msg" in item) {
          return String((item as { msg: unknown }).msg);
        }
        return JSON.stringify(item);
      })
      .filter(Boolean);
    if (parts.length > 0) {
      return parts.join("; ");
    }
  }
  return null;
}

async function extractErrorDetail(response: Response): Promise<string> {
  try {
    const data = (await response.json()) as Record<string, unknown>;
    const fromDetail = formatDetailPayload(data?.detail);
    if (fromDetail) return fromDetail;
    if (typeof data?.error === "string" && data.error.trim()) {
      return data.error;
    }
  } catch {
    // Non-JSON error body falls back to HTTP status text below.
  }
  return response.statusText
    ? `HTTP ${response.status}: ${response.statusText}`
    : `HTTP ${response.status}`;
}

async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...init?.headers,
    },
  });

  if (!response.ok) {
    const detail = await extractErrorDetail(response);
    throw new Error(detail);
  }

  return (await response.json()) as T;
}

export function getHealth(): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/api/health");
}

export function getRepos(): Promise<RepoEntry[]> {
  return apiRequest<RepoEntry[]>("/api/repos");
}

export function registerRepo(path: string): Promise<RepoEntry> {
  return apiRequest<RepoEntry>("/api/repos", {
    method: "POST",
    body: JSON.stringify({ path }),
  });
}

export function runTask(repoId: string, question: string): Promise<AgentResult> {
  return apiRequest<AgentResult>("/api/tasks", {
    method: "POST",
    body: JSON.stringify({ repo_id: repoId, question }),
  });
}

export function getChanges(status?: ChangeStatus): Promise<PendingChange[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  return apiRequest<PendingChange[]>(`/api/changes${query}`);
}

export function approveChange(changeId: string): Promise<ApproveResponse> {
  return apiRequest<ApproveResponse>(
    `/api/changes/${encodeURIComponent(changeId)}/approve`,
    { method: "POST" }
  );
}

export function rejectChange(changeId: string): Promise<PendingChange> {
  return apiRequest<PendingChange>(
    `/api/changes/${encodeURIComponent(changeId)}/reject`,
    { method: "POST" }
  );
}
