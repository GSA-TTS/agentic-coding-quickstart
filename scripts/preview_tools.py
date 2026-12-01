"""Resolve installed tools before subprocess invocation; no shell evaluation."""

import shutil


def executable(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise ValueError(f'required publisher tool is unavailable: {name}')
    return found
