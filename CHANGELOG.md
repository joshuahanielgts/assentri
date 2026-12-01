# Changelog

All notable changes to ASSENTRI will be documented in this file, with one entry per phase.

## Phase 0 — Setup
- Initialized repository structure with `backend/`, `frontend/`, `.gitignore`, and `CHANGELOG.md`.
- Implemented backend configuration (`app/config.py`) supporting `local`, `anthropic`, `openai`, and `gemini` `LLM_PROFILE` settings via `pydantic-settings`.
- Implemented OpenAI-compatible `AsyncOpenAI` client and ping helper (`app/llm.py`) and FastAPI endpoints `GET /api/health` and `GET /api/llm/ping` (`app/main.py`).
- Scaffolded Vite + React + TypeScript + Tailwind CSS v4 frontend with `/api` proxy to `127.0.0.1:8000` showing backend status, active profile, and model.
