"""Tier-2 tests: create and run read what ``acq configure`` writes (ADR-0031).

``provider_kit`` gives way to ``--no-provider-kits`` and ``ACQ_PROVIDER_KITS``
in Bash's order, and ``scope_github_token`` is the default answer to the
per-sandbox GitHub-token prompt (ADR-0013) that create and run show before
provisioning. ``extra_kits`` is covered with the kit selection in
test_kitspec.py and test_kit_msb.py.

Non-contract evidence (ADR-0057): ``cli.main`` runs in-process against the
deterministic ``__stub__`` backends. No real credential is used; the tokens
below are throwaway strings, and none may reach any output.
"""

from __future__ import annotations

import io
import json
import os
import sys

import pytest

from acq_py import cli, config, msb, provider_creds, secretstore, security, state
from acq_py.commands import common, configure, creds
from gitfixtures import git_repo
from fresh_fixture import fresh_fixture, jobs, qualified_session_fixture

TOKEN = "ghp_THROWAWAY-SCOPED-TOKEN"
UNBUNDLED = "git+https://example.invalid/provider-kit.git#ref=main&dir=kit"


def _msb_env(monkeypatch, tmp_path, *, fresh=False):
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    monkeypatch.setenv("ACQ_MSB_VERSION", "0.7.7")
    monkeypatch.setenv("ACQ_MSB_INSTALLED", "1")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "0")
    monkeypatch.setenv("ACQ_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("MSB_HOME", str(tmp_path / "msb-home"))
    if fresh:
        fresh_fixture(monkeypatch, tmp_path)


def _sbx_env(monkeypatch, tmp_path):
    _msb_env(monkeypatch, tmp_path)
    monkeypatch.setenv("ACQ_SBX_BIN", "__stub__")
    monkeypatch.setenv("ACQ_SBX_VERSION", "0.39.0")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "1")
    monkeypatch.setenv("ACQ_MSB_INSTALLED", "0")
    monkeypatch.setenv("SBX_HOME", str(tmp_path / "sbx-home"))


def _plain_ws(tmp_path):
    ws = tmp_path / "plain-ws"
    ws.mkdir()
    return ws


def _github_ws(monkeypatch, tmp_path, *urls):
    ws = tmp_path / "ws"
    for i, url in enumerate(urls or ("https://github.com/alpha/app.git",)):
        git_repo(monkeypatch, ws / f"repo{i}", url)
    return ws


def _main(capsys, *argv):
    rc = cli.main(list(argv))
    out, err = capsys.readouterr()
    lines = out.strip().splitlines()
    return rc, (json.loads(lines[-1]) if lines and lines[-1].startswith("{") else None), out, err


def _write_config(text: str) -> None:
    path = config.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _terminal(monkeypatch, *, answer: str, token: str | None = None) -> list[str]:
    """Pretend stdin is a terminal: ``answer`` is the line typed at the yes/no
    prompt and ``token`` the hidden token line. Returns the prompts shown."""
    shown: list[str] = []
    monkeypatch.setattr(common, "_stdin_is_terminal", lambda: True)
    monkeypatch.setattr(configure.Terminal, "read_line", lambda self: answer)
    monkeypatch.setattr(configure.Terminal, "read_key", lambda self: "QUIT")  # the kit picker keeps the defaults
    if not config.config_path().is_file():
        _write_config("schema: 1\n")  # not a first run: no configure offer before the scope prompt

    def read_secret(prompt):
        shown.append(prompt)
        if token is None:
            raise AssertionError("the token must not be read")
        return token

    monkeypatch.setattr(common, "_read_secret_tty", read_secret)
    return shown


# ---------------------------------------------------------------------------
# --no-provider-kits > ACQ_PROVIDER_KITS > config.yaml provider_kit
# ---------------------------------------------------------------------------

def test_no_provider_kits_beats_an_exported_provider_kit(monkeypatch, tmp_path, capsys):
    # An unbundled provider kit not pinned to a commit cannot be fetched, so it is refused...
    _msb_env(monkeypatch, tmp_path, fresh=True)
    monkeypatch.setenv("ACQ_PROVIDER_KITS", UNBUNDLED)
    ws = _plain_ws(tmp_path)
    rc, doc, _, _ = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "np1", "--json")
    # Custom providers are outside the admitted plain profile, even before fetch.
    assert rc == 1 and doc["error"]["code"] == "unsupported_capability"
    # ...and --no-provider-kits wins over it: no provider kit, no key required.
    rc, doc, _, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "np1",
                            "--no-provider-kits", "--json")
    assert rc == 0, err
    assert "usai-provider" not in doc["data"]["kits"]
    assert os.environ["ACQ_PROVIDER_KITS"] == UNBUNDLED  # the export is restored


def test_no_provider_kits_beats_config_provider_kit(monkeypatch, tmp_path, capsys):
    _msb_env(monkeypatch, tmp_path, fresh=True)
    monkeypatch.delenv("ACQ_PROVIDER_KITS", raising=False)
    _write_config("provider_kit: no-such-source/some-kit\n")
    ws = _plain_ws(tmp_path)
    rc, doc, _, _ = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "np2", "--json")
    assert rc == 1 and doc["error"]["code"] == "validation_failed"
    assert "provider kit could not be resolved" in doc["error"]["message"]
    rc, doc, _, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "np2",
                            "--no-provider-kits", "--json")
    assert rc == 0, err
    assert "ACQ_PROVIDER_KITS" not in os.environ  # nothing leaks past the invocation


def test_default_provider_kit_still_needs_its_key(monkeypatch, tmp_path, capsys):
    # Without the flag the shipped provider kit is selected and its key gates
    # the create, so the flag above is what lifted the requirement.
    _msb_env(monkeypatch, tmp_path)
    monkeypatch.delenv("ACQ_PROVIDER_KITS", raising=False)
    ws = _plain_ws(tmp_path)
    rc, doc, _, _ = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "np3", "--json")
    assert rc == 1 and doc["error"]["code"] == "secret_missing"


def test_run_accepts_no_provider_kits(monkeypatch, tmp_path, capsys):
    _msb_env(monkeypatch, tmp_path, fresh=True)
    monkeypatch.setenv("ACQ_PROVIDER_KITS", UNBUNDLED)
    ws = _plain_ws(tmp_path)
    rc, doc, _, err = _main(capsys, "--backend", "msb", "run", "opencode", str(ws), "--name", "np4",
                            "--no-provider-kits", "--json")
    assert rc == 0, err
    assert doc["data"]["action"] == "created"
    assert os.environ["ACQ_PROVIDER_KITS"] == UNBUNDLED


# ---------------------------------------------------------------------------
# scope_github_token: the per-sandbox GitHub-token prompt at create and run
# ---------------------------------------------------------------------------

@pytest.mark.provider_key
def test_create_without_a_terminal_only_advises(monkeypatch, tmp_path, capsys):
    _msb_env(monkeypatch, tmp_path, fresh=True)
    ws = _github_ws(monkeypatch, tmp_path)
    _write_config("scope_github_token: yes\n")
    stdin = io.StringIO(TOKEN + "\n")
    monkeypatch.setattr(sys, "stdin", stdin)
    rc, _, _, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 0, err
    assert "acq: note: this sandbox has no repo-scoped GitHub token.\n" in err
    assert "No GitHub token is set for this sandbox." in err
    assert f"To scope it later: acq github-scope adv {ws}\n" in err
    assert stdin.tell() == 0  # no token is read while prompts are off
    assert not secretstore.exists("github", "adv")


@pytest.mark.provider_key
def test_no_prompt_env_only_advises_even_at_a_terminal(monkeypatch, tmp_path, capsys):
    _msb_env(monkeypatch, tmp_path, fresh=True)
    ws = _github_ws(monkeypatch, tmp_path)
    _write_config("scope_github_token: yes\n")
    monkeypatch.setenv("ACQ_NO_PROMPT", "1")
    shown = _terminal(monkeypatch, answer="y\n")
    rc, _, _, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 0, err
    assert "To scope it later: acq github-scope adv" in err
    assert shown == [] and not secretstore.exists("github", "adv")


@pytest.mark.provider_key
def test_json_create_notes_but_never_prompts(monkeypatch, tmp_path, capsys):
    # Even at a terminal and with the default answer yes: --json never prompts.
    _msb_env(monkeypatch, tmp_path, fresh=True)
    ws = _github_ws(monkeypatch, tmp_path)
    _write_config("scope_github_token: yes\n")
    shown = _terminal(monkeypatch, answer="y\n")
    rc, doc, out, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "adv", "--json")
    assert rc == 0 and doc["data"]["name"] == "adv"
    assert len(out.strip().splitlines()) == 1  # stdout stays one document
    assert "this sandbox has no repo-scoped GitHub token." in err
    assert f"To scope it later: acq github-scope adv {ws}\n" in err
    assert creds.SCOPE_NOW_PROMPT not in err and shown == []
    assert not secretstore.exists("github", "adv")


@pytest.mark.provider_key
def test_configured_yes_scopes_before_the_msb_create_binds(monkeypatch, tmp_path, capsys):
    # A bare ENTER takes the configured default (yes), so the token is stored for
    # this sandbox before msb creates it, and the create binds it.
    _msb_env(monkeypatch, tmp_path, fresh=True)
    ws = _github_ws(monkeypatch, tmp_path)
    _write_config("scope_github_token: yes\n")
    shown = _terminal(monkeypatch, answer="\n", token=TOKEN)
    rc, _, out, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 0, err
    assert f"? {creds.SCOPE_NOW_PROMPT} [Y/n] " in err
    assert shown == ["Enter GitHub token: "]
    assert secretstore.get(secretstore.key_for("github", "adv")) == TOKEN
    assert secretstore.get(secretstore.key_for("github")) is None
    assert "GITHUB_TOKEN" in msb.held_read("adv").bindings
    record = provider_creds.github_scope_read("msb", "adv")
    assert record is not None and record["owner"] == "alpha" and record["repos"] == ["alpha/app"]
    assert "stored a GitHub token for sandbox 'adv' only, requested for alpha/app." in err
    assert TOKEN not in out + err


@pytest.mark.provider_key
def test_unset_default_declines_on_enter(monkeypatch, tmp_path, capsys):
    _msb_env(monkeypatch, tmp_path, fresh=True)
    ws = _github_ws(monkeypatch, tmp_path)
    shown = _terminal(monkeypatch, answer="\n")
    rc, _, _, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 0, err
    assert f"? {creds.SCOPE_NOW_PROMPT} [y/N] " in err
    assert f"continuing without scoping (run 'acq github-scope adv {ws}' anytime)" in err
    assert shown == [] and "GITHUB_TOKEN" not in msb.held_read("adv").bindings


@pytest.mark.provider_key
def test_configured_no_still_lets_the_user_say_yes(monkeypatch, tmp_path, capsys):
    _msb_env(monkeypatch, tmp_path, fresh=True)
    ws = _github_ws(monkeypatch, tmp_path)
    _write_config("scope_github_token: no\n")
    _terminal(monkeypatch, answer="y\n", token=TOKEN)
    rc, _, _, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 0, err
    assert "[y/N]" in err and secretstore.get(secretstore.key_for("github", "adv")) == TOKEN


@pytest.mark.provider_key
def test_an_empty_token_skips_without_failing_the_create(monkeypatch, tmp_path, capsys):
    _msb_env(monkeypatch, tmp_path, fresh=True)
    ws = _github_ws(monkeypatch, tmp_path)
    _write_config("scope_github_token: yes\n")
    _terminal(monkeypatch, answer="\n", token="")
    rc, _, _, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 0, err
    assert "GitHub scoping skipped (no token entered); continuing." in err
    assert not secretstore.exists("github", "adv")
    assert provider_creds.github_scope_read("msb", "adv") is None


@pytest.mark.provider_key
def test_multi_owner_workspace_is_refused_without_failing_the_create(monkeypatch, tmp_path, capsys):
    _msb_env(monkeypatch, tmp_path, fresh=True)
    ws = _github_ws(monkeypatch, tmp_path, "https://github.com/alpha/a.git", "https://github.com/beta/b.git")
    _write_config("scope_github_token: yes\n")
    shown = _terminal(monkeypatch, answer="\n")
    rc, _, _, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 0, err
    assert "owned by 2 accounts" in err and shown == []


@pytest.mark.provider_key
def test_a_sandbox_with_its_own_token_is_not_nudged(monkeypatch, tmp_path, capsys):
    _msb_env(monkeypatch, tmp_path, fresh=True)
    ws = _github_ws(monkeypatch, tmp_path)
    secretstore.set_secret("github", "adv", TOKEN)
    rc, _, _, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 0, err
    assert "GitHub" not in err


@pytest.mark.provider_key
def test_a_global_token_is_named_as_broader(monkeypatch, tmp_path, capsys):
    _msb_env(monkeypatch, tmp_path, fresh=True)
    ws = _github_ws(monkeypatch, tmp_path)
    secretstore.set_secret("github", None, TOKEN)
    rc, _, out, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 0, err
    assert "A GLOBAL GitHub token is set; it grants this sandbox access to ALL" in err
    assert TOKEN not in out + err


@pytest.mark.provider_key
def test_a_workspace_without_github_repos_is_not_nudged(monkeypatch, tmp_path, capsys):
    _msb_env(monkeypatch, tmp_path, fresh=True)
    ws = _plain_ws(tmp_path)
    rc, _, _, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 0, err
    assert "GitHub" not in err


@pytest.mark.provider_key
def test_run_reattach_is_nudged_too(monkeypatch, tmp_path, capsys):
    _msb_env(monkeypatch, tmp_path)
    ws = _github_ws(monkeypatch, tmp_path)
    # Generic legacy reattach advice; fresh OpenCode has a separate admission path.
    rc, _, _, _ = _main(capsys, "--backend", "msb", "create", "shell", str(ws), "--name", "adv", "--json")
    assert rc == 0
    qualified_session_fixture(monkeypatch)  # session gate must not hide reattach advice
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    rc, _, _, err = _main(capsys, "--backend", "msb", "run", "shell", str(ws), "--name", "adv")
    assert rc == 0, err
    assert "To scope it later: acq github-scope adv" in err
    assert len(jobs("adv")) == 1
    assert jobs("adv")[0]["status"]["command"][3].startswith("acq-launch-")


@pytest.mark.provider_key
def test_security_recreate_is_nudged_too(monkeypatch, tmp_path, capsys):
    # A recreate builds a new guest, which binds its secrets at create like any other.
    _msb_env(monkeypatch, tmp_path)
    ws = _github_ws(monkeypatch, tmp_path)
    catalog = tmp_path / "msb-home" / ".microsandbox" / "catalog.json"
    catalog.parent.mkdir(parents=True)
    catalog.write_text(json.dumps({"sec": "running"}), encoding="utf-8")
    record = state.record_path("msb", "sec")
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"schema": 1, "name": "sec", "backend": "msb", "agent": "shell",
                                  "workspace": str(ws), "ro_host_config": True}), encoding="utf-8")
    monkeypatch.setenv("ACQ_SECURITY_MOUNT_STATE", json.dumps({"sec": "missing"}))
    monkeypatch.setattr(security, "WINDOWS", False)
    rc, _, _, err = _main(capsys, "--backend", "msb", "create", "--recreate", "sec", "--yes")
    assert rc == 0, err
    assert "To scope it later: acq github-scope sec" in err


@pytest.mark.provider_key
def test_sbx_create_scopes_before_the_create(monkeypatch, tmp_path, capsys):
    from acq_py import sbx

    _sbx_env(monkeypatch, tmp_path)
    ws = _github_ws(monkeypatch, tmp_path)
    _write_config("scope_github_token: yes\n")
    _terminal(monkeypatch, answer="\n", token=TOKEN)
    calls: list = []
    real_run = sbx._run

    def spy(argv, *, timeout=None, input_text=None):
        calls.append((list(argv), input_text))
        return real_run(argv, timeout=timeout, input_text=input_text)

    monkeypatch.setattr(sbx, "_run", spy)
    rc, _, _, err = _main(capsys, "--backend", "sbx", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 0, err
    feed = calls.index((["secret", "set", "--sandbox", "adv", "github"], TOKEN))
    create = next(i for i, (argv, _) in enumerate(calls) if argv[0] == "create")
    assert feed < create  # stored and fed before sbx snapshots the sandbox
    assert all(TOKEN not in " ".join(argv) for argv, _ in calls)


@pytest.mark.provider_key
@pytest.mark.parametrize("verb", ["create", "run"])
def test_a_token_the_prompt_stored_is_removed_when_the_msb_create_fails(monkeypatch, tmp_path, capsys, verb):
    # Left behind, the token would be bound to the next sandbox created under
    # this name, whatever workspace it mounts.
    _msb_env(monkeypatch, tmp_path)
    if verb == "run":
        # Only run requires qualified session support; retain the original
        # create fixture and all token cleanup/non-disclosure assertions.
        qualified_session_fixture(monkeypatch)
    ws = _github_ws(monkeypatch, tmp_path)
    _write_config("scope_github_token: yes\n")
    _terminal(monkeypatch, answer="\n", token=TOKEN)
    monkeypatch.setenv("ACQ_MSB_STUB_FAIL", "create")
    rc, _, out, err = _main(capsys, "--backend", "msb", verb, "opencode", str(ws), "--name", "adv")
    assert rc == 1, err
    assert "stored a GitHub token for sandbox 'adv'" in err
    assert "removed the GitHub token stored for 'adv'" in err
    assert secretstore.get(secretstore.key_for("github", "adv")) is None
    assert provider_creds.github_scope_read("msb", "adv") is None
    assert TOKEN not in out + err


@pytest.mark.provider_key
def test_a_token_the_prompt_stored_is_removed_from_sbx_too_when_the_create_fails(monkeypatch, tmp_path, capsys):
    from acq_py import sbx

    _sbx_env(monkeypatch, tmp_path)
    ws = _github_ws(monkeypatch, tmp_path)
    _write_config("scope_github_token: yes\n")
    _terminal(monkeypatch, answer="\n", token=TOKEN)
    monkeypatch.setenv("ACQ_SBX_STUB_FAIL", "create")
    rc, _, _, err = _main(capsys, "--backend", "sbx", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 1, err
    assert secretstore.get(secretstore.key_for("github", "adv")) is None
    assert not sbx.secret_has(secretstore.sandbox_scope("adv"), "github")


@pytest.mark.provider_key
def test_a_token_stored_before_the_command_is_kept_when_the_create_fails(monkeypatch, tmp_path, capsys):
    _msb_env(monkeypatch, tmp_path)
    ws = _github_ws(monkeypatch, tmp_path)
    secretstore.set_secret("github", "adv", TOKEN)  # the user's own, from 'acq secret set adv github'
    monkeypatch.setenv("ACQ_MSB_STUB_FAIL", "create")
    rc, _, _, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 1, err
    assert secretstore.get(secretstore.key_for("github", "adv")) == TOKEN
    assert "removed the GitHub token" not in err


@pytest.mark.provider_key
def test_a_token_another_command_stored_during_the_prompt_is_kept(monkeypatch, tmp_path, capsys):
    # The user declines at the prompt; meanwhile 'acq secret set adv github'
    # in another terminal stores a token. The failed create must not take
    # that token for one its own prompt stored.
    _msb_env(monkeypatch, tmp_path)
    ws = _github_ws(monkeypatch, tmp_path)
    _terminal(monkeypatch, answer="n\n")

    def read_line(self):
        secretstore.set_secret("github", "adv", TOKEN)
        return "n\n"

    monkeypatch.setattr(configure.Terminal, "read_line", read_line)
    monkeypatch.setenv("ACQ_MSB_STUB_FAIL", "create")
    rc, _, _, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 1, err
    assert secretstore.get(secretstore.key_for("github", "adv")) == TOKEN
    assert "removed the GitHub token" not in err


def test_advise_reports_only_a_token_it_stored(monkeypatch, tmp_path):
    _msb_env(monkeypatch, tmp_path)
    ws = _github_ws(monkeypatch, tmp_path)
    _write_config("scope_github_token: yes\n")
    _terminal(monkeypatch, answer="\n", token=TOKEN)
    assert creds.advise_github_scope("msb", "adv", str(ws), emit_json=False) is True
    assert creds.advise_github_scope("msb", "adv", str(ws), emit_json=False) is False  # already has its own
    _terminal(monkeypatch, answer="\n", token="")
    assert creds.advise_github_scope("msb", "other", str(ws), emit_json=False) is False  # skipped


@pytest.mark.provider_key
def test_scope_prompt_store_contention_warns_and_creation_continues(monkeypatch, tmp_path, capsys):
    from acq_py import lock

    _msb_env(monkeypatch, tmp_path, fresh=True)
    ws = _github_ws(monkeypatch, tmp_path)
    _write_config("scope_github_token: yes\n")
    _terminal(monkeypatch, answer="\n", token=TOKEN)
    monkeypatch.setenv("ACQ_SANDBOX_LOCK_TIMEOUT", "0.01")
    real_scope = msb.github_scope

    def contended_scope(sandbox, value):
        with lock.secret_store_lock():
            real_scope(sandbox, value)

    monkeypatch.setattr(msb, "github_scope", contended_scope)
    rc, _, out, err = _main(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "adv")
    assert rc == 0, out + err
    assert "GitHub scoping skipped" in err and "secret-store lock" in err
    assert "continuing" in err and TOKEN not in out + err
    assert not secretstore.exists("github", "adv")
    assert msb.held_read("adv").present


@pytest.mark.provider_key
@pytest.mark.parametrize("verb", ["create", "run"])
def test_the_scope_prompt_does_not_hold_the_sandbox_lock(monkeypatch, tmp_path, capsys, verb):
    # A prompt waits on the user; holding the lifecycle lock meanwhile would
    # stall every other acq command on the sandbox (and a backend secret path
    # that takes the lock would wait on itself).
    from acq_py import lock

    _msb_env(monkeypatch, tmp_path, fresh=True)
    ws = _github_ws(monkeypatch, tmp_path)
    _terminal(monkeypatch, answer="n\n")
    monkeypatch.setenv("ACQ_SANDBOX_LOCK_TIMEOUT", "0.2")
    free: list[bool] = []

    def read_line(self):
        try:
            with lock.sandbox_lock("msb", "adv"):
                free.append(True)
        except lock.SandboxLockTimeout:
            free.append(False)
        return "n\n"

    monkeypatch.setattr(configure.Terminal, "read_line", read_line)
    monkeypatch.setattr(msb, "launch", lambda *a, **k: 0)
    rc, _, _, err = _main(capsys, "--backend", "msb", verb, "opencode", str(ws), "--name", "adv")
    assert rc == 0, err
    assert free == [True]


def test_every_advisory_line_is_ascii(monkeypatch, tmp_path, capsys):
    # On Windows a child's stderr is often in the console code page (cp1252),
    # where a non-ASCII character does not decode as UTF-8 for whoever reads it.
    _msb_env(monkeypatch, tmp_path)
    one = _github_ws(monkeypatch, tmp_path)
    two = tmp_path / "two"
    git_repo(monkeypatch, two / "a", "https://github.com/alpha/a.git")
    git_repo(monkeypatch, two / "b", "https://github.com/beta/b.git")
    monkeypatch.setattr(creds.common, "_adapter", lambda backend: msb)
    cases = [
        (one, False, None, None),         # no terminal: the hint only
        (one, True, "\n", None),          # declined
        (one, True, "y\n", ""),           # an empty token: skipped
        (one, True, "y\n", "tok\tbad"),   # an unstorable token: skipped
        (one, True, "y\n", TOKEN),        # stored
        (two, True, "y\n", None),         # several owners: refused
    ]
    for ws, tty, answer, token in cases:
        secretstore.delete(secretstore.key_for("github", "adv"))
        monkeypatch.setattr(common, "_stdin_is_terminal", lambda tty=tty: tty)
        if tty:
            _terminal(monkeypatch, answer=answer, token=token)
        creds.advise_github_scope("msb", "adv", str(ws), emit_json=False)
        err = capsys.readouterr().err
        assert err and err.isascii(), (answer, token, err)
    secretstore.set_secret("github", None, TOKEN)  # the GLOBAL-token wording
    secretstore.delete(secretstore.key_for("github", "adv"))
    monkeypatch.setattr(common, "_stdin_is_terminal", lambda: False)
    creds.advise_github_scope("msb", "adv", str(one), emit_json=True)
    err = capsys.readouterr().err
    assert "A GLOBAL GitHub token is set" in err and err.isascii()


def test_scope_default_reads_only_yes_spellings(monkeypatch, tmp_path):
    for value, expected in (("yes", True), ("y", True), ("Y", True), ("YES", False), ("no", False), ("", False)):
        _write_config(f"scope_github_token: {value}\n")
        assert creds.scope_github_token_default() is expected, value
    config.config_path().unlink()
    assert creds.scope_github_token_default() is False


# ---------------------------------------------------------------------------
# The provider selection is recorded at create and kept by later verbs
# (Bash acq_provenance_write / acq_provider_selection_load).
# ---------------------------------------------------------------------------

BUILTINS_NO_PROVIDER = ["zscaler-ca-certificate", "agentic-coding-playbook", "git-ssh-sign"]


def _create_without_providers(monkeypatch, tmp_path, capsys, name="np", backend="msb", agent="shell"):
    """A usai key is stored (the default provider kit would bind it), then the
    sandbox is created with --no-provider-kits. Later calls run without the flag."""
    (_sbx_env if backend == "sbx" else _msb_env)(monkeypatch, tmp_path)
    monkeypatch.delenv("ACQ_PROVIDER_KITS", raising=False)
    secretstore.set_secret("usai", None, "throwaway-usai-key")
    ws = _plain_ws(tmp_path)
    rc, doc, _, err = _main(capsys, "--backend", backend, "create", agent, str(ws), "--name", name,
                            "--no-provider-kits", "--json")
    assert rc == 0, err
    assert "usai-provider" not in doc["data"]["kits"]
    return ws


def _make_stale(backend, name):
    """Keep the record (and its selection), but on another bundle ref, so kit update reapplies."""
    from acq_py import kits

    path = kits._provenance_path(backend, name)
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["applied_ref"] = "0" * 40
    path.write_text(json.dumps(doc), encoding="utf-8")


def test_create_records_the_selection(monkeypatch, tmp_path, capsys):
    from acq_py import kits

    _create_without_providers(monkeypatch, tmp_path, capsys)
    assert kits.provider_selection_read("msb", "np") == ("explicit", "")
    rec = kits.provenance_read("msb", "np")
    assert rec["provider_selection"] == "explicit" and "provider_kits" not in rec  # Bash omits an empty list
    assert kits.provenance_status("msb", "np") == "current"


def test_default_create_records_the_default_selection(monkeypatch, tmp_path, capsys):
    from acq_py import kits

    _msb_env(monkeypatch, tmp_path)
    monkeypatch.delenv("ACQ_PROVIDER_KITS", raising=False)
    secretstore.set_secret("usai", None, "throwaway-usai-key")
    rc, _, _, err = _main(capsys, "--backend", "msb", "create", "shell", str(_plain_ws(tmp_path)), "--name", "df",
                          "--json")
    assert rc == 0, err
    assert kits.provider_selection_read("msb", "df") == ("default", "")


def test_start_keeps_no_provider_kits(monkeypatch, tmp_path, capsys):
    _create_without_providers(monkeypatch, tmp_path, capsys)
    assert _main(capsys, "--backend", "msb", "stop", "np", "--json")[0] == 0
    rc, doc, _, err = _main(capsys, "--backend", "msb", "start", "np", "--json")
    assert rc == 0, err
    assert doc["data"]["secret_bindings"] == [] and msb.held_read("np").bindings == {}
    assert doc["data"]["kits"] == BUILTINS_NO_PROVIDER
    assert "ACQ_PROVIDER_KITS" not in os.environ


def test_start_keeps_an_explicit_selection_over_a_later_export(monkeypatch, tmp_path, capsys):
    # The recorded selection wins over what the environment says at start, in
    # either direction: here an export that would select no provider kit.
    _msb_env(monkeypatch, tmp_path)
    monkeypatch.delenv("ACQ_PROVIDER_KITS", raising=False)
    secretstore.set_secret("usai", None, "throwaway-usai-key")
    assert _main(capsys, "--backend", "msb", "create", "shell", str(_plain_ws(tmp_path)), "--name", "df",
                 "--json")[0] == 0
    assert _main(capsys, "--backend", "msb", "stop", "df", "--json")[0] == 0
    monkeypatch.setenv("ACQ_PROVIDER_KITS", "")
    rc, doc, _, err = _main(capsys, "--backend", "msb", "start", "df", "--json")
    assert rc == 0, err
    assert doc["data"]["kits"] == ["zscaler-ca-certificate", "usai-provider", *BUILTINS_NO_PROVIDER[1:]]
    assert os.environ["ACQ_PROVIDER_KITS"] == ""  # the export is put back


def test_kit_update_keeps_no_provider_kits_on_msb(monkeypatch, tmp_path, capsys):
    _create_without_providers(monkeypatch, tmp_path, capsys)
    _make_stale("msb", "np")
    rc, doc, _, err = _main(capsys, "--backend", "msb", "kit", "update", "np", "--yes", "--json")
    assert rc == 0, err
    assert doc["data"]["action"] == "refreshed" and doc["data"]["kits"] == BUILTINS_NO_PROVIDER
    from acq_py import kits

    assert kits.provider_selection_read("msb", "np") == ("explicit", "")  # kept by the rewrite


def test_kit_update_keeps_no_provider_kits_on_sbx(monkeypatch, tmp_path, capsys):
    _create_without_providers(monkeypatch, tmp_path, capsys, backend="sbx", agent="opencode")
    monkeypatch.setenv("ACQ_SBX_STUB_KIT_ADD", "allow")
    _make_stale("sbx", "np")
    rc, doc, _, err = _main(capsys, "--backend", "sbx", "kit", "update", "np", "--yes", "--json")
    assert rc == 0, err
    assert doc["data"]["kits"] == [*BUILTINS_NO_PROVIDER, "opencode"]


@pytest.mark.parametrize("windows", [False, True], ids=["posix", "windows"])
def test_recreate_keeps_no_provider_kits(monkeypatch, tmp_path, capsys, windows):
    monkeypatch.setattr(security, "WINDOWS", windows)  # Windows never gets the read-only mount
    _create_without_providers(monkeypatch, tmp_path, capsys)
    # A sandbox in the security exception: its record claims the read-only mount,
    # which a Windows create never does, so the claim is written here.
    path = state.record_path("msb", "np")
    record = json.loads(path.read_text(encoding="utf-8"))
    record["ro_host_config"] = True
    path.write_text(json.dumps(record), encoding="utf-8")
    monkeypatch.setenv("ACQ_SECURITY_MOUNT_STATE", json.dumps({"np": "missing"}))
    rc, doc, _, err = _main(capsys, "--backend", "msb", "create", "--recreate", "np", "--yes", "--json")
    assert rc == 0, (doc, err)
    assert doc["data"]["secret_bindings"] == [] and doc["data"]["kits"] == BUILTINS_NO_PROVIDER
    from acq_py import kits

    assert kits.provider_selection_read("msb", "np") == ("explicit", "")


def test_a_create_whose_kits_did_not_all_apply_still_records_the_selection(monkeypatch, tmp_path, capsys):
    from acq_py import errors, kit_msb, kits

    real_apply = kit_msb.apply_kit

    def failing(name, kit, *args, **kwargs):
        if kit.name == "git-ssh-sign":
            raise msb.MsbError(errors.FAILURE, "could not apply", "retry")
        return real_apply(name, kit, *args, **kwargs)

    monkeypatch.setattr(kit_msb, "apply_kit", failing)
    _create_without_providers(monkeypatch, tmp_path, capsys)
    assert kits.provider_selection_read("msb", "np") == ("explicit", "")
    assert kits.provenance_status("msb", "np") == "unknown"  # no bundle ref without a full apply
    assert kits.kit_check_data("msb", "np")["applied"] is None


def test_a_sandbox_without_a_recorded_selection_uses_the_current_one(monkeypatch, tmp_path, capsys):
    # A record written before the selection was (or none at all) changes nothing.
    from acq_py import kits

    _create_without_providers(monkeypatch, tmp_path, capsys)
    path = kits._provenance_path("msb", "np")
    doc = json.loads(path.read_text(encoding="utf-8"))
    del doc["provider_selection"]
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert kits.provider_selection_read("msb", "np") is None
    assert _main(capsys, "--backend", "msb", "stop", "np", "--json")[0] == 0
    rc, doc, _, _ = _main(capsys, "--backend", "msb", "start", "np", "--json")
    assert rc == 0 and "usai-provider" in doc["data"]["kits"]  # today's default selection
    assert kits.provider_selection_read("msb", "np") == ("default", "")  # recorded from now on


def test_an_unreadable_recorded_selection_fails_closed(monkeypatch, tmp_path, capsys):
    from acq_py import kits

    _create_without_providers(monkeypatch, tmp_path, capsys)
    for bad in ({"provider_selection": "all"}, {"provider_selection": "explicit", "provider_kits": 7}):
        path = kits._provenance_path("msb", "np")
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc.pop("provider_kits", None)
        doc.update(bad, applied_ref="0" * 40)  # stale, so kit update would reapply
        path.write_text(json.dumps(doc), encoding="utf-8")
        rc, out, _, _ = _main(capsys, "--backend", "msb", "start", "np", "--json")
        assert rc == 1 and out["error"]["code"] == "validation_failed", bad
        rc, out, _, _ = _main(capsys, "--backend", "msb", "kit", "update", "np", "--yes", "--json")
        assert rc == 1 and out["error"]["code"] == "validation_failed", bad
    assert msb.held_read("np").bindings == {}


def test_recorded_explicit_kit_list_is_reapplied(monkeypatch, tmp_path):
    from acq_py import kits, kitspec

    _msb_env(monkeypatch, tmp_path)
    ref = kitspec.builtin_kit_ref("usai-provider")
    monkeypatch.setenv("ACQ_PROVIDER_KITS", ref)
    kits.provenance_write("msb", "ex")
    monkeypatch.setenv("ACQ_PROVIDER_KITS", "")
    assert kits.provider_selection_read("msb", "ex") == ("explicit", ref)
    with kits.recorded_provider_selection("msb", "ex"):
        assert os.environ["ACQ_PROVIDER_KITS"] == ref
    assert os.environ["ACQ_PROVIDER_KITS"] == ""
