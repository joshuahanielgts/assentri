from __future__ import annotations

import json
import logging
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from app.config import BACKEND_DIR
from app.tools import SEARCH_DEFAULT_MAX_RESULTS, ToolError

logger = logging.getLogger("assentri.mcp")


def _extract_error_message(result: Any) -> str:
    parts: list[str] = []
    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if isinstance(text, str) and text.strip():
            parts.append(text.strip())
    return " ".join(parts) or "MCP tool execution failed."


def _extract_result(result: Any, *, expect_dict: bool) -> Any:
    if getattr(result, "isError", False):
        raise ToolError(_extract_error_message(result))

    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        if expect_dict and isinstance(structured, dict):
            if "result" in structured and len(structured) == 1 and isinstance(structured["result"], dict):
                return structured["result"]
            return structured
        if not expect_dict:
            if isinstance(structured, dict) and "result" in structured:
                return structured["result"]
            return structured

    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if isinstance(text, str):
            if expect_dict:
                return json.loads(text)
            return text

    raise ToolError("MCP tool returned empty content.")


class McpRepoTools:
    """Async MCP client wrapper mirroring RepoTools over stdio."""

    def __init__(self, root: str | Path) -> None:
        root_path = Path(root)
        if not root_path.exists() or not root_path.is_dir():
            raise ToolError(f"Repository root does not exist or is not a directory: {root}")
        self.root: Path = root_path.resolve(strict=True)
        self.files_read: set[str] = set()
        self.files_observed: set[str] = set()
        self._stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None

    @property
    def files_touched(self) -> set[str]:
        """Union of `files_read` and `files_observed`."""
        return self.files_read | self.files_observed

    async def __aenter__(self) -> McpRepoTools:
        stack = AsyncExitStack()
        try:
            server_params = StdioServerParameters(
                command=sys.executable,
                args=["-m", "app.mcp_server"],
                cwd=str(BACKEND_DIR),
            )
            read_stream, write_stream = await stack.enter_async_context(
                stdio_client(server_params)
            )
            session = await stack.enter_async_context(
                ClientSession(read_stream, write_stream)
            )
            await session.initialize()
        except Exception:
            await stack.aclose()
            raise
        self._stack = stack
        self._session = session
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._stack is not None:
            try:
                await self._stack.aclose()
            finally:
                self._stack = None
                self._session = None

    async def _call(self, name: str, arguments: dict[str, Any], *, expect_dict: bool = True) -> Any:
        if self._session is None:
            raise ToolError("McpRepoTools must be entered with 'async with' before calling tools.")
        try:
            raw_result = await self._session.call_tool(name, arguments)
            parsed = _extract_result(raw_result, expect_dict=expect_dict)
        except Exception as exc:
            logger.info("MCP tool call name=%s error=%s", name, exc)
            raise
        logger.info("MCP tool call name=%s ok", name)
        return parsed

    async def list_dir(self, rel_path: str = ".") -> dict[str, Any]:
        """List sorted directory entries via MCP and track observed files."""
        data = await self._call(
            "list_dir",
            {"repo_root": str(self.root), "rel_path": rel_path},
            expect_dict=True,
        )
        base_path = data.get("path", ".")
        for entry in data.get("entries", []):
            if entry.get("type") == "file":
                name = entry.get("name", "")
                rel = name if base_path == "." else f"{base_path}/{name}"
                self.files_observed.add(rel)
        return data

    async def read_file(
        self,
        rel_path: str,
        start_line: int = 1,
        end_line: int = 200,
    ) -> dict[str, Any]:
        """Read numbered lines from a file via MCP and track files_read."""
        data = await self._call(
            "read_file",
            {
                "repo_root": str(self.root),
                "rel_path": rel_path,
                "start_line": start_line,
                "end_line": end_line,
            },
            expect_dict=True,
        )
        if isinstance(data.get("path"), str):
            self.files_read.add(data["path"])
        return data

    async def search(
        self,
        pattern: str,
        glob: str = "**/*",
        max_results: int = SEARCH_DEFAULT_MAX_RESULTS,
    ) -> dict[str, Any]:
        """Regex search across text files via MCP and track observed files."""
        data = await self._call(
            "search",
            {
                "repo_root": str(self.root),
                "pattern": pattern,
                "glob": glob,
                "max_results": max_results,
            },
            expect_dict=True,
        )
        for match in data.get("matches", []):
            if isinstance(match.get("path"), str):
                self.files_observed.add(match["path"])
        return data

    async def sha256_of(self, rel_path: str) -> str:
        """Compute SHA-256 hex digest of a file via MCP."""
        digest = await self._call(
            "sha256_of",
            {"repo_root": str(self.root), "rel_path": rel_path},
            expect_dict=False,
        )
        return str(digest)
