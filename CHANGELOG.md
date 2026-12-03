# Changelog

All notable changes to ASSENTRI will be documented in this file, with one entry per phase.

## Phase 0 — Setup
- Initialized repository structure with `backend/`, `frontend/`, `.gitignore`, and `CHANGELOG.md`.
- Implemented backend configuration (`app/config.py`) supporting `local`, `anthropic`, `openai`, and `gemini` `LLM_PROFILE` settings via `pydantic-settings`.
- Implemented OpenAI-compatible `AsyncOpenAI` client and ping helper (`app/llm.py`) and FastAPI endpoints `GET /api/health` and `GET /api/llm/ping` (`app/main.py`).
- Scaffolded Vite + React + TypeScript + Tailwind CSS v4 frontend with `/api` proxy to `127.0.0.1:8000` showing backend status, active profile, and model.

## Phase 1 — Read-only agent loop
- Implemented `RepoTools` (`backend/app/tools.py`) with `list_dir`, `read_file`, and pure-Python `search`, strict repository-root path/symlink validation, binary rejection, line/byte/entry caps, and `files_touched` tracking.
- Implemented persistent repository registry (`backend/app/repos.py`, stored at `backend/data/repos.json`) and FastAPI endpoints `POST /api/repos` and `GET /api/repos`.
- Added shared `chat_completion` helper in `backend/app/llm.py` using the single `AsyncOpenAI` client, with profile-aware `response_format={"type": "json_object"}`.
- Implemented Pydantic planner/answer models and single-retry structured JSON validation (`backend/app/planner.py`) plus the 4-step read-only agent loop (`backend/app/agent.py`) enforcing `files_touched` citation filtering in code.
- Wired `POST /api/tasks` into `backend/app/main.py` (404 on unknown `repo_id`) while preserving `/api/health` and `/api/llm/ping`.
- Added `backend/tests/fixtures/sample_repo/` and unit/API tests (`test_tools.py`, `test_repos.py`, `test_planner.py`, `test_agent.py`, `test_tasks_api.py`).
- Corrective fixes applied:
  - Replaced `Answer.cited_files` with `Answer.citations: list[Citation]` (`path`, `claim`, `evidence_line`, non-empty `evidence_text`) and verified in `agent.py` that `path` is in `files_touched`, `evidence_line` exists in tool output, and `evidence_text` appears verbatim on that line before deriving `cited_files` from surviving citations only.
  - Added `ToolArgumentError` in `tools.py` rejecting degenerate `search` patterns (length `< 3` or matching the empty string) and updated the planner prompt accordingly.
  - Added `INFO`-level logging for planner attempts and tool steps plus `planner_retries: int` on task responses, with expanded tests in `test_tools.py`, `test_planner.py`, `test_agent.py`, and `test_tasks_api.py`.
  - Enforced insufficient-evidence fallback (`"Insufficient evidence: no claim could be verified against the files read."` with `cited_files == []` when all citations are dropped), single-line `evidence_text` checking against `"N: "`-stripped `read_file` lines, strict same-file matching when `evidence_line` is `None`, and `INFO`-level citation accept/drop logging.
  - Added `Answer.scope_note` (defaulting to `"Scope limited to files read; the list may be incomplete."` when empty) and split `RepoTools.files_touched` into `files_read` (`read_file` content returned) and `files_observed` (`search` matches or `list_dir` entries), enforcing that `files_observed`-only citations match a `search` hit line and `cited_files ⊆ files_read ∪ files_observed`.
- Exit test passed: `pytest` 33/33 green.

### Known limitations (Phase 1)
- Answers are checked for citation support, not completeness.
- "Read" means `read_file` content; `search` and `list_dir` observations are tracked separately as `files_observed`.
- Local 3B model may produce incomplete answers; `scope_note` states this.
- The model may cite `README.md` for claims about other files; the unsupported-path check withholds such answers.

## Phase 2 — Diff proposal and approval gate
- Implemented SQLite-backed `ChangeStore` (`backend/app/changes.py`, stored at `backend/data/changes.db`) with `pending_changes` table and `create`, `list`, `get`, and pending-only `set_status` transitions.
- Implemented unified diff validation (`backend/app/diffs.py`, `validate_unified_diff`) requiring `--- `, `+++ `, and `@@` hunk headers, matching target file path after stripping `a/` or `b/`, and a 200 KB size cap.
- Added `RepoTools.sha256_of(rel_path)` (`backend/app/tools.py`) using path-validated byte hashing.
- Extended `Answer` (`backend/app/planner.py`) with optional `ProposedChange` and wired proposal validation/storage into `agent.py` (recording warnings on invalid proposals and returning `proposed_change_id` without writing to the repository).
- Added FastAPI endpoints `GET /api/changes`, `POST /api/changes/{id}/approve`, and `POST /api/changes/{id}/reject` (`backend/app/main.py`) with `404`/`409` handling and `INFO`-level lifecycle logging (`Change created`, `Change approved`, `Change rejected`).
- Added Phase 2 unit and API tests (`test_changes.py`, `test_diffs.py`, `test_changes_api.py`, plus `test_agent.py` and `test_tools.py` additions).
- Exit test passed: `pytest` 46/46 green; target repo files verified byte-identical after approve/reject.

## Phase 3 — Safe apply and verification
- Added unified-diff hunk parsing and base validation (`parse_hunks`, `validate_hunks_against_base`, `Hunk`) in `backend/app/diffs.py`.
- Implemented atomic change application (`backend/app/apply.py`: `apply_change`, `restore_backup`, `StaleBaseError`) with `RepoTools` path validation, SHA-256 stale-base check, UTF-8 decoding, `.assentri/backup/<change_id>/<rel_path>` backup, temp-file + `os.replace` write, and automatic restore on failure. Target repositories should ignore `.assentri/` in `.gitignore` (added to root `.gitignore`).
- Implemented allowlisted verification runner (`backend/app/verify.py`: `ALLOWED_COMMANDS = {"pytest": ["python", "-m", "pytest", "-q"]}`, `run_verification`) using `subprocess.run(..., shell=False)` with timeout enforcement and 20 KB output truncation.
- Wired `POST /api/changes/{id}/approve` in `backend/app/main.py` to apply approved diffs, run `pytest` verification, roll back and transition `approved -> rejected` (`allow_rollback=True` in `ChangeStore.set_status`) when verification fails, and log `Change applied`, `Verification`, and `Change rolled back` at `INFO`.
- Updated `agent.py` to replace action-claiming prose with `"A change is proposed but not applied; review and approve it to apply."` when a proposal is pending.
- Added Phase 3 tests (`test_diffs_hunks.py`, `test_apply.py`, `test_verify.py`, `test_approval_flow.py`, plus `test_changes.py`, `test_agent.py`, and `test_changes_api.py` updates).

## Phase 4 — MCP migration
- Added `mcp>=1.0.0,<2.0.0` (`mcp==1.30.0`, `FastMCP` v1 API) to `backend/pyproject.toml`.
- Created `backend/app/mcp_server.py` exposing `FastMCP("assentri-fs")` over stdio (`list_dir`, `read_file`, `search`, `sha256_of`) delegating to `RepoTools`. Git MCP server is deferred.
- Created `backend/app/mcp_client.py` (`McpRepoTools` async context manager over `stdio_client` + `ClientSession`) mirroring `RepoTools` return values, `files_read`/`files_observed`/`files_touched` tracking, and `INFO` logging (`MCP tool call name=<n> ok` / `error=<e>`).
- Added `Settings.tools_backend` (`ASSENTRI_TOOLS_BACKEND`, `"inprocess"` or `"mcp"`) in `backend/app/config.py` and wired `McpRepoTools` selection into `backend/app/agent.py`.
- Added `backend/tests/test_mcp.py` verifying parity with `RepoTools`, path traversal rejection over MCP, and agent execution under `ASSENTRI_TOOLS_BACKEND=mcp`.

## Phase 6 — Hardening
- Added thread-safe local JSONL audit logger (`backend/app/audit.py`, `append_event`) writing to `backend/data/audit.jsonl` (logging a `WARNING` without raising on write failure) for every tool call (`agent.py`), approval/rejection decision (`main.py`), apply, and rollback, with tests in `backend/tests/test_audit.py`.
- Added token and cost accounting (`backend/app/cost.py`) using `response.usage` when present or `len(text) // 4` fallback, per-profile `PROFILE_TOKEN_PRICES` in `backend/app/config.py` (`local = 0.0`, placeholder estimates with `TODO` markers for `anthropic`/`openai`/`gemini`), and `prompt_tokens`, `completion_tokens`, and `estimated_cost_usd` fields on `AgentResult`, with tests in `backend/tests/test_cost.py`.
- Verified stale-diff transition guards in `ChangeStore.set_status` and `POST /api/changes/{id}/reject` (`409` on non-pending records) and added regression test `test_rejected_change_excluded_from_pending_and_second_reject_returns_409` in `backend/tests/test_changes_api.py`.
- Added root launcher script `start.ps1` checking Ollama (`http://127.0.0.1:11434/api/tags`), checking whether port `8000` is already listening (printing owning PID on conflict), starting backend and frontend in separate windows without `shell=true` or `Invoke-Expression`, and printing both URLs.
- Added `Settings.sandbox` (`ASSENTRI_SANDBOX=off|docker`, default `off`) in `backend/app/config.py`, `build_docker_pytest_argv` in `backend/app/sandbox.py`, and Docker command wiring in `backend/app/verify.py`, with unit tests in `backend/tests/test_verify.py` asserting `--network none` and `--read-only`.

### Known limitations (Phase 6)
- Docker sandbox live execution (`ASSENTRI_SANDBOX=docker`) is unverified until Docker Desktop is installed; only command construction and flag assertions are covered by unit tests.
- Non-local token cost prices (`anthropic`, `openai`, `gemini`) in `backend/app/config.py` are rough placeholder estimates marked `TODO` and do not reflect exact per-model provider billing.
- The audit log (`backend/data/audit.jsonl`) is local-only and append-only without log rotation or remote shipping.
