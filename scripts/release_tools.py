"""Shared executable resolution for the release pipeline; no shell evaluation."""

import shutil


def executable(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise ValueError(f'required publisher tool is unavailable: {name}')
    return found
