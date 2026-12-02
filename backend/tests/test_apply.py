from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

import pytest

from app.apply import StaleBaseError, apply_change


def _sha256_bytes(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_apply_change_stale_sha_raises_and_writes_nothing(tmp_path: Path) -> None:
    fixture_src = Path(__file__).resolve().parent / "fixtures" / "sample_repo"
    temp_repo = tmp_path / "repo"
    shutil.copytree(fixture_src, temp_repo)

    target = temp_repo / "src" / "utils.py"
    before_bytes = target.read_bytes()

    diff = (
        "--- a/src/utils.py\n"
        "+++ b/src/utils.py\n"
        "@@ -4,3 +4,3 @@\n"
        " def add_numbers(values: list[int]) -> int:\n"
        '     """Return the integer sum of values."""\n'
        "-    return sum(values)\n"
        "+    return sum(values) + 0\n"
    )

    with pytest.raises(StaleBaseError):
        apply_change(temp_repo, "src/utils.py", diff, "0" * 64)

    assert target.read_bytes() == before_bytes
    assert not (temp_repo / ".assentri").exists()


def test_apply_change_writes_backup_and_updates_file(tmp_path: Path) -> None:
    fixture_src = Path(__file__).resolve().parent / "fixtures" / "sample_repo"
    temp_repo = tmp_path / "repo"
    shutil.copytree(fixture_src, temp_repo)

    target = temp_repo / "src" / "utils.py"
    original_bytes = target.read_bytes()
    base_sha = _sha256_bytes(target)

    diff = (
        "--- a/src/utils.py\n"
        "+++ b/src/utils.py\n"
        "@@ -4,3 +4,3 @@\n"
        " def add_numbers(values: list[int]) -> int:\n"
        '     """Return the integer sum of values."""\n'
        "-    return sum(values)\n"
        "+    return int(sum(values))\n"
    )

    res = apply_change(temp_repo, "src/utils.py", diff, base_sha, change_id="chg-1")

    assert res.file == "src/utils.py"
    assert res.old_sha256 == base_sha
    assert res.backup_path.read_bytes() == original_bytes
    updated_text = target.read_text(encoding="utf-8")
    assert "return int(sum(values))" in updated_text
    assert "return sum(values)" not in updated_text


def test_apply_change_restores_backup_when_os_replace_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temp_repo = tmp_path / "repo"
    temp_repo.mkdir()
    target = temp_repo / "mod.py"
    target.write_text("a = 1\nb = 2\n", encoding="utf-8")
    original_bytes = target.read_bytes()
    base_sha = _sha256_bytes(target)

    diff = (
        "--- a/mod.py\n"
        "+++ b/mod.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-a = 1\n"
        "+a = 10\n"
        " b = 2\n"
    )

    def boom(_src, _dst):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(os, "replace", boom)

    with pytest.raises(OSError, match="simulated replace failure"):
        apply_change(temp_repo, "mod.py", diff, base_sha, change_id="chg-err")

    assert target.read_bytes() == original_bytes
