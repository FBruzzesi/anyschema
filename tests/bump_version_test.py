from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "bump-version.py"
PYPROJECT = '[project]\nname = "demo"\nversion = "0.1.0"\nrequires-python = ">=3.10"\n'

pytestmark = pytest.mark.thread_unsafe(reason="runs git commands in a shared tmp_path")


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()  # noqa: S603, S607


def bump(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, check=False, capture_output=True, text=True)  # noqa: S603


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Clone of a bare `upstream` remote having `main` and `stable`, with `main` checked out."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.com")

    git(tmp_path, "init", "--bare", "-b", "main", "upstream.git")
    git(tmp_path, "init", "-b", "main", "repo")
    repo = tmp_path / "repo"
    (repo / "pyproject.toml").write_text(PYPROJECT)
    (repo / "uv.lock").write_text('version = 1\nrequires-python = ">=3.10"\n')
    git(repo, "add", ".")
    git(repo, "commit", "-m", "init")
    git(repo, "remote", "add", "upstream", "../upstream.git")
    git(repo, "push", "upstream", "main", "main:stable")
    return repo


def test_bump_version_releases_upstream_main_only(repo: Path) -> None:
    main = git(repo, "rev-parse", "upstream/main")
    git(repo, "commit", "--allow-empty", "-m", "unpushed")
    unpushed = git(repo, "rev-parse", "main")
    git(repo, "tag", "-a", "local-only", "-m", "local-only")

    result = bump(repo, "minor")

    assert result.returncode == 0, result.stderr
    assert git(repo, "rev-parse", "main") == unpushed
    upstream = repo.parent / "upstream.git"
    assert git(upstream, "tag") == "v0.2.0"
    released = git(upstream, "rev-parse", "v0.2.0^{commit}")
    assert git(upstream, "rev-parse", "stable", "bump-version", "v0.2.0^{commit}^") == f"{released}\n{released}\n{main}"
    assert 'version = "0.2.0"' in git(upstream, "show", "v0.2.0:pyproject.toml")
    assert 'version = "0.2.0"' in git(upstream, "show", "v0.2.0:uv.lock")


def test_bump_version_dry_run_changes_nothing(repo: Path) -> None:
    before = git(repo, "for-each-ref")

    result = bump(repo, "patch", "--dry-run")

    assert result.returncode == 0, result.stderr
    assert "Would release v0.1.1" in result.stdout
    assert git(repo, "for-each-ref") == before
    assert not git(repo, "status", "--porcelain")


def test_bump_version_refuses_uncommitted_changes(repo: Path) -> None:
    (repo / "pyproject.toml").write_text(f"{PYPROJECT}# wip\n")

    result = bump(repo, "patch")

    assert result.returncode == 1
    assert "Commit or stash" in result.stderr
    assert (repo / "pyproject.toml").read_text().endswith("# wip\n")


def test_bump_version_rejected_branch_does_not_publish_the_tag(repo: Path) -> None:
    git(repo, "commit", "--allow-empty", "-m", "diverged")
    git(repo, "push", "upstream", "HEAD:bump-version")

    result = bump(repo, "patch")

    assert result.returncode == 1
    assert not git(repo.parent / "upstream.git", "tag")
