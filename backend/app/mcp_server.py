from pathlib import Path
from mcp.server.fastmcp import FastMCP
from app.tools import RepoTools

mcp = FastMCP("assentri-fs")


@mcp.tool()
def list_dir(repo_root: str, rel_path: str = ".") -> dict:
    return RepoTools(Path(repo_root)).list_dir(rel_path)


@mcp.tool()
def read_file(repo_root: str, rel_path: str, start_line: int = 1, end_line: int = 200) -> dict:
    return RepoTools(Path(repo_root)).read_file(rel_path, start_line, end_line)


@mcp.tool()
def search(repo_root: str, pattern: str, glob: str = "**/*", max_results: int = 50) -> dict:
    return RepoTools(Path(repo_root)).search(pattern, glob, max_results)


@mcp.tool()
def sha256_of(repo_root: str, rel_path: str) -> str:
    return RepoTools(Path(repo_root)).sha256_of(rel_path)


if __name__ == "__main__":
    mcp.run(transport="stdio")
