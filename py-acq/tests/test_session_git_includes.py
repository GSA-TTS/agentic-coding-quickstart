"""Host identity reads follow global includes, never repository-local config."""

from __future__ import annotations

import os
import subprocess

import pytest

from acq_py import hostexec, kit_sbx
from acq_py.commands import session

pytestmark = pytest.mark.skipif(hostexec.which("git") is None, reason="needs git on the host")


@pytest.fixture
def global_config(monkeypatch, tmp_path):
    # All paths are synthetic, including Git's system/global locations. Clear
    # command-scope inputs so the developer's shell cannot supply the identity.
    for var in list(os.environ):
        if var.startswith("GIT_") or var == "EMAIL":
            monkeypatch.delenv(var, raising=False)
    home = tmp_path / "home"
    home.mkdir()
    xdg = tmp_path / "xdg"
    xdg.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.chdir(tmp_path)
    return home, xdg


@pytest.mark.parametrize("location", ["home", "xdg"])
def test_global_identity_follows_relative_include(global_config, location):
    home, xdg = global_config
    config = home / ".gitconfig" if location == "home" else xdg / "git" / "config"
    config.parent.mkdir(parents=True, exist_ok=True)
    (config.parent / "identity.conf").write_text(
        "[user]\n\tname = Synthetic Include\n\temail = include@example.invalid\n",
        encoding="utf-8",
    )
    config.write_text('[include]\n\tpath = identity.conf\n', encoding="utf-8")

    assert session.host_git_identity_env() == ["EMAIL=include@example.invalid"]
    assert kit_sbx.git_global_config_env() == [
        "ACQ_GIT_USER_NAME=Synthetic Include", "ACQ_GIT_USER_EMAIL=include@example.invalid",
    ]


def test_conditional_global_include_uses_host_cwd_not_repo_local_config(global_config, monkeypatch, tmp_path):
    home, _xdg = global_config
    repo = tmp_path / "workspace"
    subprocess.run([hostexec.which("git"), "init", str(repo)], check=True, capture_output=True)
    with (repo / ".git" / "config").open("a", encoding="utf-8") as config:
        config.write("[user]\n\temail = local@example.invalid\n")
    (home / "conditional.conf").write_text(
        "[user]\n\temail = conditional@example.invalid\n", encoding="utf-8",
    )
    (home / ".gitconfig").write_text(
        '[user]\n\temail = default@example.invalid\n'
        f'[includeIf "gitdir:{repo.as_posix()}/.git"]\n\tpath = conditional.conf\n',
        encoding="utf-8",
    )

    assert session.host_git_identity_env() == ["EMAIL=default@example.invalid"]
    monkeypatch.chdir(repo)
    assert session.host_git_identity_env() == ["EMAIL=conditional@example.invalid"]
    # Neither a different cwd's local identity nor inherited repository redirects
    # may replace the global identity. Git still evaluates the include in cwd.
    other = tmp_path / "redirect.conf"
    other.write_text("[user]\n\temail = redirect@example.invalid\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG", str(other))
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "missing.git"))
    assert session.host_git_identity_env() == ["EMAIL=conditional@example.invalid"]
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "include.path")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", str(other))
    monkeypatch.setenv("GIT_CONFIG_PARAMETERS", f"'include.path'='{other.as_posix()}'")
    assert session.host_git_identity_env() == ["EMAIL=conditional@example.invalid"]


def test_explicit_email_wins_and_unsafe_included_identity_is_not_forwarded(global_config, monkeypatch):
    home, _xdg = global_config
    (home / ".gitconfig").write_text('[include]\n\tpath = unsafe.conf\n', encoding="utf-8")
    (home / "unsafe.conf").write_text(
        '[user]\n\tname = "bad\\tname"\n\temail = "bad\\nemail"\n', encoding="utf-8",
    )
    assert session.host_git_identity_env() == []
    assert kit_sbx.git_global_config_env() == []
    monkeypatch.setenv("EMAIL", "explicit@example.invalid")
    assert session.host_git_identity_env() == ["EMAIL=explicit@example.invalid"]
