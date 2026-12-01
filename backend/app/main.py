from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse

from app.config import ConfigurationError, Settings, get_settings
from app.llm import create_llm_client, ping_llm

logger = logging.getLogger("assentri")


@asynccontextmanager
async def lifespan(_: FastAPI):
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
