from __future__ import annotations

from pathlib import Path

import pytest

from app.repos import DuplicateRepoError, InvalidRepoPathError, RepoRegistry


def test_register_valid_dir_and_persist(tmp_path: Path) -> None:
    repo_dir = tmp_path / "sample"
    repo_dir.mkdir()
    store = tmp_path / "repos.json"

    registry = RepoRegistry(store)
    created = registry.register(str(repo_dir))

    assert created.id
    assert Path(created.path) == repo_dir.resolve()
    assert store.exists()

    # Reload from disk in a fresh instance
    reloaded = RepoRegistry(store).list_repos()
    assert len(reloaded) == 1
    assert reloaded[0] == created


def test_reject_file_path(tmp_path: Path) -> None:
    file_path = tmp_path / "not_a_dir.txt"
    file_path.write_text("hi", encoding="utf-8")

    registry = RepoRegistry(tmp_path / "repos.json")
    with pytest.raises(InvalidRepoPathError):
        registry.register(str(file_path))


def test_reject_nonexistent_path(tmp_path: Path) -> None:
    registry = RepoRegistry(tmp_path / "repos.json")
    with pytest.raises(InvalidRepoPathError):
        registry.register(str(tmp_path / "does_not_exist"))


def test_reject_duplicate_resolved_path(tmp_path: Path) -> None:
    repo_dir = tmp_path / "my_repo"
    (repo_dir / "sub").mkdir(parents=True)
    registry = RepoRegistry(tmp_path / "repos.json")

    registry.register(str(repo_dir))
    alias = str(repo_dir / "sub" / "..")

    with pytest.raises(DuplicateRepoError):
        registry.register(alias)
