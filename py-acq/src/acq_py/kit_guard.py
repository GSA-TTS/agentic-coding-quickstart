"""Refuse to fetch a kit where Git metadata sits at or above the kit cache.

The Bash ``_kit_fetch_destination`` (``acq.backends/kit-translate.sh``) refuses
a kit destination inside, or below, any Git metadata, and this is its Python
counterpart so the two implementations refuse the same places and name the same
entry (the wording differs: Bash prints several lines, Python one message). The Python fetch checks out into a private bare repository, not into the
cache itself, but a ``.git`` entry above the cache is still something acq must
not build on, and a user should not meet a different rule on each
implementation.

What counts is deliberately wider than "git accepts it as a repository":

* an entry named ``.git`` (directory, file or symlink, including a broken
  link) in the cache's nearest existing ancestor or any ancestor above it;
* a cache path that runs through a ``.git`` directory;
* a bare-repository layout (``HEAD``, ``objects`` and ``refs`` together);
* a repository git itself discovers from there.

A leftover ``~/.git`` from a stray ``git init`` is the common case, and git
reports "not a repository" for it, so asking git alone would never find it. The
refusal therefore names the entry that tripped it: the cache is not the problem,
and emptying it cannot help.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from . import gitrepos

GIT_TIMEOUT_S = 60.0
_BARE_LAYOUT = ("HEAD", "objects", "refs")
_MEANING = (
    "acq refuses Git metadata at or above a kit directory, including an entry git itself would not "
    "accept as a repository"
)
_REMEDIATION = (
    "inspect that entry first; if it is a leftover, move it aside (do not delete it), then retry. "
    "Clearing the kit cache will not remove it. To leave it in place, point the kit cache outside it "
    "(XDG_CACHE_HOME, or ACQ_MSB_KIT_CACHE / ACQ_SBX_KIT_CACHE)"
)


def _entry_kind(path: Path) -> str:
    if path.is_symlink():
        return "a .git symlink"
    return "a .git directory" if path.is_dir() else "a .git file"


def _discovered(git: str, probe: Path) -> Path | None:
    """The repository git finds from ``probe``, ignoring inherited redirects and discovery limits."""
    env = gitrepos.git_env()
    for var in ("GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM"):
        env.pop(var, None)
    try:
        proc = subprocess.run(  # nosec B603 # an absolute git and a fixed argument list, no shell
            [git, "-C", str(probe), "rev-parse", "--absolute-git-dir"], env=env, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT_S, check=False,
        )
    except subprocess.TimeoutExpired:
        raise
    except (OSError, subprocess.SubprocessError):
        return None
    found = proc.stdout.strip()
    return Path(found) if proc.returncode == 0 and found else None


def blocker(git: str, probe: Path) -> tuple[Path, str] | None:
    """The Git metadata ``probe`` holds or is, as ``(entry, what it is)``, or ``None``."""
    entry = probe / ".git"
    if os.path.lexists(entry):
        return entry, _entry_kind(entry)
    if probe.name == ".git":
        return probe, "inside a .git directory"
    if all(os.path.lexists(probe / name) for name in _BARE_LAYOUT):
        return probe, "a bare repository layout: HEAD, objects and refs"
    found = _discovered(git, probe)
    return None if found is None else (found, "the repository git finds from here")


def _problem(cache: Path, entry: Path, what: str) -> tuple[str, str]:
    return (f"refusing to fetch a kit into a git repository: {str(cache)!r} is blocked by {str(entry)!r} "
            f"({what}); {_MEANING}", _REMEDIATION)


def _uninspectable(probe: Path) -> tuple[str, str]:
    return (f"refusing to fetch a kit: {str(probe)!r} cannot be inspected for Git metadata",
            "make that directory readable and searchable, then retry")


def cache_problem(git: str, cache: Path) -> tuple[str, str] | None:
    """``(message, remediation)`` when Git metadata is at or above ``cache``, else ``None``.

    A cache that does not exist yet is judged by its nearest existing ancestor,
    then every ancestor above it. A directory that cannot be inspected is a
    refusal too: a partial look is never permission to build there.
    """
    if ".git" in cache.parts:
        return _problem(cache, Path(*cache.parts[: cache.parts.index(".git") + 1]),
                        "a .git directory the cache is inside")
    probe = cache
    try:
        # lexists, not exists(): on Python 3.12 Path.exists raises for an ancestor that cannot be searched.
        while not os.path.lexists(probe):
            if ".." in probe.parts:
                # As Bash: a traversal through a component that does not exist yet could resolve
                # into a protected directory, so it is refused unresolved. An existing path with
                # '..' resolves normally below.
                return (f"refusing to fetch a kit: {str(cache)!r} goes through '..' past a directory that does "
                        "not exist and cannot be checked for Git metadata",
                        "set the kit cache to a path without '..', then retry")
            probe = probe.parent
    except OSError:
        return _uninspectable(probe)
    probe = Path(os.path.realpath(probe))
    while True:
        found = blocker(git, probe)
        if found is not None:
            return _problem(cache, *found)
        if not os.access(probe, os.R_OK | os.X_OK):
            return _uninspectable(probe)
        if probe.parent == probe:
            return None
        probe = probe.parent
