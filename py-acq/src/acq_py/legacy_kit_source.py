"""Removable CLI spelling alias, including legacy JSON command identifiers.

No source-management logic lives here. Remove this module and its CLI/envelope
hooks when retiring the alias; canonical parsing and handlers remain intact.
"""
from __future__ import annotations

from contextvars import ContextVar

legacy_output: ContextVar[bool] = ContextVar("legacy_kit_source_output", default=False)
ALIASES = frozenset({"kit-source"})


def normalize(args: list[str]) -> tuple[list[str], bool]:
    """Normalize command position only, after global flag extraction."""
    if args[:1] == ["kit-source"]:
        return ["kit", "source", *args[1:]], True
    if args[:2] == ["help", "kit-source"]:
        return ["help", "kit", "source", *args[2:]], True
    return args, False


def output_command(command: str) -> str:
    if legacy_output.get() and (command == "kit source" or command.startswith("kit source ")):
        return command.replace("kit source", "kit-source", 1)
    return command
