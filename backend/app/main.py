from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.agent import AgentResult, run_readonly_task
from app.apply import StaleBaseError, apply_change, restore_backup
from app.audit import append_event
from app.changes import (
    ChangeNotFoundError,
    ChangeStatus,
    ChangeStore,
    PendingChange,
    get_change_store,
)
from app.config import ConfigurationError, Settings, get_settings
from app.diffs import DiffError
from app.llm import create_llm_client, ping_llm
from app.planner import PlannerError
from app.repos import (
    DuplicateRepoError,
    InvalidRepoPathError,
    RepoEntry,
    RepoNotFoundError,
    RepoRegistry,
    get_repo_registry,
)
from app.tools import ToolError
from app.verify import VerifyResult, run_verification

logger = logging.getLogger("assentri")


def _configure_logging() -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        )
    logger.setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI):
    _configure_logging()
    settings = get_settings()
    try:
        config = settings.resolve_llm_config()
        logger.info(
            "ASSENTRI backend started with profile=%s model=%s base_url=%s",
            config.profile,
            config.model,
            config.base_url,
        )
    except ConfigurationError as exc:
        logger.error("ASSENTRI configuration error at startup: %s", exc)
    yield


app = FastAPI(title="ASSENTRI", version="0.1.0", lifespan=lifespan)


@app.get("/api/health")
def health(settings: Settings = Depends(get_settings)) -> JSONResponse:
    """Return service health and validate active LLM profile configuration."""
    try:
        config = settings.resolve_llm_config()
    except ConfigurationError as exc:
        logger.error("Health check failed due to invalid configuration: %s", exc)
        return JSONResponse(
            status_code=503,
            content={
                "status": "error",
                "profile": settings.llm_profile,
                "error": str(exc),
            },
        )

    return JSONResponse(
        status_code=200,
        content={
            "status": "ok",
            "profile": config.profile,
            "model": config.model,
            "base_url": config.base_url,
        },
    )


@app.get("/api/llm/ping")
async def llm_ping(settings: Settings = Depends(get_settings)) -> JSONResponse:
    """Verify live connectivity to the configured LLM provider."""
    try:
        config = settings.resolve_llm_config()
    except ConfigurationError as exc:
        return JSONResponse(
            status_code=503,
            content={
                "status": "error",
                "profile": settings.llm_profile,
                "error": str(exc),
            },
        )

    client = create_llm_client(config)
    try:
        reply = await ping_llm(client, config)
    except Exception as exc:
        logger.error("LLM ping failed for profile=%s model=%s: %s", config.profile, config.model, exc)
        return JSONResponse(
            status_code=502,
            content={
                "status": "error",
                "profile": config.profile,
                "model": config.model,
                "error": f"LLM ping failed: {exc}",
            },
        )
    finally:
        await client.close()

    return JSONResponse(
        status_code=200,
        content={
            "status": "ok",
            "profile": config.profile,
            "model": config.model,
            "reply": reply,
        },
    )


class RegisterRepoRequest(BaseModel):
    path: str = Field(min_length=1)


class CreateTaskRequest(BaseModel):
    repo_id: str = Field(min_length=1)
    question: str = Field(min_length=1)


@app.post("/api/repos", response_model=RepoEntry)
def register_repo(
    body: RegisterRepoRequest,
    registry: RepoRegistry = Depends(get_repo_registry),
) -> RepoEntry:
    """Validate and register a local repository directory."""
    try:
        return registry.register(body.path)
    except InvalidRepoPathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DuplicateRepoError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/repos", response_model=list[RepoEntry])
def list_repos(
    registry: RepoRegistry = Depends(get_repo_registry),
) -> list[RepoEntry]:
    """List all registered repositories."""
    return registry.list_repos()


@app.post("/api/tasks", response_model=AgentResult)
async def create_task(
    body: CreateTaskRequest,
    settings: Settings = Depends(get_settings),
    registry: RepoRegistry = Depends(get_repo_registry),
    change_store: ChangeStore = Depends(get_change_store),
) -> AgentResult:
    """Run a read-only question-answering task against a registered repository."""
    try:
        repo = registry.get(body.repo_id)
    except RepoNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    try:
        config = settings.resolve_llm_config()
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    client = create_llm_client(config)
    try:
        return await run_readonly_task(
            repo_path=repo.path,
            question=body.question,
            client=client,
            config=config,
            repo_id=repo.id,
            change_store=change_store,
        )
    except PlannerError as exc:
        logger.error("Task failed for repo_id=%s: %s", body.repo_id, exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        await client.close()


@app.get("/api/changes", response_model=list[PendingChange])
def list_changes(
    status: ChangeStatus | None = Query(default=None),
    change_store: ChangeStore = Depends(get_change_store),
) -> list[PendingChange]:
    """List pending/approved/rejected diff proposals."""
    return change_store.list(status=status)


class ApproveResponse(BaseModel):
    change: PendingChange
    applied: bool
    verification: VerifyResult | None = None
    rolled_back: bool
    error: str | None = None


@app.post("/api/changes/{change_id}/approve", response_model=ApproveResponse)
def approve_change(
    change_id: str,
    change_store: ChangeStore = Depends(get_change_store),
    registry: RepoRegistry = Depends(get_repo_registry),
) -> ApproveResponse:
    """Approve a pending change, apply it atomically, and run pytest verification."""
    try:
        record = change_store.set_status(change_id, "approved")
    except ChangeNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    logger.info("Change approved id=%s", record.id)
    append_event(
        "approval_decision",
        {"change_id": record.id, "decision": "approve", "status": record.status},
    )

    try:
        repo = registry.get(record.repo_id)
        repo_root = Path(repo.path)
        apply_res = apply_change(
            repo_root,
            record.file,
            record.diff,
            record.base_sha256,
            change_id=record.id,
        )
    except (RepoNotFoundError, ToolError, StaleBaseError, DiffError, OSError) as exc:
        return ApproveResponse(
            change=record,
            applied=False,
            verification=None,
            rolled_back=False,
            error=str(exc),
        )

    logger.info("Change applied id=%s file=%s", record.id, record.file)
    append_event(
        "change_apply",
        {"change_id": record.id, "repo_id": record.repo_id, "file": record.file},
    )
    verification = run_verification(repo_root, "pytest")
    logger.info("Verification id=%s returncode=%s", record.id, verification.returncode)

    if verification.returncode != 0 or verification.timed_out:
        restore_backup(repo_root, record.file, apply_res.backup_path)
        record = change_store.set_status(record.id, "rejected", allow_rollback=True)
        logger.info("Change rolled back id=%s", record.id)
        append_event(
            "change_rollback",
            {
                "change_id": record.id,
                "repo_id": record.repo_id,
                "file": record.file,
                "returncode": verification.returncode,
                "timed_out": verification.timed_out,
            },
        )
        return ApproveResponse(
            change=record,
            applied=True,
            verification=verification,
            rolled_back=True,
            error=(
                f"Verification failed (returncode={verification.returncode}, "
                f"timed_out={verification.timed_out}); change rolled back."
            ),
        )

    return ApproveResponse(
        change=record,
        applied=True,
        verification=verification,
        rolled_back=False,
        error=None,
    )


@app.post("/api/changes/{change_id}/reject", response_model=PendingChange)
def reject_change(
    change_id: str,
    change_store: ChangeStore = Depends(get_change_store),
) -> PendingChange:
    """Reject a pending change."""
    try:
        record = change_store.set_status(change_id, "rejected")
    except ChangeNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    logger.info("Change rejected id=%s", record.id)
    append_event(
        "approval_decision",
        {"change_id": record.id, "decision": "reject", "status": record.status},
    )
    return record
