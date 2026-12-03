from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from app.sandbox import build_docker_pytest_argv
from app.verify import build_allowed_commands, run_verification


def test_build_allowed_commands_uses_sys_executable() -> None:
    assert build_allowed_commands()["pytest"][0] == sys.executable


def test_build_docker_pytest_argv_disables_network_and_uses_read_only(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    temp_copy = tmp_path / "copy"
    repo.mkdir()
    temp_copy.mkdir()

    argv = build_docker_pytest_argv(repo, temp_copy)
    assert argv[0] == "docker"
    net_idx = argv.index("--network")
    assert argv[net_idx + 1] == "none"
    assert "--read-only" in argv
    assert f"{repo.resolve()}:/repo:ro" in argv
    assert f"{temp_copy.resolve()}:/work:rw" in argv


def test_verify_unknown_command_key_raises_value_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Unknown verification command"):
        run_verification(tmp_path, "rm_rf")


def test_verify_passing_pytest_command_returns_zero(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "test_ok.py").write_text("def test_truth():\n    assert 1 + 1 == 2\n", encoding="utf-8")

    res = run_verification(repo, "pytest", timeout_s=30)
    assert res.timed_out is False
    assert res.returncode == 0
    assert "1 passed" in res.stdout


def test_verify_timeout_sets_timed_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd=["python", "-m", "pytest", "-q"], timeout=1, output=b"partial")

    monkeypatch.setattr(subprocess, "run", fake_run)
    res = run_verification(tmp_path, "pytest", timeout_s=1)
    assert res.timed_out is True
    assert res.returncode == -1
    assert "partial" in res.stdout
