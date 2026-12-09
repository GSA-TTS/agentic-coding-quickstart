"""Stateless path and file checks for the private explicit-context SDK loader.

The caller supplies its fail-closed refusal function; process state stays in
sdk_context_runtime. These helpers never import or initialize an SDK package.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn


def strict_json(raw: bytes, refuse: Callable[[], NoReturn]) -> object:
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                refuse()
            result[key] = value
        return result

    return json.loads(raw, object_pairs_hook=pairs,
                      parse_constant=lambda _: refuse())


def absolute(value: str, refuse: Callable[[], NoReturn]) -> Path:
    if (type(value) is not str or not value or len(value) > 4096
            or any(ord(c) < 32 for c in value)):
        refuse()
    path = Path(value)
    if not path.is_absolute() or str(path) != value or ".." in path.parts:
        refuse()
    # Reject symlinks in every component, including the payload root's ancestors.
    for item in (*reversed(path.parents), path):
        if stat.S_ISLNK(item.lstat().st_mode):
            refuse()
    return path


def private(path: Path, refuse: Callable[[], NoReturn], *, directory: bool = False) -> os.stat_result:
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (not kind(info.st_mode) or info.st_mode & 0o022
            or info.st_uid != os.getuid()):
        refuse()
    if not directory and info.st_nlink != 1:
        refuse()
    return info


def read(
    path: Path, limit: int, refuse: Callable[[], NoReturn], *, digest_only: bool = False,
) -> tuple[int, bytes | str]:
    before = private(path, refuse)
    if before.st_size > limit:
        refuse()
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
            refuse()
        digest, chunks, size = hashlib.sha256(), [], 0
        while chunk := stream.read(min(1024 * 1024, limit + 1 - size)):
            size += len(chunk)
            if size > limit:
                refuse()
            digest.update(chunk)
            if not digest_only:
                chunks.append(chunk)
        after = os.fstat(stream.fileno())
        def identity(s):
            return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
        if size != before.st_size or identity(after) != identity(opened):
            refuse()
    return size, digest.hexdigest() if digest_only else b"".join(chunks)
