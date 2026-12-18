"""The kit cache refuses Git metadata at or above it, and names the entry (Bash ``_kit_fetch_destination``).

A leftover ``~/.git`` from a stray ``git init`` is the case this exists for: git
says "not a git repository" for it, yet acq refuses to build below it. The
refusal names that entry, because the cache is not the problem and clearing it
cannot help. The same cases are covered for the Bash implementation in
``test/bats/155-git-fixture-isolation.bats``; the two must refuse the same places.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from acq_py import errors, kit_fetch, kit_guard

GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(GIT is None, reason="needs git")

SHA = "a" * 40
REF = f"git+https://github.com/acme/kits.git#ref={SHA}&dir=kits/one"


def _problem(location: Path):
    assert GIT is not None
    return kit_guard.cache_problem(GIT, location)


def _refused(location: Path) -> tuple[str, str]:
    found = _problem(location)
    assert found is not None
    return found


def test_an_empty_dot_git_above_a_missing_cache_is_refused_and_named(tmp_path):
    (tmp_path / "home" / ".git").mkdir(parents=True)
    message, remediation = _refused(tmp_path / "home" / ".cache" / "acq" / "kits" / "py-fetch")
    assert f"{str(tmp_path / 'home' / '.git')!r} (a .git directory)" in message
    assert "git itself would not accept as a repository" in message
    assert "move it aside (do not delete it)" in remediation
    assert "Clearing the kit cache will not remove it" in remediation
    assert not (tmp_path / "home" / ".cache").exists()


def test_a_broken_dot_git_symlink_is_refused_and_named(tmp_path):
    (tmp_path / "home").mkdir()
    os.symlink(tmp_path / "nonexistent-target", tmp_path / "home" / ".git")
    message, _ = _refused(tmp_path / "home" / "cache" / "k")
    assert f"{str(tmp_path / 'home' / '.git')!r} (a .git symlink)" in message


def test_a_dot_git_file_is_refused_and_named(tmp_path):
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / ".git").write_text("gitdir: /missing\n", encoding="utf-8")
    message, _ = _refused(tmp_path / "home" / "cache")
    assert "(a .git file)" in message


def test_a_bare_layout_ancestor_is_refused_and_named(tmp_path):
    bare = tmp_path / "bare"
    (bare / "objects").mkdir(parents=True)
    (bare / "refs").mkdir()
    (bare / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    message, _ = _refused(bare / "sub" / "k")
    assert f"{str(bare)!r} (a bare repository layout: HEAD, objects and refs)" in message


def test_a_cache_inside_a_dot_git_directory_names_that_directory(tmp_path):
    (tmp_path / "home" / ".git").mkdir(parents=True)
    message, _ = _refused(tmp_path / "home" / ".git" / "kits")
    assert f"{str(tmp_path / 'home' / '.git')!r} (a .git directory the cache is inside)" in message


def test_a_real_repository_above_the_cache_is_named(tmp_path, monkeypatch):
    from gitfixtures import git_repo

    repo = git_repo(monkeypatch, tmp_path / "repo", None)
    message, _ = _refused(repo / "deep" / "cache")
    assert f"{str(repo / '.git')!r}" in message


def test_a_clean_location_is_allowed(tmp_path):
    assert _problem(tmp_path / "clean" / "cache") is None


def test_the_check_ignores_a_repository_redirect_in_the_environment(tmp_path, monkeypatch):
    # A hook-exported GIT_DIR must neither hide the real obstruction nor invent one.
    (tmp_path / "home" / ".git").mkdir(parents=True)
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    monkeypatch.setenv("GIT_DIR", str(decoy))
    message, _ = _refused(tmp_path / "home" / "cache")
    assert str(tmp_path / "home" / ".git") in message
    assert _problem(tmp_path / "clean" / "cache") is None


def test_a_traversal_through_a_missing_component_is_refused_unresolved(tmp_path):
    # Lexically the walk would stop at the clean "safe"; the OS resolves it into the repository.
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    (tmp_path / "safe").mkdir()
    message, remediation = _refused(tmp_path / "safe" / "missing" / ".." / ".." / "repo" / "sub" / "py-fetch")
    assert "goes through '..'" in message
    assert "without '..'" in remediation


def test_an_existing_path_with_dotdot_resolves_like_bash(tmp_path):
    (tmp_path / "real" / "c").mkdir(parents=True)
    assert _problem(tmp_path / "real" / ".." / "real" / "c") is None
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    (tmp_path / "repo" / "sub").mkdir()
    message, _ = _refused(tmp_path / "real" / ".." / "repo" / "sub")
    assert str(tmp_path / "repo" / ".git") in message


def test_the_remediation_offers_relocating_the_cache(tmp_path):
    (tmp_path / "home" / ".git").mkdir(parents=True)
    _, remediation = _refused(tmp_path / "home" / "cache")
    assert "XDG_CACHE_HOME" in remediation and "ACQ_MSB_KIT_CACHE" in remediation


def test_a_hung_git_discovery_is_a_timeout_not_a_pass(tmp_path, monkeypatch):
    import subprocess

    def hang(*_a, **_k):
        raise subprocess.TimeoutExpired("git", 1)

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "clean"))
    monkeypatch.setattr(kit_guard.subprocess, "run", hang)
    with pytest.raises(kit_fetch.KitFetchError) as raised:
        kit_fetch.fetch(REF, "msb")
    assert raised.value.code == errors.TIMEOUT
    assert "checking the kit cache for Git metadata" in raised.value.message


def test_an_ancestor_that_cannot_be_searched_is_refused_not_raised(tmp_path):
    if os.name == "nt" or (hasattr(os, "getuid") and os.getuid() == 0):
        pytest.skip("permission bits are not enforced here")
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        # A missing child under an unsearchable parent: Path.exists() raises on Python 3.12.
        message, _ = _refused(locked / "cache" / "py-fetch")
    finally:
        locked.chmod(0o700)
    assert "cannot be inspected for Git metadata" in message


def test_a_directory_that_cannot_be_inspected_is_refused(tmp_path):
    if os.name == "nt" or (hasattr(os, "getuid") and os.getuid() == 0):
        pytest.skip("permission bits are not enforced here")
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        message, remediation = _refused(locked / "cache")
    finally:
        locked.chmod(0o700)
    assert "cannot be inspected for Git metadata" in message
    assert "readable and searchable" in remediation


def test_fetch_names_the_blocking_entry_before_any_git_fetch(tmp_path, monkeypatch):
    # The report of record: a leftover ~/.git, with the cache under it.
    home = tmp_path / "home"
    (home / ".git").mkdir(parents=True)
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / ".cache"))
    monkeypatch.setattr(kit_fetch, "_fetch_source", lambda *a, **k: pytest.fail("refusal must precede the fetch"))
    with pytest.raises(kit_fetch.KitFetchError) as raised:
        kit_fetch.fetch(REF, "msb")
    assert raised.value.code == errors.VALIDATION_FAILED
    assert f"{str(home / '.git')!r} (a .git directory)" in raised.value.message
    assert "move it aside" in raised.value.remediation
    assert not (home / ".cache").exists()
    assert (home / ".git").is_dir()


class _ReachedFetch(Exception):
    pass


def test_fetch_is_not_refused_without_metadata_above_the_cache(monkeypatch, tmp_path):
    # Reaches the fetch itself (stubbed), proving the guard let a clean location through.
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "clean"))

    def reached(*_args, **_kwargs):
        raise _ReachedFetch

    monkeypatch.setattr(kit_fetch, "_fetch_source", reached)
    with pytest.raises(_ReachedFetch):
        kit_fetch.fetch(REF, "msb")
