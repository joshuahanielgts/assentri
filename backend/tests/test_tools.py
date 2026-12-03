from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.tools import PathSecurityError, RepoTools, ToolArgumentError, ToolError


def test_path_traversal_and_absolute_paths_rejected(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("top secret", encoding="utf-8")

    tools = RepoTools(repo)

    with pytest.raises(PathSecurityError):
        tools.read_file("../secret.txt")

    with pytest.raises(PathSecurityError):
        tools.list_dir("..")

    with pytest.raises(PathSecurityError):
        tools.read_file(str(outside))

    with pytest.raises(PathSecurityError):
        tools.read_file("/etc/passwd")

    assert tools.files_touched == set()


def test_symlink_escaping_root_rejected(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("outside data", encoding="utf-8")
    link = repo / "escape.txt"

    try:
        os.symlink(outside, link)
    except OSError as exc:
        pytest.skip(f"Symlink creation requires elevated privileges on Windows: {exc}")

    tools = RepoTools(repo)
    with pytest.raises(PathSecurityError):
        tools.read_file("escape.txt")

    # Listing should not expose or touch the escaping symlink target.
    listing = tools.list_dir(".")
    assert all(entry["name"] != "escape.txt" for entry in listing["entries"])
    assert "escape.txt" not in tools.files_touched


def test_binary_file_rejected(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    bin_file = repo / "image.bin"
    bin_file.write_bytes(b"PNG\x00\x01\x02\x03")

    tools = RepoTools(repo)
    with pytest.raises(ToolError, match="Binary file rejected"):
        tools.read_file("image.bin")

    assert "image.bin" not in tools.files_touched


def test_read_file_line_and_byte_caps(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()

    many_lines = repo / "many_lines.txt"
    many_lines.write_text(
        "\n".join(f"line-{i}" for i in range(1, 451)),
        encoding="utf-8",
    )

    big_bytes = repo / "big_bytes.txt"
    # 200 lines * ~600 bytes each = ~120 KB (> 64 KB cap)
    big_bytes.write_text(
        "\n".join(("x" * 600) for _ in range(200)),
        encoding="utf-8",
    )

    tools = RepoTools(repo)

    res_lines = tools.read_file("many_lines.txt", start_line=1, end_line=450)
    assert res_lines["truncated"] is True
    assert res_lines["end_line"] == 300
    assert len(res_lines["content"].splitlines()) == 300

    res_bytes = tools.read_file("big_bytes.txt", start_line=1, end_line=200)
    assert res_bytes["truncated"] is True
    assert len(res_bytes["content"].encode("utf-8")) <= 64 * 1024


def test_search_skips_ignored_dirs_and_records_matches(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / ".venv").mkdir()
    (repo / "node_modules").mkdir()
    (repo / "__pycache__").mkdir()

    (repo / "src" / "main.py").write_text("TOKEN_MATCH = 1\n", encoding="utf-8")
    (repo / ".venv" / "lib.py").write_text("TOKEN_MATCH = 2\n", encoding="utf-8")
    (repo / "node_modules" / "pkg.js").write_text("TOKEN_MATCH = 3\n", encoding="utf-8")
    (repo / "__pycache__" / "cache.py").write_text("TOKEN_MATCH = 4\n", encoding="utf-8")

    tools = RepoTools(repo)
    res = tools.search(r"TOKEN_MATCH", glob="**/*", max_results=50)

    assert len(res["matches"]) == 1
    assert res["matches"][0]["path"] == "src/main.py"
    assert res["matches"][0]["line"] == 1
    assert "src/main.py" in tools.files_observed
    assert "src/main.py" not in tools.files_read
    assert "src/main.py" in tools.files_touched


def test_files_read_and_observed_populated_correctly(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "README.md").write_text("# Hello\n", encoding="utf-8")
    (repo / "pkg" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "pkg" / "other.py").write_text("y = 2\n", encoding="utf-8")

    tools = RepoTools(repo)
    tools.list_dir(".")
    assert "README.md" in tools.files_observed
    assert "README.md" not in tools.files_read
    assert "pkg" not in tools.files_observed
    assert "pkg/mod.py" not in tools.files_touched

    tools.search(r"y = 2", glob="**/*")
    assert "pkg/other.py" in tools.files_observed
    assert "pkg/other.py" not in tools.files_read

    tools.read_file("pkg/mod.py", start_line=1, end_line=10)
    assert "pkg/mod.py" in tools.files_read
    assert "pkg/mod.py" not in tools.files_observed
    assert tools.files_touched == (tools.files_read | tools.files_observed)


def test_degenerate_search_patterns_raise_tool_argument_error(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")

    tools = RepoTools(repo)

    with pytest.raises(ToolArgumentError):
        tools.search(pattern="^")

    with pytest.raises(ToolArgumentError):
        tools.search(pattern="")

    with pytest.raises(ToolArgumentError):
        tools.search(pattern="ab")

    with pytest.raises(ToolArgumentError):
        tools.search(pattern="foo|")


def test_sha256_of_validates_path_and_hashes_bytes(tmp_path: Path) -> None:
    import hashlib

    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "app.py"
    target.write_bytes(b"hello\r\nworld\n")

    tools = RepoTools(repo)
    expected = hashlib.sha256(b"hello\r\nworld\n").hexdigest()
    assert tools.sha256_of("app.py") == expected

    with pytest.raises(PathSecurityError):
        tools.sha256_of("../outside.py")


def test_read_file_missing_file_raises_tool_error(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "present.py").write_text("x = 1\n", encoding="utf-8")

    tools = RepoTools(repo)
    with pytest.raises(ToolError, match="Path does not exist"):
        tools.read_file("missing.py", 1, 50)

    assert "missing.py" not in tools.files_touched
