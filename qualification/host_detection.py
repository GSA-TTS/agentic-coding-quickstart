"""Host identity probes for qualification; fail closed on mislabelled cells."""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import hostexec
from .ledger import LedgerError, platform_token
from .publish import HostError


@dataclass(frozen=True)
class Host:
    system: str
    arch: str
    os_build: str
    hypervisor: str
    platform: str


def normalize_arch(machine: str) -> str:
    """The harness's raw arch value (Windows reports AMD64; the ADR uses x86_64)."""
    return {"amd64": "x86_64", "x64": "x86_64"}.get(machine.lower(), machine)


def _translated_x86_on_arm_mac() -> bool:
    if sys.platform != "darwin":
        return False
    proc = subprocess.run([*hostexec.command("sysctl"), "-n", "sysctl.proc_translated"], capture_output=True, text=True)
    return proc.returncode == 0 and proc.stdout.strip() == "1"


def _os_build(system: str) -> str:
    if system == "Darwin":
        version = platform.mac_ver()[0]
        if version.startswith("10.16"):  # Old SDK builds lie about macOS 11+.
            proc = subprocess.run([*hostexec.command("sw_vers"), "-productVersion"], capture_output=True, text=True)
            version = proc.stdout.strip() or version
        return version
    return platform.version() if system == "Windows" else platform.release()


def _is_musl() -> bool:
    return any(Path("/lib").glob("ld-musl-*"))


def detect_host(
    *, system: str | None = None, machine: str | None = None, build: str | None = None,
    kvm_usable: bool | None = None, translated: bool | None = None, musl: bool | None = None,
) -> Host:
    """Identify this host, failing closed on anything that would mislabel the cell."""
    system = system or platform.system()
    arch = normalize_arch(machine or platform.machine())
    if system == "Darwin" and arch == "x86_64" and (
        _translated_x86_on_arm_mac() if translated is None else translated
    ):
        raise HostError("this Python runs under Rosetta; use a native arm64 Python so the cell is labelled correctly")
    if system == "Darwin":
        hypervisor = "hvf"
    elif system == "Windows":
        hypervisor = "wsl2"
    elif system == "Linux":
        if _is_musl() if musl is None else musl:
            raise HostError("this host uses musl libc (linux-musl), which is not a claimed platform")
        usable = os.access("/dev/kvm", os.R_OK | os.W_OK) if kvm_usable is None else kvm_usable
        if not usable:
            raise HostError("/dev/kvm is missing or not accessible; msb and sbx need KVM on Linux")
        hypervisor = "kvm"
    else:
        raise HostError(f"unsupported OS {system!r}")
    try:
        token = platform_token(system, arch)
    except LedgerError as exc:
        raise HostError(str(exc)) from None
    return Host(system, arch, build or _os_build(system), hypervisor, token)
